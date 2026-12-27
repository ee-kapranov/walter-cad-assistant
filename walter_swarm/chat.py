"""Interactive W.A.L.T.E.R. engineering chat entrypoint."""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TextIO

from walter_bridge.banner import write_banner
from walter_bridge.runtime import bridge_token_path, sanitize_launch_environment
from walter_mcp.help import WalterHelpFormatter

from .config import BACKENDS, BackendSpec, SwarmConfig, trusted_config_path
from .contracts import TaskPacket
from .errors import BackendError, SwarmError
from .lock import release_lease
from .roles import PROCESS_PROFILES, ROLE_REGISTRY
from .runner import SwarmRunner
from .state import resolve_swarm_context

WALTER_SYSTEM_PROMPT = """You are W.A.L.T.E.R., an engineering assistant.
Speak to the engineer only as W.A.L.T.E.R. and use natural engineering language.
Do not expose raw JSON, TaskPacket, WorkerVerdict, swarm.lock, role identifiers,
or internal swarm implementation terms unless debug mode is explicitly active.
Silently inspect the project, durable state, and available evidence first.
Propose a concise engineering plan with scope, checks, and invariants.
Stop and wait for the engineer to type exactly "Go" before any mutation or worker run.
After approval, call `init_project_plan` directly with a route that exactly
matches the tool schema, then drive the project through `walter swarm step` or
`walter swarm run`. Do not ask for a second approval after initialization fails
because of a malformed tool call; correct the call from the tool result.
Report checkpoints and blockers in plain language.
If the engineer changes a constraint mid-flight, apply it with `walter swarm steer`
and continue safely. Never mutate FreeCAD directly from this chat host.
Use only the local project and explicitly requested external resources.
"""

EXTERNAL_CHAT_SYSTEM_PROMPT = """You are W.A.L.T.E.R., an engineering assistant.
Greet the engineer in one short sentence and wait for their CAD request.
Do not run git status, git log, or broad file searches on startup.
When asked to work on a project, check `walter swarm status` first, propose a
concise 3-line plan (goal, scope, verification), and wait for exact "Go".
After "Go", start and run the multi-agent pipeline via:
`walter swarm init --goal "<goal>" --task "<task>" [--process <profile>] [--roles <roles>]`
followed by `walter swarm run`.
If the engineer changes a constraint mid-flight, run `walter swarm steer --note "<note>"`
and continue safely. Summarize results in plain engineering language.
Never expose raw JSON, TaskPacket, WorkerVerdict, swarm.lock, or role IDs
unless debug mode is active.
Never mutate FreeCAD directly from this chat host.
Use only the local project and explicitly requested external resources.
"""

CHAT_BACKEND_ALIASES = {
    "agy": "agy_cli",
    "copilot": "copilot_cli",
    "claude": "claude_cli",
    "gemini": "gemini_cli",
    "lmstudio": "lmstudio_api",
}

DEFAULT_CONNECT_TIMEOUT_SECONDS = 15.0
DEFAULT_TURN_TIMEOUT_SECONDS = 20.0
SPINNER_FRAMES = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")

