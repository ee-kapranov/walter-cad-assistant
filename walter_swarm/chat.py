"""Interactive W.A.L.T.E.R. engineering chat entrypoint."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, TextIO

from walter_bridge.runtime import sanitize_launch_environment
from walter_mcp.help import WalterHelpFormatter

from .config import BACKENDS, BackendSpec, SwarmConfig, trusted_config_path
from .contracts import TaskPacket
from .errors import BackendError, SwarmError
from .lock import release_lease
from .runner import SwarmRunner
from .state import resolve_swarm_context

WALTER_SYSTEM_PROMPT = """You are W.A.L.T.E.R., an engineering assistant.
Speak to the engineer only as W.A.L.T.E.R. and use natural engineering language.
Do not expose raw JSON, TaskPacket, WorkerVerdict, swarm.lock, role identifiers,
or internal swarm implementation terms unless debug mode is explicitly active.
Silently inspect the project, durable state, and available evidence first.
Propose a concise engineering plan with scope, checks, and invariants.
Stop and wait for the engineer to type exactly "Go" before any mutation or worker run.
After approval, initialize and drive the project through `walter swarm step` or
`walter swarm run`, and report checkpoints and blockers in plain language.
If the engineer changes a constraint mid-flight, apply it with `walter swarm steer`
and continue safely. Never mutate FreeCAD directly from this chat host.
Use only the local project and explicitly requested external resources.
"""

CHAT_BACKEND_ALIASES = {
    "copilot": "copilot_cli",
    "claude": "claude_cli",
    "gemini": "gemini_cli",
    "lmstudio": "lmstudio_api",
}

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
                    "route": {"type": "array", "items": {"type": "object"}},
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


def build_copilot_chat_command(
    spec: BackendSpec,
    project_root: Path,
    *,
    prompt: str = WALTER_SYSTEM_PROMPT,
) -> list[str]:
    command = _command(spec, "copilot")
    command += [
        "-C",
        str(project_root),
        "--disable-builtin-mcps",
        "--disable-client-telemetry",
        "--no-auto-update",
        "-i",
        prompt,
    ]
    if spec.model:
        command += ["--model", spec.model]
    command += list(spec.extra_args)
    return command


def build_claude_chat_command(
    spec: BackendSpec,
    project_root: Path,
    mcp_config: Path,
    *,
    prompt: str = WALTER_SYSTEM_PROMPT,
) -> list[str]:
    command = _command(spec, "claude")
    command += [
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


def _private_directory() -> Path:
    path = Path(tempfile.mkdtemp(prefix="walter-chat-"))
    if os.name != "nt":
        path.chmod(0o700)
    return path


def isolated_chat_environment(home: Path) -> dict[str, str]:
    environment = sanitize_launch_environment(os.environ)
    copilot_home = home / ".copilot"
    cache_home = home / ".cache"
    copilot_home.mkdir(mode=0o700)
    cache_home.mkdir(mode=0o700)
    (copilot_home / "mcp-config.json").write_text(
        '{"mcpServers":{}}\n',
        encoding="utf-8",
    )
    if os.name != "nt":
        for path in (copilot_home, cache_home, copilot_home / "mcp-config.json"):
            path.chmod(0o700 if path.is_dir() else 0o600)
    environment.update(
        {
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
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
            details={"hint": "Configure `--backend copilot_cli` or `claude_cli`."},
        )
    if spec.backend not in {"copilot_cli", "claude_cli"}:
        raise BackendError(f"{spec.backend} is not an interactive terminal backend")
    isolated_home = _private_directory()
    try:
        environment = isolated_chat_environment(isolated_home)
        empty_mcp = isolated_home / "empty-mcp.json"
        empty_mcp.write_text('{"mcpServers":{}}\n', encoding="utf-8")
        if os.name != "nt":
            empty_mcp.chmod(0o600)
        prompt = WALTER_SYSTEM_PROMPT + (
            "\nDebug mode is active; structured diagnostics may be shown to the engineer."
            if debug
            else ""
        )
        if spec.backend == "copilot_cli":
            command = build_copilot_chat_command(spec, project_root, prompt=prompt)
            environment["COPILOT_CUSTOM_INSTRUCTIONS_DIRS"] = str(isolated_home)
            command.extend(
                [
                    "--no-custom-instructions",
                    "--disable-mcp-server",
                    "walter",
                ]
            )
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


def _lmstudio_request(
    spec: BackendSpec,
    path: str,
    *,
    body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        f"{spec.endpoint.rstrip('/')}/{path.lstrip('/')}",
        data=data,
        headers={"Content-Type": "application/json"} if data else {},
        method="POST" if data else "GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=spec.timeout_seconds) as response:
            value = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise BackendError(
            "LM Studio returned an HTTP error",
            details={"status": exc.code, "response": exc.read().decode("utf-8", errors="replace")},
        ) from exc
    except (OSError, TimeoutError, urllib.error.URLError) as exc:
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
        return runner.step()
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
    ) -> None:
        self.spec = spec
        self.runner = runner
        self.debug = debug
        self.input_func = input_func
        self.output = output
        self.messages: list[dict[str, Any]] = [
            {"role": "system", "content": WALTER_SYSTEM_PROMPT},
        ]

    def _models(self) -> list[str]:
        data = _lmstudio_request(self.spec, "models").get("data")
        if not isinstance(data, list):
            raise BackendError("LM Studio models response is invalid")
        return [
            item["id"]
            for item in data
            if isinstance(item, Mapping) and isinstance(item.get("id"), str)
        ]

    def _completion(self, model: str) -> dict[str, Any]:
        response = _lmstudio_request(
            self.spec,
            "chat/completions",
            body={
                "model": model,
                "messages": self.messages,
                "tools": CHAT_TOOLS,
                "tool_choice": "auto",
                "temperature": 0,
            },
        )
        try:
            message = response["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise BackendError("LM Studio response has no assistant message") from exc
        if not isinstance(message, dict):
            raise BackendError("LM Studio assistant message is invalid")
        return message

    def _dispatch(self, calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        for call in calls:
            try:
                function = call["function"]
                name = function["name"]
                raw_arguments = function.get("arguments", "{}")
                arguments = json.loads(raw_arguments)
                if not isinstance(arguments, dict):
                    raise ValueError("tool arguments must be an object")
                result = dispatch_chat_tool(self.runner, name, arguments)
                rendered = json.dumps(result, ensure_ascii=False, sort_keys=True)
                if self.debug:
                    print(f"[debug] {name}: {rendered}", file=self.output)
            except (KeyError, TypeError, ValueError, json.JSONDecodeError, SwarmError) as exc:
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
        print("W.A.L.T.E.R. is ready. Type /exit to leave.", file=self.output)
        while True:
            try:
                line = self.input_func("You: ")
            except (EOFError, KeyboardInterrupt):
                print("\nConversation closed.", file=self.output)
                return 0
            if line.strip() in {"/exit", "/quit"}:
                return 0
            if not line.strip():
                continue
            self.messages.append({"role": "user", "content": line})
            while True:
                message = self._completion(model)
                self.messages.append(message)
                calls = message.get("tool_calls")
                if not isinstance(calls, list) or not calls:
                    content = message.get("content")
                    print(f"W.A.L.T.E.R.: {content or '(no response)'}", file=self.output)
                    break
                self.messages.extend(self._dispatch(calls))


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
