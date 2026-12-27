"""Isolated worker backends with no shared conversation state."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from contextlib import suppress
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from walter_bridge.runtime import sanitize_launch_environment

from .config import BackendSpec
from .contracts import TaskPacket, WorkerVerdict, decode_json_object, verdict_json_schema
from .errors import BackendError, ContractError
from .mcp_stdio import MCPStdioClient, MCPStdioError
from .roles import get_role

MAX_TOOL_OUTPUT_CHARS = 24_000
LMSTUDIO_CONNECT_TIMEOUT_SECONDS = 15.0
MAX_BACKEND_DIAGNOSTIC_CHARS = 4_000
_SENSITIVE_NAME = re.compile(
    r"(?:api[_-]?key|authorization|credential|password|secret|token)",
    flags=re.IGNORECASE,
)
_SENSITIVE_ASSIGNMENT = re.compile(
    r"(?i)\b(api[_-]?key|authorization|credential|password|secret|token)"
    r"(\s*[:=]\s*)([^\s,;]+)"
)
_BEARER_SECRET = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")


def _role_verdict(packet: TaskPacket, status: str = "PASS") -> WorkerVerdict:
    return WorkerVerdict(
        packet.role,
        packet.process_profile,
        status,
        f"mock:{packet.expected_state}",
        (f"mock completed {packet.role}",),
        (),
    )


class WorkerBackend:
    def execute(
        self,
        packet: TaskPacket,
        *,
        role_prompt: str,
        spec: BackendSpec,
        mcp_config: Path | None,
        cwd: Path,
    ) -> WorkerVerdict:
        raise NotImplementedError


def _command_command(spec: BackendSpec, default: str) -> list[str]:
    command = list(spec.command) if spec.command else [default]
    if (not command or not shutil.which(command[0])) and (
        not command or not Path(command[0]).is_file()
    ):
        raise BackendError(f"Worker backend command not found: {command[0] or default}")
    return command


def _run_command(
    command: list[str],
    *,
    cwd: Path,
    timeout: float,
    prompt: str | None = None,
    env_overrides: dict[str, str] | None = None,
    backend: str = "",
) -> str:
    environment = sanitize_launch_environment(os.environ)
    if env_overrides:
        environment.update(env_overrides)
    try:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=environment,
            stdin=subprocess.PIPE if prompt is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=os.name != "nt",
        )
    except OSError as exc:
        raise BackendError(
            "Worker backend could not be started",
            details={
                "backend": backend or command[0],
                "command": _sanitized_command(command, environment),
            },
        ) from exc
    try:
        stdout, stderr = process.communicate(input=prompt, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        _terminate_process_tree(process)
        raise BackendError(
            "Worker backend timed out",
            details={
                "backend": backend or command[0],
                "seconds": timeout,
                "command": _sanitized_command(command, environment),
            },
        ) from exc
    except BaseException:
        _terminate_process_tree(process)
        raise
    if process.returncode != 0:
        stderr_tail = _sanitized_tail(stderr, environment).strip()
        details: dict[str, Any] = {
            "backend": backend or command[0],
            "returncode": process.returncode,
            "stderr_tail": stderr_tail,
            "command": _sanitized_command(command, environment),
        }
        if not stderr_tail:
            details["stdout_tail"] = _sanitized_tail(stdout, environment)
        raise BackendError(
            "Worker backend exited unsuccessfully",
            details=details,
        )
    return stdout


def _sanitize_diagnostic_text(
    value: str,
    environment: Mapping[str, str],
) -> str:
    sanitized = value
    for name, secret in environment.items():
        if _SENSITIVE_NAME.search(name) and secret:
            sanitized = sanitized.replace(secret, "<redacted>")
    sanitized = _SENSITIVE_ASSIGNMENT.sub(r"\1\2<redacted>", sanitized)
    return _BEARER_SECRET.sub("Bearer <redacted>", sanitized)


def _sanitized_tail(value: str, environment: Mapping[str, str]) -> str:
    return _sanitize_diagnostic_text(value, environment)[
        -MAX_BACKEND_DIAGNOSTIC_CHARS:
    ]


def _sanitized_command(command: list[str], environment: Mapping[str, str]) -> str:
    rendered = shlex.join(command)
    sanitized = _sanitize_diagnostic_text(rendered, environment)
    if len(sanitized) <= MAX_BACKEND_DIAGNOSTIC_CHARS:
        return sanitized
    marker = "...[TRUNCATED_COMMAND]..."
    head_chars = MAX_BACKEND_DIAGNOSTIC_CHARS // 2
    tail_chars = MAX_BACKEND_DIAGNOSTIC_CHARS - len(marker) - head_chars
    return sanitized[:head_chars] + marker + sanitized[-tail_chars:]


def _terminate_process_tree(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        process.kill()
        process.wait()
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=1.0)
    except subprocess.TimeoutExpired:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()


_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", flags=re.DOTALL | re.IGNORECASE)


def _extract_balanced_json_object(text: str) -> str | None:
    start = text.find("{")
    while start != -1:
        depth = 0
        in_string = False
        escaped = False
        for index in range(start, len(text)):
            char = text[index]
            if in_string:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    candidate = text[start : index + 1]
                    try:
                        parsed = json.loads(candidate)
                    except json.JSONDecodeError:
                        break
                    if isinstance(parsed, dict):
                        return candidate
                    break
        start = text.find("{", start + 1)
    return None


def _decode_verdict_payload(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError as direct_error:
        for match in _FENCED_JSON_RE.finditer(text):
            try:
                parsed = json.loads(match.group(1))
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                return parsed
        balanced = _extract_balanced_json_object(text)
        if balanced is not None:
            return json.loads(balanced)
        raise direct_error


def _extract_verdict(raw: str, packet: TaskPacket) -> WorkerVerdict:
    try:
        value: Any = _decode_verdict_payload(raw)
        if isinstance(value, dict) and "result" in value:
            value = value["result"]
        if isinstance(value, dict) and "response" in value:
            value = value["response"]
        if isinstance(value, dict) and "structured_output" in value:
            value = value["structured_output"]
        if isinstance(value, str):
            value = _decode_verdict_payload(value)
        if not isinstance(value, dict):
            raise ValueError("backend result is not an object")
        verdict = WorkerVerdict.from_dict(value)
    except (json.JSONDecodeError, ContractError, TypeError, ValueError) as exc:
        raise BackendError("Worker backend returned an invalid verdict", details=str(exc)) from exc
    if verdict.role != packet.role or verdict.process_profile != packet.process_profile:
        raise BackendError("Worker verdict identity does not match the task")
    return verdict


class MockBackend(WorkerBackend):
    def execute(
        self,
        packet: TaskPacket,
        *,
        role_prompt: str,
        spec: BackendSpec,
        mcp_config: Path | None,
        cwd: Path,
    ) -> WorkerVerdict:
        del role_prompt, mcp_config, cwd, spec
        return _role_verdict(packet)


def _serialized_prompt(role_prompt: str, packet: TaskPacket) -> str:
    return (
        role_prompt
        + "\nTASK_PACKET_JSON\n"
        + json.dumps(packet.to_dict(), ensure_ascii=False, sort_keys=True)
    )


def _configured_cli_command(
    spec: BackendSpec,
    *,
    backend: str,
    prompt: str,
    mcp_config: Path | None,
) -> tuple[list[str], str | None]:
    if not spec.command:
        raise BackendError(
            f"{backend} non-interactive flags were not verified on this host; "
            "configure an explicit command in the trusted user profile"
        )
    command = list(spec.command)
    replacements = {
        "{prompt}": prompt,
        "{mcp_config}": str(mcp_config) if mcp_config is not None else "",
        "{model}": spec.model or "",
    }
    prompt_in_argument = False
    resolved: list[str] = []
    for argument in command + list(spec.extra_args):
        value = argument
        for token, replacement in replacements.items():
            if token in value:
                if token == "{prompt}":
                    prompt_in_argument = True
                value = value.replace(token, replacement)
        resolved.append(value)
    if not resolved or not (shutil.which(resolved[0]) or Path(resolved[0]).is_file()):
        raise BackendError(f"Worker backend command not found: {resolved[0] if resolved else ''}")
    return resolved, None if prompt_in_argument else prompt


class ClaudeBackend(WorkerBackend):
    def execute(
        self,
        packet: TaskPacket,
        *,
        role_prompt: str,
        spec: BackendSpec,
        mcp_config: Path | None,
        cwd: Path,
    ) -> WorkerVerdict:
        prompt = _serialized_prompt(role_prompt, packet)
        command = _command_command(spec, "claude")
        command += [
            "-p",
            "--no-session-persistence",
            "--strict-mcp-config",
            "--restricted",
            "--tools",
            "",
        ]
        if mcp_config is not None:
            command += ["--mcp-config", str(mcp_config)]
        command += [
            "--output-format",
            "json",
            "--json-schema",
            json.dumps(verdict_json_schema(), separators=(",", ":")),
        ]
        if spec.model:
            command += ["--model", spec.model]
        command += list(spec.extra_args)
        return _extract_verdict(
            _run_command(
                command,
                cwd=cwd,
                timeout=spec.timeout_seconds,
                prompt=prompt,
                backend="claude_cli",
            ),
            packet,
        )


class GeminiBackend(WorkerBackend):
    def execute(
        self,
        packet: TaskPacket,
        *,
        role_prompt: str,
        spec: BackendSpec,
        mcp_config: Path | None,
        cwd: Path,
    ) -> WorkerVerdict:
        if mcp_config is None:
            raise BackendError(
                "Gemini CLI requires an isolated MCP settings file",
                details={"role": packet.role},
            )
        command = _command_command(spec, "gemini")
        command += [
            "-p",
            _serialized_prompt(role_prompt, packet),
            "--output-format",
            "json",
            "--approval-mode=yolo",
        ]
        if spec.model:
            command += ["-m", spec.model]
        command += list(spec.extra_args)
        return _extract_verdict(
            _run_command(
                command,
                cwd=cwd,
                timeout=spec.timeout_seconds,
                env_overrides={"GEMINI_CLI_HOME": str(mcp_config.parent)},
                backend="gemini_cli",
            ),
            packet,
        )


class CodexBackend(WorkerBackend):
    def execute(
        self,
        packet: TaskPacket,
        *,
        role_prompt: str,
        spec: BackendSpec,
        mcp_config: Path | None,
        cwd: Path,
    ) -> WorkerVerdict:
        command, stdin_prompt = _configured_cli_command(
            spec,
            backend="codex_cli",
            prompt=_serialized_prompt(role_prompt, packet),
            mcp_config=mcp_config,
        )
        return _extract_verdict(
            _run_command(
                command,
                cwd=cwd,
                timeout=spec.timeout_seconds,
                prompt=stdin_prompt,
                backend="codex_cli",
            ),
            packet,
        )


def _copilot_cli_command(
    spec: BackendSpec,
    *,
    prompt: str,
    mcp_config: Path,
    cwd: Path,
) -> list[str]:
    command = _command_command(spec, "copilot")
    command += [
        "-C",
        str(cwd),
        "-p",
        prompt,
        "--output-format",
        "json",
        "--silent",
        "--disable-builtin-mcps",
        "--disable-client-telemetry",
        "--no-auto-update",
        "--no-custom-instructions",
        "--additional-mcp-config",
        f"@{mcp_config}",
    ]
    try:
        mcp_document = json.loads(mcp_config.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise BackendError(
            "Cannot read isolated Copilot MCP configuration",
            details={"backend": "copilot_cli", "path": str(mcp_config)},
        ) from exc
    servers = mcp_document.get("mcpServers") if isinstance(mcp_document, dict) else None
    if isinstance(servers, dict) and "walter" in servers:
        command += ["--allow-tool", "walter"]
    if spec.model is not None:
        command += ["--model", spec.model]
    command += list(spec.extra_args)
    return command


class CopilotBackend(WorkerBackend):
    def execute(
        self,
        packet: TaskPacket,
        *,
        role_prompt: str,
        spec: BackendSpec,
        mcp_config: Path | None,
        cwd: Path,
    ) -> WorkerVerdict:
        if mcp_config is None:
            raise BackendError(
                "Copilot CLI requires an isolated MCP configuration file",
                details={"backend": "copilot_cli", "role": packet.role},
            )
        command = _copilot_cli_command(
            spec,
            prompt=_serialized_prompt(role_prompt, packet),
            mcp_config=mcp_config,
            cwd=cwd,
        )
        return _extract_copilot_verdict(
            _run_command(
                command,
                cwd=cwd,
                timeout=spec.timeout_seconds,
                backend="copilot_cli",
                env_overrides={"COPILOT_HOME": str(mcp_config.parent)},
            ),
            packet,
        )


class AgyBackend(WorkerBackend):
    def execute(
        self,
        packet: TaskPacket,
        *,
        role_prompt: str,
        spec: BackendSpec,
        mcp_config: Path | None,
        cwd: Path,
    ) -> WorkerVerdict:
        del mcp_config
        command = _command_command(spec, "agy")
        command += [
            "-p",
            _serialized_prompt(role_prompt, packet),
            "--output-format",
            "json",
            "--json-schema",
            json.dumps(verdict_json_schema(), separators=(",", ":")),
            "--disable-slash-commands",
            "--dangerously-skip-permissions",
        ]
        if spec.model is not None:
            command += ["--model", spec.model]
        command += list(spec.extra_args)
        return _extract_verdict(
            _run_command(
                command,
                cwd=cwd,
                timeout=spec.timeout_seconds,
                backend="agy_cli",
            ),
            packet,
        )


def _extract_copilot_verdict(raw: str, packet: TaskPacket) -> WorkerVerdict:
    content: str | None = None
    for line in reversed(raw.splitlines()):
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if (
            isinstance(event, dict)
            and event.get("type") == "assistant.message"
            and isinstance(event.get("data"), dict)
            and isinstance(event["data"].get("content"), str)
        ):
            content = event["data"]["content"]
            break
    if content is None:
        return _extract_verdict(raw, packet)
    return _extract_verdict(content, packet)


class ConfiguredCliBackend(WorkerBackend):
    def __init__(self, backend: str) -> None:
        self.backend = backend

    def execute(
        self,
        packet: TaskPacket,
        *,
        role_prompt: str,
        spec: BackendSpec,
        mcp_config: Path | None,
        cwd: Path,
    ) -> WorkerVerdict:
        command, stdin_prompt = _configured_cli_command(
            spec,
            backend=self.backend,
            prompt=_serialized_prompt(role_prompt, packet),
            mcp_config=mcp_config,
        )
        return _extract_verdict(
            _run_command(
                command,
                cwd=cwd,
                timeout=spec.timeout_seconds,
                prompt=stdin_prompt,
                backend=self.backend,
            ),
            packet,
        )


class LMStudioBackend(WorkerBackend):
    def __init__(
        self,
        mcp_client_factory: Callable[..., MCPStdioClient] = MCPStdioClient,
    ) -> None:
        self.mcp_client_factory = mcp_client_factory

    def execute(
        self,
        packet: TaskPacket,
        *,
        role_prompt: str,
        spec: BackendSpec,
        mcp_config: Path | None,
        cwd: Path,
    ) -> WorkerVerdict:
        del mcp_config
        endpoint = _validate_lmstudio_endpoint(spec.endpoint)
        role = get_role(packet.role)
        deadline = time.monotonic() + spec.timeout_seconds
        loaded_models = self._loaded_models(endpoint, deadline)
        if not loaded_models:
            raise _backend_lmstudio_error(
                "LMSTUDIO_NO_MODEL_LOADED",
                "LM Studio has no loaded model",
                details={"endpoint": endpoint},
            )
        model = spec.model or loaded_models[0]
        if spec.model is not None and spec.model not in loaded_models:
            raise _backend_lmstudio_error(
                "LMSTUDIO_NO_MODEL_LOADED",
                "The configured LM Studio model is not loaded",
                details={
                    "model": spec.model,
                    "loaded_models": loaded_models,
                    "endpoint": endpoint,
                },
            )
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": role_prompt},
            {
                "role": "user",
                "content": json.dumps(packet.to_dict(), sort_keys=True),
            },
        ]
        if role.access_mode == "none":
            response_message = self._chat_completion(
                endpoint,
                model,
                messages,
                tools=[],
                deadline=deadline,
                structured_output=True,
            )
            if response_message.get("tool_calls"):
                raise _backend_lmstudio_error(
                    "LMSTUDIO_ZERO_MCP_VIOLATION",
                    "A zero-MCP role returned tool calls",
                    details={"role": packet.role},
                )
            return _final_lmstudio_verdict(response_message, packet)

        try:
            mcp_client = self.mcp_client_factory(
                role.mcp_role_id,
                cwd=cwd,
                total_deadline=deadline,
            )
            with mcp_client:
                mcp_tools = mcp_client.list_tools(
                    timeout=_remaining_seconds(deadline)
                )
                openai_tools, tool_names = _openai_tools(mcp_tools)
                consecutive_failure: tuple[str, str] | None = None
                consecutive_failure_count = 0
                for tool_turn in range(spec.max_tool_turns + 1):
                    response_message = self._chat_completion(
                        endpoint,
                        model,
                        messages,
                        tools=openai_tools,
                        deadline=deadline,
                    )
                    tool_calls = _validated_tool_calls(response_message)
                    if not tool_calls:
                        return _final_lmstudio_verdict(response_message, packet)
                    if tool_turn >= spec.max_tool_turns:
                        raise _backend_lmstudio_error(
                            "LMSTUDIO_MAX_TOOL_TURNS_EXCEEDED",
                            "LM Studio exceeded the configured tool-turn limit",
                            details={
                                "role": packet.role,
                                "max_tool_turns": spec.max_tool_turns,
                            },
                        )
                    messages.append(
                        {
                            "role": "assistant",
                            "content": response_message.get("content"),
                            "tool_calls": response_message["tool_calls"],
                        }
                    )
                    for tool_call in tool_calls:
                        call_id, tool_name, arguments, signature = tool_call
                        if tool_name not in tool_names:
                            raise _backend_lmstudio_error(
                                "LMSTUDIO_UNKNOWN_TOOL",
                                "LM Studio requested a tool outside the role toolset",
                                details={
                                    "role": packet.role,
                                    "tool": tool_name,
                                },
                            )
                        result = mcp_client.call_tool(
                            tool_name,
                            arguments,
                            timeout=_remaining_seconds(deadline),
                        )
                        failed = bool(result.get("isError"))
                        if failed:
                            if consecutive_failure == (tool_name, signature):
                                consecutive_failure_count += 1
                            else:
                                consecutive_failure = (tool_name, signature)
                                consecutive_failure_count = 1
                            if consecutive_failure_count >= 3:
                                raise _backend_lmstudio_error(
                                    "LMSTUDIO_REPEATED_TOOL_ERROR",
                                    "LM Studio repeated the same failing tool call",
                                    details={
                                        "role": packet.role,
                                        "tool": tool_name,
                                        "consecutive_errors": consecutive_failure_count,
                                    },
                                )
                        else:
                            consecutive_failure = None
                            consecutive_failure_count = 0
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": call_id,
                                "content": _tool_result_text(result),
                            }
                        )
        except BackendError:
            raise
        except MCPStdioError as exc:
            raise BackendError(
                "LM Studio MCP operation failed",
                details={
                    "error_code": exc.error_code,
                    "message": str(exc),
                    "details": exc.details,
                    "role": packet.role,
                },
            ) from exc
        raise _backend_lmstudio_error(
            "LMSTUDIO_MAX_TOOL_TURNS_EXCEEDED",
            "LM Studio tool loop ended without a verdict",
            details={"role": packet.role},
        )

    @staticmethod
    def _loaded_models(endpoint: str, deadline: float) -> list[str]:
        decoded = _lmstudio_json_request(
            f"{endpoint}/models",
            deadline=deadline,
        )
        data = decoded.get("data")
        if not isinstance(data, list):
            raise BackendError(
                "LM Studio models response is invalid",
                details={"error_code": "LMSTUDIO_INVALID_RESPONSE"},
            )
        return [
            item["id"]
            for item in data
            if isinstance(item, Mapping)
            and isinstance(item.get("id"), str)
            and item["id"]
        ]

    @staticmethod
    def _chat_completion(
        endpoint: str,
        model: str,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]],
        deadline: float,
        structured_output: bool = False,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        if structured_output:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "WorkerVerdict",
                    "schema": verdict_json_schema(),
                },
            }
        decoded = _lmstudio_json_request(
            f"{endpoint}/chat/completions",
            body=body,
            deadline=deadline,
            tool_calling=bool(tools),
        )
        try:
            message = decoded["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise BackendError(
                "LM Studio response has no assistant message",
                details={"error_code": "LMSTUDIO_INVALID_RESPONSE"},
            ) from exc
        if not isinstance(message, dict):
            raise BackendError(
                "LM Studio response has an invalid assistant message",
                details={"error_code": "LMSTUDIO_INVALID_RESPONSE"},
            )
        return message


def _validate_lmstudio_endpoint(endpoint: str) -> str:
    parsed = urlsplit(endpoint)
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise _backend_lmstudio_error(
            "LMSTUDIO_NON_LOOPBACK_ENDPOINT",
            "LM Studio endpoint must stay on the loopback interface",
            details={"endpoint": endpoint},
        )
    return endpoint.rstrip("/")


def _remaining_seconds(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise _backend_lmstudio_error(
            "LMSTUDIO_STEP_TIMEOUT",
            "LM Studio worker step timed out",
        )
    return remaining


def _lmstudio_json_request(
    url: str,
    *,
    body: dict[str, Any] | None = None,
    deadline: float,
    tool_calling: bool = False,
) -> dict[str, Any]:
    timeout = min(LMSTUDIO_CONNECT_TIMEOUT_SECONDS, _remaining_seconds(deadline))
    data = None
    headers: dict[str, str] = {}
    method = "GET"
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
        method = "POST"
    request = urllib.request.Request(
        url,
        data=data,
        headers=headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            watchdog = _ResponseReadDeadline(response, deadline)
            watchdog.start()
            try:
                payload = response.read().decode("utf-8")
            except BaseException as exc:
                if watchdog.expired.is_set():
                    raise TimeoutError("LM Studio worker deadline expired") from exc
                raise
            finally:
                watchdog.cancel()
            if watchdog.expired.is_set():
                raise TimeoutError("LM Studio worker deadline expired")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        details = {
            "status": exc.code,
            "url": url,
            "response": raw[-4000:],
        }
        lower = raw.lower()
        if tool_calling and any(
            marker in lower
            for marker in (
                "tool calling",
                "tool_calls",
                "tools are not supported",
                "does not support tools",
                "unsupported tool",
            )
        ):
            raise _backend_lmstudio_error(
                "LMSTUDIO_TOOL_CALLING_UNSUPPORTED",
                "The loaded LM Studio model rejected tool calling",
                details=details,
            ) from exc
        if exc.code in {404, 400} and any(
            marker in lower
            for marker in ("no model", "model not loaded", "unknown model")
        ):
            raise _backend_lmstudio_error(
                "LMSTUDIO_NO_MODEL_LOADED",
                "LM Studio rejected the requested model",
                details=details,
            ) from exc
        raise _backend_lmstudio_error(
            "LMSTUDIO_HTTP_ERROR",
            "LM Studio returned an HTTP error",
            details=details,
        ) from exc
    except TimeoutError as exc:
        raise _backend_lmstudio_error(
            "LMSTUDIO_STEP_TIMEOUT",
            "LM Studio worker step timed out",
            details={"url": url, "exception": type(exc).__name__, "message": str(exc)},
        ) from exc
    except (OSError, urllib.error.URLError) as exc:
        raise _backend_lmstudio_error(
            "LMSTUDIO_UNREACHABLE",
            "LM Studio is unreachable on the configured local endpoint",
            details={"url": url, "exception": type(exc).__name__, "message": str(exc)},
        ) from exc
    try:
        decoded = decode_json_object(payload, "LM Studio response")
    except ContractError as exc:
        raise _backend_lmstudio_error(
            "LMSTUDIO_INVALID_RESPONSE",
            "LM Studio returned invalid JSON",
            details=str(exc),
        ) from exc
    if not isinstance(decoded, dict):
        raise _backend_lmstudio_error(
            "LMSTUDIO_INVALID_RESPONSE",
            "LM Studio returned a non-object response",
        )
    return decoded


class _ResponseReadDeadline:
    def __init__(self, response: Any, deadline: float) -> None:
        self.response = response
        self.deadline = deadline
        self.expired = threading.Event()
        self._timer: threading.Timer | None = None

    def start(self) -> None:
        timer = threading.Timer(_remaining_seconds(self.deadline), self._expire)
        timer.daemon = True
        self._timer = timer
        timer.start()

    def cancel(self) -> None:
        if self._timer is not None:
            self._timer.cancel()

    def _expire(self) -> None:
        self.expired.set()
        file_object = getattr(self.response, "fp", None)
        raw = getattr(file_object, "raw", None)
        response_socket = getattr(raw, "_sock", None)
        if response_socket is not None:
            with suppress(OSError):
                response_socket.shutdown(socket.SHUT_RDWR)
        self.response.close()


def _backend_lmstudio_error(
    error_code: str,
    message: str,
    *,
    details: Any | None = None,
) -> BackendError:
    structured: dict[str, Any] = {"error_code": error_code}
    if details is not None:
        structured["details"] = details
    return BackendError(message, details=structured)


def _openai_tools(
    mcp_tools: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], set[str]]:
    converted: list[dict[str, Any]] = []
    names: set[str] = set()
    for tool in mcp_tools:
        name = tool.get("name")
        input_schema = tool.get("inputSchema")
        if (
            not isinstance(name, str)
            or not name
            or name in names
            or not isinstance(input_schema, dict)
        ):
            raise _backend_lmstudio_error(
                "MCP_INVALID_TOOL_SCHEMA",
                "MCP tools/list returned an invalid tool definition",
                details={"tool": tool},
            )
        names.add(name)
        function: dict[str, Any] = {
            "name": name,
            "parameters": input_schema,
        }
        if isinstance(tool.get("description"), str):
            function["description"] = tool["description"]
        converted.append({"type": "function", "function": function})
    return converted, names


def _validated_tool_calls(
    message: dict[str, Any],
) -> list[tuple[str, str, dict[str, Any], str]]:
    raw = message.get("tool_calls")
    if raw is None:
        return []
    if not isinstance(raw, list) or not raw:
        raise _backend_lmstudio_error(
            "LMSTUDIO_INVALID_TOOL_CALL",
            "LM Studio returned invalid tool_calls",
            details=raw,
        )
    calls: list[tuple[str, str, dict[str, Any], str]] = []
    for item in raw:
        if not isinstance(item, dict) or item.get("type") != "function":
            raise _backend_lmstudio_error(
                "LMSTUDIO_INVALID_TOOL_CALL",
                "LM Studio returned an invalid tool call",
                details=item,
            )
        function = item.get("function")
        call_id = item.get("id")
        if (
            not isinstance(call_id, str)
            or not call_id
            or not isinstance(function, dict)
            or not isinstance(function.get("name"), str)
            or not function["name"]
            or not isinstance(function.get("arguments"), str)
        ):
            raise _backend_lmstudio_error(
                "LMSTUDIO_INVALID_TOOL_CALL",
                "LM Studio returned an incomplete function call",
                details=item,
            )
        try:
            arguments = json.loads(function["arguments"])
        except json.JSONDecodeError as exc:
            raise _backend_lmstudio_error(
                "LMSTUDIO_INVALID_TOOL_ARGUMENTS",
                "LM Studio returned invalid JSON tool arguments",
                details={"tool": function["name"], "arguments": function["arguments"]},
            ) from exc
        if not isinstance(arguments, dict):
            raise _backend_lmstudio_error(
                "LMSTUDIO_INVALID_TOOL_ARGUMENTS",
                "LM Studio tool arguments must be a JSON object",
                details={"tool": function["name"], "arguments": arguments},
            )
        signature = json.dumps(arguments, sort_keys=True, separators=(",", ":"))
        calls.append((call_id, function["name"], arguments, signature))
    return calls


def _tool_result_text(result: Mapping[str, Any]) -> str:
    sanitized = _sanitize_tool_value(result)
    rendered = json.dumps(
        sanitized,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    if len(rendered) <= MAX_TOOL_OUTPUT_CHARS:
        return rendered
    marker = "...[TRUNCATED_TOOL_RESULT]"
    return rendered[: MAX_TOOL_OUTPUT_CHARS - len(marker)] + marker


def _sanitize_tool_value(
    value: Any,
    *,
    key: str = "",
    depth: int = 0,
) -> Any:
    if depth >= 8:
        return "[TRUNCATED_DEPTH]"
    if isinstance(value, str):
        binary_key = key.lower() in {
            "base64",
            "data",
            "image",
            "image_data",
            "blob",
        }
        if len(value) > 8_000 or (
            binary_key and len(value) > 1_024
        ) or value.startswith(("data:image/", "data:application/")):
            return f"[TRUNCATED_{key.upper() or 'TEXT'}:{len(value)}_CHARS]"
        return value
    if isinstance(value, Mapping):
        sanitized: dict[str, Any] = {}
        for index, (raw_key, item) in enumerate(value.items()):
            if index >= 100:
                sanitized["__truncated_keys__"] = len(value) - index
                break
            name = str(raw_key)
            sanitized[name] = _sanitize_tool_value(
                item,
                key=name,
                depth=depth + 1,
            )
        return sanitized
    if isinstance(value, list):
        return [
            _sanitize_tool_value(item, depth=depth + 1)
            for item in value[:100]
        ] + (
            [{"__truncated_items__": len(value) - 100}]
            if len(value) > 100
            else []
        )
    return value


def _final_lmstudio_verdict(
    message: dict[str, Any],
    packet: TaskPacket,
) -> WorkerVerdict:
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise _backend_lmstudio_error(
            "LMSTUDIO_MISSING_FINAL_CONTENT",
            "LM Studio response has no final verdict content",
        )
    return _extract_verdict(content, packet)


def create_backend(name: str) -> WorkerBackend:
    factories: dict[str, type[WorkerBackend] | WorkerBackend] = {
        "mock": MockBackend,
        "claude_cli": ClaudeBackend,
        "gemini_cli": GeminiBackend,
        "codex_cli": CodexBackend,
        "agy_cli": AgyBackend,
        "copilot_cli": CopilotBackend,
        "lmstudio_api": LMStudioBackend,
    }
    try:
        factory = factories[name]
    except KeyError as exc:
        raise BackendError(f"Unknown worker backend: {name}") from exc
    return factory() if isinstance(factory, type) else factory
