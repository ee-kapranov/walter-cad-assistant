"""Structured JSON command-line interface for the swarm core."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from typing import Any

from .config import trusted_config_path, write_trusted_default
from .contracts import TaskPacket, decode_json_object
from .errors import SwarmError
from .lock import release_lease
from .runner import SwarmRunner, doctor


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="walter-swarm")
    commands = parser.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--document-path", required=True, help="Saved active FreeCAD document path"
    )

    init = commands.add_parser("init", parents=[common])
    init.add_argument("--packet", help="Strict TaskPacket JSON or ordered array")

    step = commands.add_parser("step", parents=[common])
    step.add_argument("--packet", help="Strict TaskPacket JSON; defaults to pending state")
    step.add_argument("--stage", default="default")

    run = commands.add_parser("run", parents=[common])
    run.add_argument("--packet", help="Initial TaskPacket JSON")
    run.add_argument("--max-steps", type=int, default=100)

    commands.add_parser("status", parents=[common])
    release = commands.add_parser("release-lease", parents=[common])
    release.add_argument("--force", action="store_true")

    doctor_parser = commands.add_parser("doctor")
    doctor_parser.add_argument("--init-config", action="store_true")
    return parser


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
        runner = SwarmRunner(arguments.document_path)
        if arguments.command == "init":
            _emit({"state": runner.init(_packet_from_args(arguments))})
        elif arguments.command == "step":
            packet = _packet_from_args(arguments)
            if isinstance(packet, list):
                raise ValueError("step requires one TaskPacket, not a route array")
            _emit(runner.step(packet, stage=arguments.stage))
        elif arguments.command == "run":
            _emit(
                runner.run(
                    _packet_from_args(arguments), stages=arguments.max_steps
                )
            )
        elif arguments.command == "status":
            _emit({"state": runner.status()})
        elif arguments.command == "release-lease":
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
