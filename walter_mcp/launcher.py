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
            "  walter\n"
            "  walter chat --backend copilot\n"
            "  walter setup --ai agy\n"
            "  walter swarm status\n"
            "  walter mcp doctor\n"
            "  walter update --check"
        ),
        formatter_class=WalterHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command")

    chat = commands.add_parser(
        "chat",
        add_help=False,
        help="Start an isolated interactive engineering chat",
    )
    chat.add_argument("arguments", nargs=argparse.REMAINDER)

    setup = commands.add_parser(
        "setup",
        add_help=False,
        help="Configure the AI backend used by W.A.L.T.E.R. swarm workers",
    )
    setup.add_argument("arguments", nargs=argparse.REMAINDER)

    swarm = commands.add_parser(
        "swarm",
        add_help=False,
        help="Run structured W.A.L.T.E.R. swarm workflows",
    )
    swarm.add_argument("arguments", nargs=argparse.REMAINDER)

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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    raw_arguments = list(sys.argv[1:] if argv is None else argv)
    if not raw_arguments:
        from walter_swarm.chat import main as chat_main

        return chat_main([])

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
    if first not in {"chat", "setup", "swarm", "mcp", "msp", "update"}:
        build_parser().parse_args(raw_arguments)
        return 2

    forwarded = raw_arguments[1:]
    if first == "chat":
        from walter_swarm.chat import main as chat_main

        return chat_main(forwarded)
    if first == "setup":
        from walter_swarm.cli import main as swarm_main

        return swarm_main(["setup", *forwarded])
    if first == "swarm":
        from walter_swarm.cli import main as swarm_main

        return swarm_main(forwarded)
    if first in {"mcp", "msp"}:
        from walter_mcp.cli import main as mcp_main

        return mcp_main(forwarded)

    from walter_mcp.update import main as update_main

    return update_main(forwarded)


if __name__ == "__main__":
    raise SystemExit(main())
