"""W.A.L.T.E.R. command-line entrypoints."""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

from walter_bridge.runtime import ensure_bridge_token
from walter_mcp.doctor import format_doctor, lmstudio_config_path, run_doctor
from walter_mcp.toolsets import parse_toolsets
from walter_swarm.roles import get_role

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
    "lmstudio",
)
DEFAULT_LMSTUDIO_TOOLSETS = "local"
DEFAULT_BRIDGE_PORT = 43871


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
    if client == "lmstudio":
        return lmstudio_server_config(command=command, port=port)
    executable = command or str(Path(sys.executable).with_name("walter-mcp"))
    return _config_for_client(client, executable, port)


def resolve_walter_mcp_command(command: str | None = None) -> str:
    if command:
        resolved = shutil.which(command)
        return (
            str(Path(resolved).resolve())
            if resolved
            else str(Path(command).expanduser().resolve())
        )
    resolved = shutil.which("walter-mcp")
    if resolved:
        return str(Path(resolved).resolve())
    executable = "walter-mcp.exe" if sys.platform == "win32" else "walter-mcp"
    return str(Path(sys.executable).resolve().with_name(executable))


def build_lmstudio_deeplink(
    command: str,
    args: list[str],
    env: dict[str, str],
) -> str:
    config = json.dumps(
        {"command": command, "args": args, "env": env},
        separators=(",", ":"),
    ).encode("utf-8")
    encoded = base64.b64encode(config).decode("ascii")
    return f"lmstudio://add_mcp?name=walter&config={quote(encoded, safe='')}"


def lmstudio_server_config(
    *,
    command: str | None = None,
    use_uvx: bool = False,
    toolsets: str = DEFAULT_LMSTUDIO_TOOLSETS,
    port: int = DEFAULT_BRIDGE_PORT,
) -> dict[str, object]:
    parse_toolsets(toolsets)
    if command and use_uvx:
        raise ValueError("--command and --use-uvx cannot be used together")
    executable = "uvx" if use_uvx else resolve_walter_mcp_command(command)
    args = ["--toolsets", toolsets]
    if use_uvx:
        args.insert(0, "walter-mcp")
    return {
        "command": executable,
        "args": args,
        "env": {"WALTER_BRIDGE_PORT": str(port)},
    }


def configure_lmstudio(
    *,
    config_path: Path | None = None,
    home: Path | None = None,
    command: str | None = None,
    use_uvx: bool = False,
    toolsets: str = DEFAULT_LMSTUDIO_TOOLSETS,
    port: int = DEFAULT_BRIDGE_PORT,
) -> tuple[Path, str]:
    path = config_path or lmstudio_config_path(home)
    document: dict[str, object] = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Cannot read existing LM Studio config {path}: {exc}") from exc
        if not isinstance(loaded, dict):
            raise ValueError(f"LM Studio config {path} must contain a JSON object")
        document = loaded

    servers = document.get("mcpServers")
    if servers is None:
        servers = {}
        document["mcpServers"] = servers
    if not isinstance(servers, dict):
        raise ValueError('LM Studio config field "mcpServers" must be a JSON object')

    server_config = lmstudio_server_config(
        command=command,
        use_uvx=use_uvx,
        toolsets=toolsets,
        port=port,
    )
    servers["walter"] = server_config
    serialized = json.dumps(document, indent=2, ensure_ascii=False) + "\n"

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(serialized)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_path, path)
    except OSError:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise

    deeplink = build_lmstudio_deeplink(
        str(server_config["command"]),
        list(server_config["args"]),
        dict(server_config["env"]),
    )
    return path, deeplink


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="walter-mcp", description="W.A.L.T.E.R. MCP CLI")
    parser.add_argument("--toolsets", help="Comma-separated MCP toolsets")
    parser.add_argument("--role", help="W.A.L.T.E.R. swarm role identifier")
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

    configure = subparsers.add_parser("configure", help="Configure an MCP client")
    configure.add_argument("client", choices=SUPPORTED_CLIENTS)
    command_group = configure.add_mutually_exclusive_group()
    command_group.add_argument("--command")
    command_group.add_argument(
        "--use-uvx",
        action="store_true",
        help="Configure uvx walter-mcp instead of a resolved local executable",
    )
    configure.add_argument("--port", type=int, default=43871)
    configure.add_argument(
        "--toolsets",
        dest="configure_toolsets",
        default=DEFAULT_LMSTUDIO_TOOLSETS,
        help="Comma-separated MCP toolsets for LM Studio",
    )

    parser.add_argument("--stdio", action="store_true", help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    role_id = args.role or os.environ.get("WALTER_SWARM_ROLE")
    if role_id:
        try:
            role = get_role(role_id)
        except ValueError as exc:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error_code": "INVALID_SWARM_ROLE",
                        "message": str(exc),
                    },
                    separators=(",", ":"),
                ),
                file=sys.stderr,
            )
            return 1
        if role.access_mode == "none":
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error_code": "SWARM_ROLE_MCP_DISABLED",
                        "role": role.role_id,
                        "message": (
                            f"{role.role_id} has access_mode='none' and cannot "
                            "start walter-mcp"
                        ),
                    },
                    separators=(",", ":"),
                ),
                file=sys.stderr,
            )
            return 1
        os.environ["WALTER_SWARM_ROLE"] = role.role_id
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
        if args.client == "lmstudio":
            try:
                path, deeplink = configure_lmstudio(
                    command=args.command,
                    use_uvx=args.use_uvx,
                    toolsets=args.configure_toolsets,
                    port=args.port,
                )
            except (OSError, ValueError) as exc:
                print(f"LM Studio configuration failed: {exc}", file=sys.stderr)
                return 1
            print(f"Configured LM Studio W.A.L.T.E.R. server in {path}")
            print(deeplink)
            return 0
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
        return 0
    if args.toolsets:
        parse_toolsets(args.toolsets)
        os.environ["WALTER_TOOLSETS"] = args.toolsets
    from walter_mcp.server import main as run_stdio

    run_stdio()
    return 0
