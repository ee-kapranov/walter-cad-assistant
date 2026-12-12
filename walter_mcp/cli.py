"""W.A.L.T.E.R. command-line entrypoints."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from walter_bridge.runtime import ensure_bridge_token
from walter_mcp.doctor import format_doctor, run_doctor
from walter_mcp.toolsets import parse_toolsets

SUPPORTED_CLIENTS = (
    "claude-code",
    "gemini-cli",
    "codex",
    "cursor",
    "windsurf",
    "cline",
    "roo-code",
    "opencode",
    "goose",
)


def _config_for_client(client: str, command: str, port: int) -> dict[str, object]:
    args = [command, "--stdio"]
    if client in {"claude-code", "codex"}:
        return {
            "command": command,
            "args": ["--stdio"],
            "env": {"WALTER_BRIDGE_PORT": str(port)},
        }
    if client == "gemini-cli":
        return {
            "mcpServers": {
                "walter": {
                    "command": command,
                    "args": ["--stdio"],
                    "env": {"WALTER_BRIDGE_PORT": str(port)},
                }
            }
        }
    return {
        "name": "walter",
        "command": command,
        "args": args,
        "env": {"WALTER_BRIDGE_PORT": str(port)},
    }


def configure_client(
    client: str,
    *,
    command: str | None = None,
    port: int = 43871,
) -> dict[str, object]:
    if client not in SUPPORTED_CLIENTS:
        raise ValueError(
            f"Unsupported MCP client {client!r}; choose from {', '.join(SUPPORTED_CLIENTS)}"
        )
    executable = command or str(Path(sys.executable).with_name("walter-mcp"))
    return _config_for_client(client, executable, port)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="walter-mcp", description="W.A.L.T.E.R. MCP CLI")
    parser.add_argument("--toolsets", help="Comma-separated MCP toolsets")
    parser.add_argument(
        "--pair-bridge",
        action="store_true",
        help="Generate or validate bridge pairing",
    )
    subparsers = parser.add_subparsers(dest="action")

    subparsers.add_parser("doctor", help="Run local diagnostics")

    install = subparsers.add_parser("install-addon", help="Install WalterBridge into FreeCAD")
    install.add_argument("--target", default="auto")
    install.add_argument("--force", action="store_true")

    configure = subparsers.add_parser("configure", help="Print MCP client configuration")
    configure.add_argument("client", choices=SUPPORTED_CLIENTS)
    configure.add_argument("--command")
    configure.add_argument("--port", type=int, default=43871)

    parser.add_argument("--stdio", action="store_true", help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.action == "doctor":
        print(format_doctor(run_doctor(port=43871)))
        return 0
    if args.action == "install-addon":
        from scripts.install_addon import main as install_main

        old_argv = sys.argv
        sys.argv = [
            "install-addon",
            "--target",
            args.target,
            *(["--force"] if args.force else []),
        ]
        try:
            return install_main()
        finally:
            sys.argv = old_argv
    if args.action == "configure":
        print(
            json.dumps(
                configure_client(args.client, command=args.command, port=args.port),
                indent=2,
            )
        )
        return 0
    if args.pair_bridge:
        token = ensure_bridge_token()
        print(f"Bridge pairing token ready ({len(token)} characters)")
    if args.toolsets:
        parse_toolsets(args.toolsets)
        import os

        os.environ["WALTER_TOOLSETS"] = args.toolsets
    from walter_mcp.server import main as run_stdio

    run_stdio()
    return 0
