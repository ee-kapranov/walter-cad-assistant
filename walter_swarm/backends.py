"""Isolated worker backends with no shared conversation state."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from walter_bridge.runtime import sanitize_launch_environment

from .config import BackendSpec
from .contracts import TaskPacket, WorkerVerdict, decode_json_object, verdict_json_schema
from .errors import BackendError, ContractError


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
) -> str:
    environment = sanitize_launch_environment(os.environ)
    if env_overrides:
        environment.update(env_overrides)
    try:
        completed = subprocess.run(
            command,
            cwd=cwd,
            env=environment,
            input=prompt,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise BackendError("Worker backend timed out", details={"seconds": timeout}) from exc
    except OSError as exc:
        raise BackendError("Worker backend could not be started") from exc
    if completed.returncode != 0:
        raise BackendError(
            "Worker backend exited unsuccessfully",
            details={"returncode": completed.returncode, "stderr": completed.stderr[-4000:]},
        )
    return completed.stdout


def _extract_verdict(raw: str, packet: TaskPacket) -> WorkerVerdict:
    try:
        value: Any = json.loads(raw)
        if isinstance(value, dict) and "result" in value:
            value = value["result"]
        if isinstance(value, dict) and "response" in value:
            value = value["response"]
        if isinstance(value, dict) and "structured_output" in value:
            value = value["structured_output"]
        if isinstance(value, str):
            value = json.loads(value)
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
            ),
            packet,
        )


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
            ),
            packet,
        )


class LMStudioBackend(WorkerBackend):
    def execute(
        self,
        packet: TaskPacket,
        *,
        role_prompt: str,
        spec: BackendSpec,
        mcp_config: Path | None,
        cwd: Path,
    ) -> WorkerVerdict:
        del cwd
        if mcp_config is not None:
            raise BackendError(
                "LM Studio API mode cannot consume an ephemeral MCP config",
                details={"role": packet.role, "access_required": True},
            )
        body = {
            "model": spec.model or "local-model",
            "messages": [
                {"role": "system", "content": role_prompt},
                {"role": "user", "content": json.dumps(packet.to_dict(), sort_keys=True)},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "WorkerVerdict", "schema": verdict_json_schema()},
            },
            "temperature": 0,
        }
        request = urllib.request.Request(
            f"{spec.endpoint}/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=spec.timeout_seconds) as response:
                decoded = decode_json_object(
                    response.read().decode("utf-8"), "LM Studio response"
                )
        except (OSError, urllib.error.URLError, TimeoutError) as exc:
            raise BackendError("LM Studio request failed") from exc
        try:
            content = decoded["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise BackendError("LM Studio response has no completion content") from exc
        return _extract_verdict(str(content), packet)


def create_backend(name: str) -> WorkerBackend:
    factories: dict[str, type[WorkerBackend] | WorkerBackend] = {
        "mock": MockBackend,
        "claude_cli": ClaudeBackend,
        "gemini_cli": GeminiBackend,
        "codex_cli": CodexBackend,
        "agy_cli": ConfiguredCliBackend("agy_cli"),
        "copilot_cli": ConfiguredCliBackend("copilot_cli"),
        "lmstudio_api": LMStudioBackend,
    }
    try:
        factory = factories[name]
    except KeyError as exc:
        raise BackendError(f"Unknown worker backend: {name}") from exc
    return factory() if isinstance(factory, type) else factory