CHAT_TOOLS: tuple[dict[str, Any], ...] = (
    {
        "type": "function",
        "function": {
            "name": "get_project_status",
            "description": "Read the current W.A.L.T.E.R. project and workflow status.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "init_project_plan",
            "description": "Initialize the approved engineering plan.",
            "parameters": {
                "type": "object",
                "properties": {
                    "goal": {"type": "string"},
                    "route": {
                        "type": "array",
                        "minItems": 1,
                        "items": {
                            "type": "object",
                            "properties": {
                                "role": {
                                    "type": "string",
                                    "enum": sorted(ROLE_REGISTRY),
                                },
                                "process_profile": {
                                    "type": ["string", "null"],
                                    "enum": [None, *PROCESS_PROFILES],
                                },
                                "constraints_ledger": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                },
                                "expected_state": {"type": "string"},
                                "task": {"type": "string"},
                            },
                            "required": [
                                "role",
                                "process_profile",
                                "constraints_ledger",
                                "expected_state",
                                "task",
                            ],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["goal", "route"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_next_step",
            "description": "Execute the next approved workflow checkpoint.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "steer_constraints",
            "description": "Apply an engineer correction to the current plan.",
            "parameters": {
                "type": "object",
                "properties": {
                    "note": {"type": "string"},
                    "rewind_to": {"type": ["string", "null"]},
                },
                "required": ["note"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "release_lock",
            "description": "Release a stale workflow lease when no worker is active.",
            "parameters": {
                "type": "object",
                "properties": {"force": {"type": "boolean"}},
                "additionalProperties": False,
            },
        },
    },
)


def _command(spec: BackendSpec, default: str) -> list[str]:
    command = list(spec.command) if spec.command else [default]
    if not command or not (shutil.which(command[0]) or Path(command[0]).is_file()):
        raise BackendError(
            f"Chat backend command not found: {command[0] if command else default}",
            details={
                "hint": f"Run `walter swarm setup --backend {spec.backend}` "
                "with an available command."
            },
        )
    return command


def _reject_mcp_launch_args(spec: BackendSpec, forbidden: frozenset[str]) -> None:
    configured_arguments = (*spec.command[1:], *spec.extra_args)
    for argument in configured_arguments:
        option = argument.partition("=")[0]
        if option in forbidden:
            raise BackendError(
                "Interactive chat cannot be configured with additional MCP servers",
                details={"backend": spec.backend, "option": option},
            )


def build_copilot_chat_command(
    spec: BackendSpec,
    project_root: Path,
    *,
    prompt: str = WALTER_SYSTEM_PROMPT,
    disabled_mcp_servers: Sequence[str] = (),
) -> list[str]:
    _reject_mcp_launch_args(
        spec,
        frozenset(
            {
                "--additional-mcp-config",
                "--enable-mcp-server",
            }
        ),
    )
    command = _command(spec, "copilot")
    command += [
        "-C",
        str(project_root),
        "--disable-builtin-mcps",
        "--disable-client-telemetry",
        "--no-auto-update",
        "--no-custom-instructions",
    ]
    if spec.model:
        command += ["--model", spec.model]
    command += list(spec.extra_args)
    for server_name in sorted({"walter", *disabled_mcp_servers}):
        command += ["--disable-mcp-server", server_name]
    command += ["-i", prompt]
    return command


def build_agy_chat_command(
    spec: BackendSpec,
    project_root: Path,
    *,
    prompt: str = WALTER_SYSTEM_PROMPT,
) -> list[str]:
    command = _command(spec, "agy")
    command += ["--add-dir", str(project_root)]
    if spec.model:
        command += ["--model", spec.model]
    command += list(spec.extra_args)
    command += ["-i", prompt]
    return command


def build_claude_chat_command(
    spec: BackendSpec,
    project_root: Path,
    mcp_config: Path,
    *,
    prompt: str = WALTER_SYSTEM_PROMPT,
) -> list[str]:
    _reject_mcp_launch_args(spec, frozenset({"--mcp-config"}))
    command = _command(spec, "claude")
    command += [
        "--bare",
        "--system-prompt",
        prompt,
        "--mcp-config",
        str(mcp_config),
        "--strict-mcp-config",
        "--permission-mode",
        "dontAsk",
        "--tools",
        "Bash,Read",
    ]
    if spec.model:
        command += ["--model", spec.model]
    command += list(spec.extra_args)
    return command


def _parse_jsonc(text: str, path: Path) -> Any:
    cleaned: list[str] = []
    index = 0
    in_string = False
    escaped = False
    while index < len(text):
        character = text[index]
        if in_string:
            cleaned.append(character)
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
            index += 1
            continue
        if character == '"':
            in_string = True
            cleaned.append(character)
            index += 1
            continue
        if character == "/" and index + 1 < len(text):
            next_character = text[index + 1]
            if next_character == "/":
                index += 2
                while index < len(text) and text[index] not in "\r\n":
                    index += 1
                continue
            if next_character == "*":
                index += 2
                while index + 1 < len(text) and text[index : index + 2] != "*/":
                    if text[index] in "\r\n":
                        cleaned.append(text[index])
                    index += 1
                if index + 1 >= len(text):
                    raise BackendError(
                        "Cannot isolate invalid workspace MCP configuration",
                        details={"path": str(path), "hint": "Close the block comment."},
                    )
                index += 2
                continue
        cleaned.append(character)
        index += 1

    uncommented = "".join(cleaned)
    compacted: list[str] = []
    index = 0
    in_string = False
    escaped = False
    while index < len(uncommented):
        character = uncommented[index]
        if not in_string and character == ",":
            lookahead = index + 1
            while lookahead < len(uncommented) and uncommented[lookahead].isspace():
                lookahead += 1
            if lookahead < len(uncommented) and uncommented[lookahead] in "}]":
                index += 1
                continue
        compacted.append(character)
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
        elif character == '"':
            in_string = True
        index += 1
    try:
        return json.loads("".join(compacted))
    except json.JSONDecodeError as exc:
        raise BackendError(
            "Cannot isolate invalid workspace MCP configuration",
            details={
                "path": str(path),
                "line": exc.lineno,
                "column": exc.colno,
            },
        ) from exc


def _workspace_mcp_server_names(project_root: Path) -> tuple[str, ...]:
    current = project_root.resolve()
    paths: list[Path] = []
    while True:
        paths.extend((current / ".mcp.json", current / ".github" / "mcp.json"))
        if (current / ".git").exists() or current.parent == current:
            break
        current = current.parent

    names: set[str] = set()
    for path in paths:
        if not path.is_file():
            continue
        try:
            raw_document = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise BackendError(
                "Cannot read workspace MCP configuration",
                details={"path": str(path)},
            ) from exc
        document = _parse_jsonc(raw_document, path)
        if not isinstance(document, Mapping):
            raise BackendError(
                "Workspace MCP configuration must be a JSON object",
                details={"path": str(path)},
            )
        servers = document.get("mcpServers", {})
        if not isinstance(servers, Mapping):
            raise BackendError(
                "Workspace MCP configuration has invalid mcpServers",
                details={"path": str(path)},
            )
        names.update(name for name in servers if isinstance(name, str))
    return tuple(sorted(names))


def _private_directory() -> Path:
    path = Path(tempfile.mkdtemp(prefix="walter-chat-"))
    if os.name != "nt":
        path.chmod(0o700)
    return path


def isolated_chat_environment(home: Path) -> dict[str, str]:
    real_swarm_config = trusted_config_path()
    real_token_path = bridge_token_path()
    environment = sanitize_launch_environment(os.environ)
    copilot_home = home / ".copilot"
    cache_home = home / ".cache"
    config_home = home / ".config"
    copilot_home.mkdir(mode=0o700)
    cache_home.mkdir(mode=0o700)
    (copilot_home / "mcp-config.json").write_text(
        '{"mcpServers":{}}\n',
        encoding="utf-8",
    )
    if os.name != "nt":
        for path in (copilot_home, cache_home, copilot_home / "mcp-config.json"):
            path.chmod(0o700 if path.is_dir() else 0o600)
    if real_swarm_config.is_file() and not real_swarm_config.is_symlink():
        isolated_walter_dir = config_home / "walter-cad"
        isolated_walter_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        copied_config = isolated_walter_dir / "swarm_config.json"
        copied_config.write_bytes(real_swarm_config.read_bytes())
        if os.name != "nt":
            config_home.chmod(0o700)
            isolated_walter_dir.chmod(0o700)
            copied_config.chmod(0o600)
    if "WALTER_BRIDGE_TOKEN_FILE" not in environment and real_token_path.is_file():
        environment["WALTER_BRIDGE_TOKEN_FILE"] = str(real_token_path)
    environment.update(
        {
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(config_home),
            "XDG_CACHE_HOME": str(cache_home),
            "COPILOT_HOME": str(copilot_home),
            "COPILOT_CACHE_HOME": str(cache_home / "copilot"),
            "COPILOT_TELEMETRY_DISABLED": "true",
        }
    )
    return environment


def _run_external_chat(
    spec: BackendSpec,
    project_root: Path,
    *,
    debug: bool,
) -> int:
    if spec.backend == "gemini_cli":
        raise BackendError(
            "Gemini interactive flags were not verified on this host",
            details={"hint": "Configure `--backend agy_cli`, `copilot_cli`, or `claude_cli`."},
        )
    if spec.backend not in {"agy_cli", "copilot_cli", "claude_cli"}:
        raise BackendError(f"{spec.backend} is not an interactive terminal backend")
    prompt = EXTERNAL_CHAT_SYSTEM_PROMPT + (
        "\nDebug mode is active; structured diagnostics may be shown to the engineer."
        if debug
        else ""
    )
    if spec.backend == "agy_cli":
        environment = sanitize_launch_environment(os.environ)
        real_token_path = bridge_token_path()
        if "WALTER_BRIDGE_TOKEN_FILE" not in environment and real_token_path.is_file():
            environment["WALTER_BRIDGE_TOKEN_FILE"] = str(real_token_path)
        write_banner(sys.stdout)
        command = build_agy_chat_command(spec, project_root, prompt=prompt)
        completed = subprocess.run(
            command,
            cwd=project_root,
            env=environment,
            check=False,
        )
        return completed.returncode
    isolated_home = _private_directory()
    try:
        environment = isolated_chat_environment(isolated_home)
        empty_mcp = isolated_home / "empty-mcp.json"
        empty_mcp.write_text('{"mcpServers":{}}\n', encoding="utf-8")
        if os.name != "nt":
            empty_mcp.chmod(0o600)
        write_banner(sys.stdout)
        if spec.backend == "copilot_cli":
            command = build_copilot_chat_command(
                spec,
                project_root,
                prompt=prompt,
                disabled_mcp_servers=_workspace_mcp_server_names(project_root),
            )
            environment["COPILOT_CUSTOM_INSTRUCTIONS_DIRS"] = str(isolated_home)
        else:
            command = build_claude_chat_command(
                spec,
                project_root,
                empty_mcp,
                prompt=prompt,
            )
        completed = subprocess.run(
            command,
            cwd=project_root,
            env=environment,
            check=False,
        )
        return completed.returncode
    finally:
        shutil.rmtree(isolated_home)


class ChatDiagnostics:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or Path("/tmp/walter.log")

    def write(self, stage: str, **details: Any) -> None:
        event = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "stage": stage,
            **details,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if os.name != "nt" and self.path.parent != Path("/tmp"):
            self.path.parent.chmod(0o700)
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
        if os.name != "nt":
            self.path.chmod(0o600)


class LiveStatus:
    def __init__(
        self,
        output: TextIO,
        diagnostics: ChatDiagnostics,
        *,
        interval: float = 0.1,
    ) -> None:
        self.output = output
        self.diagnostics = diagnostics
        self.interval = interval
        self.stage = "Sending request..."
        self.started_at = 0.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._visible = False
        self._lock = threading.Lock()
        self._frame = 0

    def start(self) -> None:
        self.started_at = time.monotonic()
        self._render(0)
        self._thread = threading.Thread(
            target=self._run,
            daemon=True,
            name="walter-chat-status",
        )
        self._thread.start()

    def update(self, stage: str) -> None:
        with self._lock:
            self.stage = stage
            self._frame += 1
            frame = self._frame
        self.diagnostics.write(stage_transition=stage, stage="status")
        self._render(frame)

    def clear(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=self.interval * 3)
        with self._lock:
            if self._visible:
                self.output.write("\r" + (" " * 100) + "\r")
                self.output.flush()
                self._visible = False

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            with self._lock:
                self._frame += 1
                frame = self._frame
            self._render(frame)

    def _render(self, frame: int) -> None:
        elapsed = time.monotonic() - self.started_at
        with self._lock:
            stage = self.stage
            text = (
                f"\r{SPINNER_FRAMES[frame % len(SPINNER_FRAMES)]} "
                f"[{elapsed:.1f}s] {stage}"
            )
            self.output.write(text)
            self.output.flush()
            self._visible = True


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("request deadline exceeded")
    return remaining


def _request_timeout(deadline: float) -> float:
    return _remaining(deadline)


class _ResponseDeadline:
    def __init__(self, response: Any, deadline: float) -> None:
        self.response = response
        self.deadline = deadline
        self.expired = threading.Event()
        self._timer: threading.Timer | None = None

    def start(self) -> None:
        remaining = _remaining(self.deadline)
        timer = threading.Timer(remaining, self._expire)
        timer.daemon = True
        self._timer = timer
        timer.start()

    def cancel(self) -> None:
        timer = self._timer
        if timer is not None:
            timer.cancel()

    def _expire(self) -> None:
        self.expired.set()
        response_socket = _response_socket(self.response)
        if response_socket is not None:
            with suppress(OSError):
                response_socket.shutdown(socket.SHUT_RDWR)
        self.response.close()


def _response_socket(response: Any) -> Any | None:
    file_object = getattr(response, "fp", None)
    raw = getattr(file_object, "raw", None)
    return getattr(raw, "_sock", None)


def _lmstudio_request(
    spec: BackendSpec,
    path: str,
    *,
    body: dict[str, Any] | None = None,
    deadline: float | None = None,
    timeout_seconds: float | None = None,
    connect_timeout: float = DEFAULT_CONNECT_TIMEOUT_SECONDS,
    stream_handler: Callable[[Any, float, LiveStatus], dict[str, Any]]
    | None = None,
    status: LiveStatus | None = None,
) -> dict[str, Any]:
    request_deadline = deadline or (time.monotonic() + spec.timeout_seconds)
    configured_timeout = timeout_seconds or spec.timeout_seconds
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        f"{spec.endpoint.rstrip('/')}/{path.lstrip('/')}",
        data=data,
        headers={"Content-Type": "application/json"} if data else {},
        method="POST" if data else "GET",
    )
    try:
        with urllib.request.urlopen(
            request,
            timeout=_request_timeout(request_deadline),
        ) as response:
            watchdog = _ResponseDeadline(response, request_deadline)
            watchdog.start()
            try:
                if stream_handler is not None and status is not None:
                    value = stream_handler(response, request_deadline, status)
                else:
                    value = json.loads(response.read().decode("utf-8"))
            except BaseException as exc:
                if watchdog.expired.is_set():
                    raise TimeoutError("request deadline exceeded") from exc
                raise
            finally:
                watchdog.cancel()
            if watchdog.expired.is_set():
                raise TimeoutError("request deadline exceeded")
    except urllib.error.HTTPError as exc:
        raise BackendError(
            "LM Studio returned an HTTP error",
            details={"status": exc.code, "response": exc.read().decode("utf-8", errors="replace")},
        ) from exc
    except TimeoutError as exc:
        raise BackendError(
            f"LM Studio request timed out after {configured_timeout:g} seconds",
            details={
                "error_code": "LMSTUDIO_TIMEOUT",
                "seconds": configured_timeout,
            },
        ) from exc
    except (OSError, urllib.error.URLError) as exc:
        raise BackendError(
            "LM Studio is offline",
            details={
                "error_code": "LMSTUDIO_UNREACHABLE",
                "hint": "lms server start --bind 127.0.0.1 --port 1234",
            },
        ) from exc
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise BackendError("LM Studio returned invalid JSON") from exc
    if not isinstance(value, dict):
        raise BackendError("LM Studio returned an invalid response")
    return value


def _runner(
    project_root: Path,
    *,
    spec: BackendSpec,
) -> SwarmRunner:
    context = resolve_swarm_context(project_root, project_root=project_root)
    config = SwarmConfig(default=spec, roles={})
    return SwarmRunner(
        context.document_path,
        project_root=context.project_root,
        target_documents=context.target_documents,
        project_documents=context.project_documents,
        config=config,
    )


def dispatch_chat_tool(
    runner: SwarmRunner,
    name: str,
    arguments: Mapping[str, Any],
    *,
    deadline: float | None = None,
) -> dict[str, Any]:
    if name == "get_project_status":
        if arguments:
            raise ValueError("get_project_status accepts no arguments")
        return runner.status()
    if name == "init_project_plan":
        route = arguments.get("route")
        if not isinstance(route, list):
            raise ValueError("init_project_plan.route must be an array")
        return runner.init(
            [TaskPacket.from_dict(packet) for packet in route],
            goal=str(arguments.get("goal", "")).strip(),
        )
    if name == "run_next_step":
        if arguments:
            raise ValueError("run_next_step accepts no arguments")
        if deadline is None:
            return runner.step()
        pending = runner.store.load().get("pending_packet")
        role = pending.get("role") if isinstance(pending, Mapping) else None
        configured_spec = (
            runner.config.for_role(role)
            if isinstance(role, str)
            else runner.config.default
        )
        return runner.step(
            spec_override=dataclasses.replace(
                configured_spec,
                timeout_seconds=_remaining(deadline),
            )
        )
    if name == "steer_constraints":
        note = arguments.get("note")
        if not isinstance(note, str):
            raise ValueError("steer_constraints.note must be a string")
        rewind_to = arguments.get("rewind_to")
        if rewind_to is not None and not isinstance(rewind_to, str):
            raise ValueError("steer_constraints.rewind_to must be a string or null")
        return runner.steer(note, rewind_to=rewind_to)
    if name == "release_lock":
        return {"released": release_lease(runner.lease_path, force=bool(arguments.get("force")))}
    raise ValueError(f"Unknown W.A.L.T.E.R. chat tool: {name}")


class LMStudioChatREPL:
    def __init__(
        self,
        spec: BackendSpec,
        runner: SwarmRunner,
        *,
        debug: bool = False,
        input_func: Callable[[str], str] = input,
        output: TextIO = sys.stdout,
        turn_timeout: float = DEFAULT_TURN_TIMEOUT_SECONDS,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT_SECONDS,
        diagnostics: ChatDiagnostics | None = None,
    ) -> None:
        if turn_timeout <= 0:
            raise ValueError("turn_timeout must be positive")
        if connect_timeout <= 0:
            raise ValueError("connect_timeout must be positive")
        self.spec = spec
        self.runner = runner
        self.debug = debug
        self.input_func = input_func
        self.output = output
        self.turn_timeout = turn_timeout
        self.connect_timeout = connect_timeout
        self.diagnostics = diagnostics or ChatDiagnostics()
        self.messages: list[dict[str, Any]] = [
            {"role": "system", "content": WALTER_SYSTEM_PROMPT},
        ]

    def _models(self) -> list[str]:
        data = _lmstudio_request(
            self.spec,
            "models",
            deadline=time.monotonic() + self.connect_timeout,
            timeout_seconds=self.connect_timeout,
            connect_timeout=self.connect_timeout,
        ).get("data")
        if not isinstance(data, list):
            raise BackendError("LM Studio models response is invalid")
        return [
            item["id"]
            for item in data
            if isinstance(item, Mapping) and isinstance(item.get("id"), str)
        ]

    def _completion(
        self,
        model: str,
        deadline: float,
        status: LiveStatus,
    ) -> dict[str, Any]:
        status.update("Waiting for response...")
        response = _lmstudio_request(
            self.spec,
            "chat/completions",
            body={
                "model": model,
                "messages": self.messages,
                "tools": CHAT_TOOLS,
                "tool_choice": "auto",
                "temperature": 0,
                "stream": True,
            },
            deadline=deadline,
            timeout_seconds=self.turn_timeout,
            connect_timeout=self.connect_timeout,
            stream_handler=self._stream_response,
            status=status,
        )
        if not isinstance(response, dict):
            raise BackendError("LM Studio assistant message is invalid")
        return response

    def _stream_response(
        self,
        response: Any,
        deadline: float,
        status: LiveStatus,
    ) -> dict[str, Any]:
        message: dict[str, Any] = {"role": "assistant", "content": ""}
        calls_by_index: dict[int, dict[str, Any]] = {}
        streamed = False
        saw_valid_payload = False
        raw_lines: list[str] = []

        def parse_stream_payload(raw_payload: str) -> None:
            nonlocal message, saw_valid_payload, streamed
            try:
                payload = json.loads(raw_payload)
                if not isinstance(payload, dict):
                    raise TypeError("SSE payload must be a JSON object")
                choices = payload.get("choices")
                if not isinstance(choices, list):
                    raise TypeError("SSE payload choices must be an array")
                if not choices:
                    saw_valid_payload = True
                    return
                choice = choices[0]
                if not isinstance(choice, dict):
                    raise TypeError("SSE choice must be an object")
                delta = choice.get("delta", {})
                if delta is None:
                    delta = {}
                if not isinstance(delta, dict):
                    raise TypeError("SSE delta must be an object")
            except (json.JSONDecodeError, TypeError) as exc:
                self.diagnostics.write(
                    "lmstudio_parse_error",
                    raw_payload=raw_payload,
                    parse_error=f"{type(exc).__name__}: {exc}",
                )
                raise BackendError("LM Studio response is invalid") from exc

            saw_valid_payload = True
            content = delta.get("content")
            if isinstance(content, str) and content:
                if not streamed:
                    status.clear()
                    self.diagnostics.write("first_token")
                    self.output.write("W.A.L.T.E.R.: ")
                    streamed = True
                message["content"] += content
                self.output.write(content)
                self.output.flush()
            tool_calls = delta.get("tool_calls")
            if isinstance(tool_calls, list):
                try:
                    for part in tool_calls:
                        if not isinstance(part, dict):
                            raise TypeError("SSE tool call must be an object")
                        index = int(part.get("index", 0))
                        call = calls_by_index.setdefault(
                            index,
                            {
                                "id": "",
                                "type": "function",
                                "function": {"name": "", "arguments": ""},
                            },
                        )
                        if isinstance(part.get("id"), str):
                            call["id"] += part["id"]
                        function = part.get("function")
                        if isinstance(function, dict):
                            if isinstance(function.get("name"), str):
                                call["function"]["name"] += function["name"]
                            if isinstance(function.get("arguments"), str):
                                call["function"]["arguments"] += function["arguments"]
                except (TypeError, ValueError) as exc:
                    self.diagnostics.write(
                        "lmstudio_parse_error",
                        raw_payload=raw_payload,
                        parse_error=f"{type(exc).__name__}: {exc}",
                    )
                    raise BackendError("LM Studio response is invalid") from exc

        event_data: list[str] = []
        while True:
            _remaining(deadline)
            line = response.readline()
            if not line:
                break
            decoded_line = line.decode("utf-8", errors="replace").rstrip("\r\n")
            if not decoded_line:
                if event_data:
                    data = "\n".join(event_data)
                    event_data.clear()
                    if data == "[DONE]":
                        break
                    parse_stream_payload(data)
                continue
            if decoded_line.startswith((":", "event:", "id:", "retry:")):
                continue
            if not decoded_line.startswith("data:"):
                if not saw_valid_payload and not streamed and not calls_by_index:
                    raw_lines.append(decoded_line)
                continue
            data = decoded_line[5:].lstrip()
            if data:
                event_data.append(data)
        if event_data:
            data = "\n".join(event_data)
            if data != "[DONE]":
                parse_stream_payload(data)
        if raw_lines and not saw_valid_payload and not streamed and not calls_by_index:
            raw_payload = "\n".join(raw_lines)
            try:
                value = json.loads(raw_payload)
                if not isinstance(value, dict):
                    raise TypeError("response must be a JSON object")
                message_value = value["choices"][0]["message"]
                if not isinstance(message_value, dict):
                    raise TypeError("assistant message must be an object")
                message = message_value
            except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
                self.diagnostics.write(
                    "lmstudio_parse_error",
                    raw_payload=raw_payload,
                    parse_error=f"{type(exc).__name__}: {exc}",
                )
                raise BackendError("LM Studio response is invalid") from exc
        elif not saw_valid_payload and not streamed and not calls_by_index:
            raise BackendError("LM Studio returned an empty streaming response")
        elif calls_by_index:
            message["tool_calls"] = [
                calls_by_index[index] for index in sorted(calls_by_index)
            ]
        if streamed:
            self.output.write("\n")
            self.output.flush()
        return message

    def _dispatch(
        self,
        calls: list[dict[str, Any]],
        deadline: float,
        status: LiveStatus,
    ) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        for call in calls:
            function_name = ""
            try:
                function = call["function"]
                name = function["name"]
                function_name = str(name)
                status.update(f"Running tool: {name}...")
                self.diagnostics.write("tool_start", tool=name)
                raw_arguments = function.get("arguments", "{}")
                arguments = json.loads(raw_arguments)
                if not isinstance(arguments, dict):
                    raise ValueError("tool arguments must be an object")
                result = dispatch_chat_tool(
                    self.runner,
                    name,
                    arguments,
                    deadline=deadline,
                )
                rendered = json.dumps(result, ensure_ascii=False, sort_keys=True)
                if self.debug:
                    print(f"[debug] {name}: {rendered}", file=self.output)
                self.diagnostics.write("tool_end", tool=name, ok=True)
            except (BackendError, TimeoutError) as exc:
                self.diagnostics.write(
                    "tool_end",
                    tool=function_name or "unknown",
                    ok=False,
                    error=str(exc),
                )
                raise
            except (KeyError, TypeError, ValueError, json.JSONDecodeError, SwarmError) as exc:
                self.diagnostics.write(
                    "tool_end",
                    tool=function_name or "unknown",
                    ok=False,
                    error=str(exc),
                )
                rendered = json.dumps(
                    {
                        "ok": False,
                        "error": str(exc),
                        "error_type": type(exc).__name__,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.get("id", "tool-call"),
                    "content": rendered,
                }
            )
        return messages

    def _run_turn(self, model: str, content: str) -> None:
        deadline = time.monotonic() + self.turn_timeout
        self.messages.append({"role": "user", "content": content})
        starting_messages = len(self.messages) - 1
        status = LiveStatus(self.output, self.diagnostics)
        self.diagnostics.write(
            "request_start",
            timeout_seconds=self.turn_timeout,
        )
        status.start()
        try:
            for tool_turn in range(self.spec.max_tool_turns + 1):
                status.update("Sending request...")
                message = self._completion(model, deadline, status)
                self.messages.append(message)
                calls = message.get("tool_calls")
                if not isinstance(calls, list) or not calls:
                    if message.get("content") and not status._stop.is_set():
                        status.clear()
                        self.diagnostics.write("first_token")
                        print(
                            f"W.A.L.T.E.R.: {message.get('content') or '(no response)'}",
                            file=self.output,
                            flush=True,
                        )
                    elif not message.get("content"):
                        status.clear()
                        print(
                            "\nW.A.L.T.E.R.: (no response)",
                            file=self.output,
                            flush=True,
                        )
                    self.diagnostics.write("done")
                    return
                if tool_turn >= self.spec.max_tool_turns:
                    raise BackendError("Chat tool-turn limit exceeded")
                self.messages.extend(self._dispatch(calls, deadline, status))
            raise BackendError("Chat request ended without a response")
        except KeyboardInterrupt:
            del self.messages[starting_messages:]
            self.diagnostics.write("error", error_type="Cancelled", message="cancelled")
            status.clear()
            print("\n[Cancelled]", file=self.output, flush=True)
        except (BackendError, SwarmError, TimeoutError, OSError, ValueError) as exc:
            del self.messages[starting_messages:]
            reason = (
                f"request timed out after {self.turn_timeout:g} seconds"
                if isinstance(exc, TimeoutError)
                else str(exc)
            )
            self.diagnostics.write(
                "error",
                error_type=type(exc).__name__,
                message=reason,
            )
            status.clear()
            print(f"\n[Error: {reason}]", file=self.output, flush=True)
        finally:
            status.clear()

    @staticmethod
    def _is_go(line: str) -> bool:
        normalized = line.strip().lower()
        return normalized in {"go", '"go"'}

    def _handle_approval(self, line: str) -> bool:
        if not self._is_go(line):
            return False
        state = self.runner.store.load()
        if state.get("status") != "READY" or not isinstance(
            state.get("pending_packet"), Mapping
        ):
            return False
        if self.runner.lease_path.exists():
            try:
                release_lease(self.runner.lease_path)
            except SwarmError as exc:
                self.diagnostics.write(
                    "approval_lease_release_error",
                    error_type=type(exc).__name__,
                    message=str(exc),
                )
        try:
            state = self.runner.step()
        except SwarmError as exc:
            self.diagnostics.write(
                "approval_error",
                error_type=type(exc).__name__,
                message=str(exc),
            )
            print(
                f"\n[Error: {exc}; use /unlock to release a stale workflow lease]",
                file=self.output,
                flush=True,
            )
            return True
        workflow_state = state.get("state")
        workflow_status = (
            workflow_state.get("status")
            if isinstance(workflow_state, Mapping)
            else state.get("status")
        )
        print(
            f"\nW.A.L.T.E.R.: Approval received; workflow status is "
            f"{workflow_status or 'unknown'}.",
            file=self.output,
            flush=True,
        )
        return True

    def _handle_unlock(self) -> None:
        try:
            released = release_lease(self.runner.lease_path)
        except SwarmError as exc:
            self.diagnostics.write(
                "unlock_error",
                error_type=type(exc).__name__,
                message=str(exc),
            )
            print(f"\n[Error: {exc}]", file=self.output, flush=True)
            return
        message = (
            "Stale workflow lease released."
            if released
            else "No workflow lease needs to be released."
        )
        print(f"\nW.A.L.T.E.R.: {message}", file=self.output, flush=True)

    def run(self) -> int:
        models = self._models()
        if not models:
            raise BackendError("LM Studio has no loaded model")
        model = self.spec.model or models[0]
        if self.spec.model is not None and model not in models:
            raise BackendError(
                "The configured LM Studio model is not loaded",
                details={"model": model, "loaded_models": models},
            )
        write_banner(self.output)
        print("W.A.L.T.E.R. is ready. Type /exit to leave.", file=self.output)
        while True:
            try:
                line = self.input_func("You: ")
            except (EOFError, KeyboardInterrupt):
                print("\nConversation closed.", file=self.output)
                return 0
            if line.strip() in {"/exit", "/quit"}:
                return 0
            if line.strip().lower() == "/unlock":
                self._handle_unlock()
                continue
            if not line.strip():
                continue
            if self._handle_approval(line):
                continue
            self._run_turn(model, line)


def _chat_spec(backend_override: str | None) -> BackendSpec:
    config = SwarmConfig.load()
    selected = backend_override
    if selected is not None:
        selected = CHAT_BACKEND_ALIASES.get(selected, selected)
        if selected not in BACKENDS:
            raise ValueError(f"Unsupported chat backend: {backend_override}")
        return BackendSpec(
            backend=selected,
            model=config.default.model,
            timeout_seconds=config.default.timeout_seconds,
            command=config.default.command if selected == config.default.backend else (),
            endpoint=config.default.endpoint,
            extra_args=(
                config.default.extra_args if selected == config.default.backend else ()
            ),
            max_tool_turns=config.default.max_tool_turns,
        )
    if not trusted_config_path().is_file() or config.default.backend == "mock":
        raise BackendError(
            "No interactive W.A.L.T.E.R. backend is configured",
            details={
                "hint": "Run `walter swarm setup --backend copilot_cli` "
                "(or `claude_cli` / `lmstudio_api`)."
            },
        )
    return config.default


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="walter chat",
        description="Start isolated interactive engineering chat with W.A.L.T.E.R.",
        formatter_class=WalterHelpFormatter,
    )
    parser.add_argument(
        "--backend",
        choices=sorted(set(BACKENDS) | set(CHAT_BACKEND_ALIASES)),
        help="Override the trusted default chat backend",
    )
    parser.add_argument(
        "--project-root",
        metavar="PATH",
        help="Explicit project root; otherwise resolved upward from CWD",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Expose internal tool dispatch and structured diagnostics",
    )
    parser.add_argument(
        "--request-timeout",
        type=float,
        default=None,
        metavar="SECONDS",
        help="Overall chat turn timeout in seconds (default: 20)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    arguments = parser.parse_args(argv)
    try:
        spec = _chat_spec(arguments.backend)
        context = resolve_swarm_context(
            Path.cwd(),
            project_root=arguments.project_root,
        )
        if spec.backend == "lmstudio_api":
            runner = _runner(context.project_root, spec=spec)
            return LMStudioChatREPL(
                spec,
                runner,
                debug=arguments.debug,
                turn_timeout=(
                    arguments.request_timeout
                    if arguments.request_timeout is not None
                    else spec.timeout_seconds
                ),
            ).run()
        return _run_external_chat(
            spec,
            context.project_root,
            debug=arguments.debug,
        )
    except (BackendError, SwarmError, ValueError, OSError) as exc:
        if arguments.debug and hasattr(exc, "as_dict"):
            print(json.dumps(exc.as_dict(), ensure_ascii=False, sort_keys=True))
        else:
            hint = ""
            details = getattr(exc, "details", None)
            if isinstance(details, Mapping) and details.get("hint"):
                hint = f"\nHint: {details['hint']}"
            print(f"W.A.L.T.E.R. chat could not start: {exc}{hint}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
