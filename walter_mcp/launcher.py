"""Unified W.A.L.T.E.R. command-line entrypoint."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from importlib.metadata import PackageNotFoundError, version

from walter_mcp.help import WalterHelpFormatter


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="walter",
        description="W.A.L.T.E.R. command-line tools.",
        epilog=(
            "Examples:\n"
            "  walter doctor\n"
            "  walter mcp doctor\n"
            "  walter mcp configure antigravity\n"
            "  walter update --check"
        ),
        formatter_class=WalterHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command")

    mcp = commands.add_parser(
        "mcp",
        aliases=["msp"],
        add_help=False,
        help="Run or configure the W.A.L.T.E.R. MCP server",
    )
    mcp.add_argument("arguments", nargs=argparse.REMAINDER)

    update = commands.add_parser(
        "update",
        add_help=False,
        help="Refresh the local W.A.L.T.E.R. installation",
    )
    update.add_argument("arguments", nargs=argparse.REMAINDER)

    doctor = commands.add_parser(
        "doctor",
        add_help=False,
        help="Run deterministic local diagnostics for W.A.L.T.E.R.",
    )
    doctor.add_argument("arguments", nargs=argparse.REMAINDER)

    trajectory = commands.add_parser(
        "trajectory",
        add_help=False,
        help="Export opt-in verified MCP trajectories",
    )
    trajectory.add_argument("arguments", nargs=argparse.REMAINDER)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    raw_arguments = list(sys.argv[1:] if argv is None else argv)
    if not raw_arguments:
        build_parser().print_help()
        return 0

    first = raw_arguments[0]
    if first in {"-h", "--help"}:
        build_parser().parse_args(raw_arguments)
        return 0
    if first in {"-V", "--version"}:
        try:
            print(version("walter-cad-assistant"))
        except PackageNotFoundError:
            print("unknown")
        return 0
    if first not in {"mcp", "msp", "update", "doctor", "trajectory"}:
        build_parser().parse_args(raw_arguments)
        return 2

    forwarded = raw_arguments[1:]
    if first in {"mcp", "msp"}:
        from walter_mcp.cli import main as mcp_main

        return mcp_main(forwarded)
    if first == "doctor":
        from walter_mcp.cli import main as mcp_main

        return mcp_main(["doctor", *forwarded])
    if first == "trajectory":
        from walter_mcp.trajectory import main as trajectory_main

        return trajectory_main(forwarded)

    from walter_mcp.update import main as update_main

    return update_main(forwarded)


if __name__ == "__main__":
    raise SystemExit(main())
