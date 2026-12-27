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
    SwarmError,
    SwarmNotInitializedError,
)
from .lock import release_lease
from .roles import PROCESS_PROFILES, ROLE_REGISTRY, get_role
from .runner import SwarmRunner, doctor
from .state import SwarmContext, resolve_swarm_context


def _emit(value: dict[str, Any], *, ok: bool = True) -> None:
    print(json.dumps({"ok": ok, **value}, ensure_ascii=False, sort_keys=True))


def _build_route_from_task(
    *,
    goal: str | None,
    task: str,
    roles_raw: str | None,
    process_profile: str | None,
    constraints: Sequence[str] | None,
) -> list[TaskPacket]:
    clean_task = task.strip()
    if not clean_task:
        raise ValueError("--task must be a non-empty string")
    if roles_raw is not None:
        role_names = [item.strip() for item in roles_raw.split(",") if item.strip()]
        if not role_names:
            raise ValueError("--roles must specify at least one role")
    else:
        role_names = ["builder_solid", "qa"]
    if process_profile is not None and "technologist" not in role_names:
        role_names.append("technologist")
    ledger = [item.strip() for item in (constraints or ()) if item.strip()]
    label = (goal or clean_task).strip()
    packets: list[TaskPacket] = []
    for role_id in role_names:
        role = get_role(role_id)
        if role.role_id == "technologist":
            if process_profile is None:
                raise ValueError(
                    "technologist role requires --process "
                    f"({', '.join(PROCESS_PROFILES)})"
                )
            stage_profile: str | None = process_profile
            stage_task = f"Review {process_profile} manufacturability for: {clean_task}"
            expected_state = f"{process_profile}_review_complete:{label[:80]}"
        else:
            stage_profile = None
            stage_task = (
                clean_task
                if role.role_id.startswith("builder_")
                else f"Run {role.role_id} check for: {clean_task}"
            )
            expected_state = f"{role.role_id}_complete:{label[:80]}"
        packets.append(
            TaskPacket(
                role=role.role_id,
                process_profile=stage_profile,
                constraints_ledger=tuple(ledger),
                expected_state=expected_state,
                task=stage_task,
            )
        )
    return packets


def _packet_from_args(
    arguments: argparse.Namespace,
) -> TaskPacket | list[TaskPacket] | None:
    if getattr(arguments, "task", None) is not None:
        if arguments.packet is not None:
            raise ValueError("--task cannot be combined with --packet")
        return _build_route_from_task(
            goal=getattr(arguments, "goal", None),
            task=arguments.task,
            roles_raw=getattr(arguments, "roles", None),
            process_profile=getattr(arguments, "process_profile", None),
            constraints=getattr(arguments, "constraints", None),
        )
    if (
        getattr(arguments, "roles", None) is not None
        or getattr(arguments, "process_profile", None) is not None
        or getattr(arguments, "constraints", None)
    ):
        raise ValueError("--roles, --process, and --constraint require --task")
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
        description="Run structured W.A.L.T.E.R. swarm workflows in a multi-file CAD project.",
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
        "--project-root",
        required=False,
        metavar="PATH",
        help="W.A.L.T.E.R. project root (resolved upward from CWD if omitted)",
    )
    document_selection = common.add_mutually_exclusive_group()
    document_selection.add_argument(
        "--document-path",
        required=False,
        metavar="PATH",
        help="Legacy shorthand selecting one saved FreeCAD document",
    )
    document_selection.add_argument(
        "--documents",
        nargs="+",
        metavar="PATH",
        help="One or more project-relative or explicit .FCStd target paths",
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
    init.add_argument(
        "--goal",
        metavar="TEXT",
        help="Engineering goal to persist with project-local swarm state",
    )
    init.add_argument(
        "--task",
        metavar="TEXT",
        help="Plain-English engineering task (builds a multi-agent route automatically)",
    )
    init.add_argument(
        "--roles",
        metavar="LIST",
        help="Comma-separated roles for --task (default: builder_solid,qa)",
    )
    init.add_argument(
        "--process",
        dest="process_profile",
        choices=PROCESS_PROFILES,
        help="Manufacturing process profile (auto-adds technologist stage for --task)",
    )
    init.add_argument(
        "--constraint",
        dest="constraints",
        action="append",
        default=None,
        metavar="TEXT",
        help="Constraint to include on generated --task stages (repeatable)",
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
    steer = commands.add_parser(
        "steer",
        parents=[common],
        help="Add an engineer correction to the current swarm route",
        description="Atomically update the current constraints ledger.",
        epilog=(
            "Examples:\n"
            '  walter swarm steer --note "Keep the mounting face unchanged"\n'
            '  walter swarm steer --note "Preserve the approved clearance" '
            "--rewind-to designer"
        ),
        formatter_class=WalterHelpFormatter,
    )
    steer.add_argument(
        "--note",
        required=True,
        metavar="TEXT",
        help="Constraint or correction to append to pending stages",
    )
    steer.add_argument(
        "--rewind-to",
        choices=sorted(ROLE_REGISTRY),
        metavar="ROLE",
        help="Rewind the route to the latest completed stage for this role",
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


def _runner(context: SwarmContext) -> SwarmRunner:
    return SwarmRunner(
        context.document_path,
        project_root=context.project_root,
        target_documents=context.target_documents,
        project_documents=context.project_documents,
    )


def _require_initialized(context: SwarmContext) -> SwarmRunner:
    if not context.swarm_initialized:
        raise SwarmNotInitializedError(
            "Initialize swarm state in this project before running this command",
            details={
                "project_root": str(context.project_root),
                "hint": "Run `walter swarm init` from the project root or a nested folder.",
            },
        )
    return _runner(context)


def _uninitialized_status(context: SwarmContext, cwd: Path) -> dict[str, Any]:
    del cwd
    targets = list(context.target_documents)
    return {
        "project_detected": True,
        "project_root": str(context.project_root),
        "swarm_initialized": False,
        "walter_docs_present": context.walter_docs_present,
        "target_documents": targets,
        "project_documents": list(context.project_documents),
        "project_document_count": len(context.project_documents),
        "detected_fcstd_files": list(context.detected_fcstd_files),
        "hint": "Run `walter swarm init` to initialize swarm state.",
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
        context = resolve_swarm_context(
            cwd,
            arguments.document_path,
            project_root=arguments.project_root,
            documents=arguments.documents,
        )
        if arguments.command == "init":
            runner = _runner(context)
            _emit(
                {
                    "state": runner.init(
                        _packet_from_args(arguments),
                        goal=arguments.goal,
                    )
                }
            )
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
        elif arguments.command == "steer":
            runner = _require_initialized(context)
            _emit(
                {
                    "state": runner.steer(
                        arguments.note,
                        rewind_to=arguments.rewind_to,
                    )
                }
            )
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
