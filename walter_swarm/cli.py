"""Structured JSON command-line interface for the swarm core."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from walter_mcp.help import WalterHelpFormatter

from .config import (
    BACKENDS,
    SwarmConfig,
    trusted_config_path,
    write_trusted_config,
    write_trusted_default,
)
from .contracts import TaskPacket, decode_json_object
from .errors import (
    SwarmAmbiguousDocumentError,
    SwarmDocumentRequiredError,
    SwarmError,
    SwarmNotInitializedError,
)
from .lock import release_lease
from .roles import ROLE_REGISTRY
from .runner import SwarmRunner, doctor
from .state import SwarmContext, resolve_swarm_context


def _emit(value: dict[str, Any], *, ok: bool = True) -> None:
    print(json.dumps({"ok": ok, **value}, ensure_ascii=False, sort_keys=True))


def _packet_from_args(
    arguments: argparse.Namespace,
) -> TaskPacket | list[TaskPacket] | None:
    if arguments.packet is None:
        return None
    raw = json.loads(arguments.packet)
    if isinstance(raw, list):
        return [TaskPacket.from_dict(item) for item in raw]
    return TaskPacket.from_dict(decode_json_object(arguments.packet, "TaskPacket"))


BACKEND_ALIASES = {
    "agy": "agy_cli",
    "claude": "claude_cli",
    "codex": "codex_cli",
    "copilot": "copilot_cli",
    "gemini": "gemini_cli",
    "lmstudio": "lmstudio_api",
    "mock": "mock",
}

BACKEND_CLI_DEFAULTS = {
    "agy_cli": "agy",
    "claude_cli": "claude",
    "codex_cli": "codex",
    "copilot_cli": "copilot",
    "gemini_cli": "gemini",
}


def _normalize_backend(value: str | None) -> str | None:
    if value is None:
        return None
    return BACKEND_ALIASES.get(value, value)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="walter swarm",
        description="Run structured W.A.L.T.E.R. swarm workflows against a saved FreeCAD document.",
        epilog=(
            "Examples:\n"
            "  walter swarm status\n"
            "  walter swarm init\n"
            "  walter swarm run --max-steps 20\n"
            "  walter swarm setup --backend claude_cli --model sonnet\n"
            "  walter swarm doctor --init-config"
        ),
        formatter_class=WalterHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--document-path",
        required=False,
        metavar="PATH",
        help="Saved FreeCAD document (auto-detected from the current project if omitted)",
    )

    init = commands.add_parser(
        "init",
        parents=[common],
        help="Initialize swarm state, optionally with an initial task packet",
        description="Initialize swarm state, optionally with an initial task packet.",
        epilog=(
            "Examples:\n"
            "  walter swarm init\n"
            "  walter swarm init --document-path /models/part.FCStd"
        ),
        formatter_class=WalterHelpFormatter,
    )
    init.add_argument(
        "--packet",
        metavar="JSON",
        help="Strict TaskPacket JSON or an ordered JSON array of packets",
    )

    step = commands.add_parser(
        "step",
        parents=[common],
        help="Advance one checkpoint in the swarm workflow",
        description="Advance one checkpoint in the swarm workflow.",
        epilog=(
            "Examples:\n"
            "  walter swarm step --stage qa\n"
            "  walter swarm step --document-path /models/part.FCStd"
        ),
        formatter_class=WalterHelpFormatter,
    )
    step.add_argument(
        "--packet",
        metavar="JSON",
        help="Strict TaskPacket JSON; omit it to continue the pending state",
    )
    step.add_argument(
        "--stage",
        default="default",
        metavar="NAME",
        help="Checkpoint stage name (default: default)",
    )

    run = commands.add_parser(
        "run",
        parents=[common],
        help="Run a swarm workflow until completion or its step limit",
        description="Run a swarm workflow until completion or its step limit.",
        epilog=(
            "Examples:\n"
            "  walter swarm run --max-steps 20\n"
            "  walter swarm run --document-path /models/part.FCStd --max-steps 20"
        ),
        formatter_class=WalterHelpFormatter,
    )
    run.add_argument(
        "--packet",
        metavar="JSON",
        help="Optional initial TaskPacket JSON",
    )
    run.add_argument(
        "--max-steps",
        type=int,
        default=100,
        metavar="COUNT",
        help="Maximum workflow checkpoints to execute (default: 100)",
    )

    commands.add_parser(
        "status",
        parents=[common],
        help="Print the current swarm state as JSON",
        description="Print the current swarm state as JSON.",
        epilog=(
            "Examples:\n"
            "  walter swarm status\n"
            "  walter swarm status --document-path /models/part.FCStd"
        ),
        formatter_class=WalterHelpFormatter,
    )
    release = commands.add_parser(
        "release-lease",
        parents=[common],
        help="Release this document's worker lease",
        description="Release this document's worker lease.",
        epilog=(
            "Examples:\n"
            "  walter swarm release-lease\n"
            "  walter swarm release-lease --document-path /models/part.FCStd"
        ),
        formatter_class=WalterHelpFormatter,
    )
    release.add_argument(
        "--force",
        action="store_true",
        help="Release the lease even when it belongs to another active worker",
    )

    doctor_parser = commands.add_parser(
        "doctor",
        help="Inspect trusted swarm configuration and runtime prerequisites",
        description="Inspect the trusted swarm configuration and runtime prerequisites.",
        epilog=(
            "Examples:\n"
            "  walter swarm doctor\n"
            "  walter swarm doctor --init-config\n"
            "  lms chat [model_key]                  # interactive terminal chat\n"
            "  lms server start --bind 127.0.0.1 --port 1234\n"
            "                                        # local HTTP API server"
        ),
        formatter_class=WalterHelpFormatter,
    )
    doctor_parser.add_argument(
        "--init-config",
        action="store_true",
        help="Create the trusted default configuration before running diagnostics",
    )

    setup_parser = commands.add_parser(
        "setup",
        help="Configure the AI backend used by swarm workers",
        description=(
            "Write AI worker settings to the trusted user-profile swarm configuration."
        ),
        epilog=(
            "Examples:\n"
            "  walter swarm setup --backend claude_cli --model sonnet\n"
            "  walter swarm setup --backend gemini_cli --model gemini-2.5-pro\n"
            "  walter swarm setup --ai agy\n"
            "  walter swarm setup --ai copilot\n"
            "  walter swarm setup --backend lmstudio_api "
            "--endpoint http://127.0.0.1:1234/v1 --model local-model  "
            "# local stdio MCP tool loop\n"
            "  walter swarm setup --role qa --backend claude_cli --model sonnet"
        ),
        formatter_class=WalterHelpFormatter,
    )
    setup_parser.add_argument(
        "--backend",
        choices=sorted(set(BACKENDS) | set(BACKEND_ALIASES)),
        help="Worker AI backend to use",
    )
    setup_parser.add_argument(
        "--ai",
        choices=sorted(BACKEND_ALIASES),
        help="Friendly AI CLI or API name (shortcut for --backend)",
    )
    setup_parser.add_argument(
        "--model",
        metavar="NAME",
        help="Model name passed to the selected backend",
    )
    setup_parser.add_argument(
        "--command",
        dest="worker_command",
        nargs="+",
        metavar="ARG",
        help="Executable and arguments for CLI backends",
    )
    setup_parser.add_argument(
        "--extra-arg",
        action="append",
        default=None,
        metavar="ARG",
        help="Additional CLI argument; repeat for multiple arguments",
    )
    setup_parser.add_argument(
        "--timeout",
        type=float,
        metavar="SECONDS",
        help="Positive backend timeout in seconds",
    )
    setup_parser.add_argument(
        "--max-tool-turns",
        type=int,
        metavar="COUNT",
        help="Positive LM Studio tool-loop turn limit (default: 16)",
    )
    setup_parser.add_argument(
        "--endpoint",
        metavar="URL",
        help="Local loopback API endpoint for LM Studio",
    )
    setup_parser.add_argument(
        "--role",
        choices=sorted(ROLE_REGISTRY),
        metavar="ROLE",
        help="Apply settings only to this swarm role instead of the default",
    )
    return parser


def _fcstd_files(cwd: Path) -> tuple[Path, ...]:
    return tuple(
        sorted(
            (path.resolve() for path in cwd.glob("*.FCStd") if path.is_file()),
            key=lambda path: path.name,
        )
    )


def _runner(context: SwarmContext) -> SwarmRunner:
    if context.project_root is None:
        raise SwarmNotInitializedError(
            "No W.A.L.T.E.R. project with initialized swarm state was found",
        )
    return SwarmRunner(
        context.document_path,
        project_root=context.project_root,
    )


def _require_initialized(context: SwarmContext) -> SwarmRunner:
    if not context.swarm_initialized:
        raise SwarmNotInitializedError(
            "Initialize swarm state in this project before running this command",
            details={
                "project_root": str(context.project_root)
                if context.project_root is not None
                else None,
                "hint": "Run `walter swarm init` from the folder containing one .FCStd file.",
            },
        )
    return _runner(context)


def _resolve_init_context(
    cwd: Path,
    context: SwarmContext,
) -> SwarmContext:
    if context.document_path is not None:
        return context
    candidates = _fcstd_files(cwd)
    if len(candidates) > 1:
        raise SwarmAmbiguousDocumentError(
            "Multiple FreeCAD documents were found; select one explicitly",
            details={"candidates": [str(path) for path in candidates]},
        )
    if not candidates:
        raise SwarmDocumentRequiredError(
            "No FreeCAD document was found in the current directory",
            details={
                "cwd": str(cwd),
                "hint": "Pass `--document-path PATH` or run init beside a single .FCStd file.",
            },
        )
    return resolve_swarm_context(cwd, str(candidates[0]))


def _uninitialized_status(context: SwarmContext, cwd: Path) -> dict[str, Any]:
    detected = context.detected_fcstd_files or _fcstd_files(cwd)
    project_detected = (
        context.project_root is not None
        or context.walter_docs_present
        or bool(detected)
    )
    return {
        "project_detected": project_detected,
        "project_root": str(context.project_root)
        if context.project_root is not None
        else None,
        "swarm_initialized": False,
        "walter_docs_present": context.walter_docs_present,
        "detected_fcstd_files": [str(path) for path in detected],
        "hint": (
            "Run `walter swarm init` to initialize swarm state."
            if project_detected
            else "Open a W.A.L.T.E.R. project directory or pass --document-path."
        ),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    arguments = parser.parse_args(argv)
    try:
        if arguments.command == "doctor":
            if arguments.init_config:
                path = write_trusted_default()
                _emit({"config_path": str(path), "doctor": doctor()})
            else:
                _emit({"config_path": str(trusted_config_path()), "doctor": doctor()})
            return 0
        if arguments.command == "setup":
            config = SwarmConfig.load()
            base = (
                config.roles.get(arguments.role, config.default)
                if arguments.role
                else config.default
            )
            if arguments.backend and arguments.ai:
                raise ValueError("--backend and --ai cannot be used together")
            backend_name = _normalize_backend(arguments.ai or arguments.backend)
            if backend_name is not None and backend_name not in BACKENDS:
                raise ValueError(f"Unsupported swarm backend: {backend_name}")
            default = config.default
            roles = dict(config.roles)
            spec = base
            worker_command = (
                tuple(arguments.worker_command)
                if arguments.worker_command is not None
                else None
            )
            if (
                worker_command is None
                and backend_name in BACKEND_CLI_DEFAULTS
                and backend_name != spec.backend
            ):
                worker_command = (BACKEND_CLI_DEFAULTS[backend_name],)
            if (
                worker_command is None
                and not spec.command
                and spec.backend in BACKEND_CLI_DEFAULTS
            ):
                worker_command = (BACKEND_CLI_DEFAULTS[spec.backend],)
            updates = {
                "backend": backend_name,
                "model": arguments.model,
                "timeout_seconds": arguments.timeout,
                "max_tool_turns": arguments.max_tool_turns,
                "endpoint": arguments.endpoint,
                "command": worker_command,
                "extra_args": (
                    tuple(arguments.extra_arg) if arguments.extra_arg is not None else None
                ),
            }
            spec = type(spec)(
                backend=updates["backend"] or spec.backend,
                model=updates["model"] if updates["model"] is not None else spec.model,
                timeout_seconds=(
                    updates["timeout_seconds"]
                    if updates["timeout_seconds"] is not None
                    else spec.timeout_seconds
                ),
                max_tool_turns=(
                    updates["max_tool_turns"]
                    if updates["max_tool_turns"] is not None
                    else spec.max_tool_turns
                ),
                command=updates["command"] if updates["command"] is not None else spec.command,
                endpoint=updates["endpoint"] if updates["endpoint"] is not None else spec.endpoint,
                extra_args=(
                    updates["extra_args"]
                    if updates["extra_args"] is not None
                    else spec.extra_args
                ),
            )
            if arguments.role:
                roles[arguments.role] = spec
            else:
                default = spec
            path = write_trusted_config(default, roles)
            selected = spec
            _emit(
                {
                    "config_path": str(path),
                    "scope": arguments.role or "default",
                    "backend": selected.backend,
                    "model": selected.model,
                    "timeout_seconds": selected.timeout_seconds,
                    "max_tool_turns": selected.max_tool_turns,
                    "command": list(selected.command),
                    "endpoint": selected.endpoint,
                    "extra_args": list(selected.extra_args),
                }
            )
            return 0
        cwd = Path.cwd().resolve()
        context = resolve_swarm_context(cwd, arguments.document_path)
        if arguments.command == "init":
            context = _resolve_init_context(cwd, context)
            runner = _runner(context)
            _emit({"state": runner.init(_packet_from_args(arguments))})
        elif arguments.command == "step":
            runner = _require_initialized(context)
            packet = _packet_from_args(arguments)
            if isinstance(packet, list):
                raise ValueError("step requires one TaskPacket, not a route array")
            _emit(runner.step(packet, stage=arguments.stage))
        elif arguments.command == "run":
            runner = _require_initialized(context)
            _emit(
                runner.run(
                    _packet_from_args(arguments), stages=arguments.max_steps
                )
            )
        elif arguments.command == "status":
            if not context.swarm_initialized:
                _emit(_uninitialized_status(context, cwd))
            else:
                _emit({"state": _runner(context).status()})
        elif arguments.command == "release-lease":
            runner = _require_initialized(context)
            _emit({"released": release_lease(runner.lease_path, force=arguments.force)})
        return 0
    except SwarmError as exc:
        _emit({"error": exc.as_dict()}, ok=False)
        return 1
    except (ValueError, TypeError, OSError) as exc:
        _emit(
            {"error": {"code": "SWARM_INVALID_REQUEST", "message": str(exc)}},
            ok=False,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
