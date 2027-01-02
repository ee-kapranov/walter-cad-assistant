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

from walter_bridge.banner import write_banner
from walter_bridge.runtime import ensure_bridge_token
from walter_mcp.doctor import format_doctor, lmstudio_config_path, run_doctor
from walter_mcp.help import WalterHelpFormatter
from walter_mcp.toolsets import (
    get_role_profile,
    normalize_agent_identifier,
    parse_toolsets,
)

SUPPORTED_CLIENTS = (
    "antigravity",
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
    args = ["mcp", "--stdio"]
    if client in {"claude-code", "codex"}:
        return {
            "command": command,
            "args": ["mcp", "--stdio"],
            "env": {"WALTER_BRIDGE_PORT": str(port)},
        }
    if client == "gemini-cli":
        return {
            "mcpServers": {
                "walter": {
                    "command": command,
                    "args": ["mcp", "--stdio"],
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


def antigravity_agents_dir(home: Path | None = None) -> Path:
    """Return the global Antigravity custom agents directory."""
    return (home or Path.home()) / ".gemini" / "config" / "agents"


def packaged_agent_files() -> list[Path]:
    """Discover trusted W.A.L.T.E.R. Antigravity custom agent manifests."""
    candidates = (
        Path(__file__).resolve().parents[1] / "skills" / "agents",
        Path(sys.prefix) / "share" / "walter-cad" / "skills" / "agents",
    )
    for directory in candidates:
        files = sorted(directory.glob("walter*.md"))
        if files:
            return files
    raise FileNotFoundError(
        "No W.A.L.T.E.R. Antigravity agent manifests found in skills/agents/"
    )


def _atomic_write_text(path: Path, content: str) -> None:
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
            temporary.write(content)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_path, path)
    except OSError:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise


def configure_antigravity(
    *,
    agents_dir: Path | None = None,
    home: Path | None = None,
    command: str | None = None,
    port: int = DEFAULT_BRIDGE_PORT,
) -> dict[str, object]:
    """Atomically install W.A.L.T.E.R. Antigravity custom agents."""
    if not 1 <= port <= 65535:
        raise ValueError(f"port must be from 1 to 65535, got {port}")
    executable = resolve_walter_mcp_command(command)
    target_dir = agents_dir or antigravity_agents_dir(home)
    target_dir.mkdir(parents=True, exist_ok=True)
    installed_agents: list[str] = []
    agent_names: list[str] = []
    for source in packaged_agent_files():
        rendered = (
            source.read_text(encoding="utf-8")
            .replace("__WALTER_COMMAND__", executable)
            .replace("__WALTER_BRIDGE_PORT__", str(port))
        )
        destination = target_dir / source.name
        _atomic_write_text(destination, rendered)
        installed_agents.append(str(destination))
        agent_names.append(source.stem)
    return {
        "client": "antigravity",
        "agents_dir": str(target_dir),
        "command": executable,
        "port": port,
        "installed_agents": installed_agents,
        "agent_names": agent_names,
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
    if client == "antigravity":
        executable = resolve_walter_mcp_command(command)
        return {
            "client": "antigravity",
            "agents_dir": str(antigravity_agents_dir()),
            "command": executable,
            "port": port,
        }
    if client == "lmstudio":
        return lmstudio_server_config(command=command, port=port)
    executable = command or str(Path(sys.executable).with_name("walter"))
    return _config_for_client(client, executable, port)


def resolve_walter_mcp_command(command: str | None = None) -> str:
    if command:
        resolved = shutil.which(command)
        return (
            str(Path(resolved).resolve())
            if resolved
            else str(Path(command).expanduser().resolve())
        )
    resolved = shutil.which("walter")
    if resolved:
        return str(Path(resolved).resolve())
    executable = "walter.exe" if sys.platform == "win32" else "walter"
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
    args = ["mcp", "--toolsets", toolsets]
    if use_uvx:
        args = ["--from", "walter-cad-assistant", "walter", "mcp", "--toolsets", toolsets]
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
    parser = argparse.ArgumentParser(
        prog="walter mcp",
        description=(
            "Start the W.A.L.T.E.R. MCP server or run a local setup and diagnostic command."
        ),
        epilog=(
            "Examples:\n"
            "  walter mcp --stdio --toolsets local\n"
            "  walter mcp doctor\n"
            "  walter mcp configure claude-code\n"
            "  walter mcp configure lmstudio --use-uvx --toolsets local\n"
            "  walter mcp install-addon --target auto --force"
        ),
        formatter_class=WalterHelpFormatter,
    )
    parser.add_argument(
        "--toolsets",
        metavar="PROFILES",
        help="Comma-separated MCP toolsets to expose (for example: core,modeling,dfm)",
    )
    parser.add_argument(
        "--role",
        metavar="ROLE",
        help="Role profile identifier that restricts MCP access",
    )
    parser.add_argument(
        "--agent-name",
        metavar="NAME",
        help="Display identifier of the calling agent or subagent (for example: walter-builder)",
    )
    parser.add_argument(
        "--pair-bridge",
        action="store_true",
        help="Generate the local bridge pairing token and exit",
    )
    subparsers = parser.add_subparsers(dest="action")

    doctor = subparsers.add_parser(
        "doctor",
        help="Run local diagnostics",
        description="Check the FreeCAD bridge, MCP executable, and local configuration.",
        epilog="Example:\n  walter mcp doctor",
        formatter_class=WalterHelpFormatter,
    )
    doctor.add_argument(
        "--no-banner",
        action="store_true",
        help="Suppress the interactive terminal greeting",
    )
    doctor.set_defaults(action="doctor")

    install = subparsers.add_parser(
        "install-addon",
        help="Install WalterBridge into FreeCAD",
        description="Install or update the WalterBridge FreeCAD addon.",
        epilog=(
            "Examples:\n"
            "  walter mcp install-addon --target auto\n"
            "  walter mcp install-addon --target all --force"
        ),
        formatter_class=WalterHelpFormatter,
    )
    install.add_argument(
        "--target",
        choices=(
            "auto",
            "all",
            "appimage",
            "freecad-26-3",
            "appimage-legacy",
            "flatpak",
            "flatpak-26-3",
            "flatpak-legacy",
            "system",
            "windows",
        ),
        default="auto",
        help="FreeCAD addon location to inspect or install (default: auto)",
    )
    install.add_argument(
        "--force",
        action="store_true",
        help="Replace an existing unrelated file or symlink",
    )
    install.set_defaults(action="install-addon")

    configure = subparsers.add_parser(
        "configure",
        help="Configure an MCP client",
        description="Print or write MCP server configuration for a supported AI client.",
        epilog=(
            "Examples:\n"
            "  walter mcp configure claude-code\n"
            "  walter mcp configure lmstudio --use-uvx --toolsets local\n"
            "  walter mcp configure codex --port 43871"
        ),
        formatter_class=WalterHelpFormatter,
    )
    configure.add_argument(
        "client",
        choices=SUPPORTED_CLIENTS,
        help="AI client whose MCP configuration should be generated",
    )
    command_group = configure.add_mutually_exclusive_group()
    command_group.add_argument(
        "--command",
        metavar="PATH",
        help="Explicit walter executable path to configure",
    )
    command_group.add_argument(
        "--use-uvx",
        action="store_true",
        help="Configure uvx to launch walter mcp instead of a local executable",
    )
    configure.add_argument(
        "--port",
        type=int,
        default=43871,
        metavar="PORT",
        help="TCP port used by the W.A.L.T.E.R. FreeCAD bridge (default: 43871)",
    )
    configure.add_argument(
        "--toolsets",
        dest="configure_toolsets",
        default=DEFAULT_LMSTUDIO_TOOLSETS,
        metavar="PROFILES",
        help="Comma-separated MCP toolsets for LM Studio (default: local)",
    )
    configure.set_defaults(action="configure")

    trajectory = subparsers.add_parser(
        "trajectory",
        add_help=False,
        help="Export opt-in verified MCP trajectories",
    )
    trajectory.add_argument("trajectory_args", nargs=argparse.REMAINDER)
    trajectory.set_defaults(action="trajectory")

    parser.add_argument("--stdio", action="store_true", help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    role_id = (
        args.role
        or os.environ.get("WALTER_MCP_ROLE")
        or os.environ.get("WALTER_SWARM_ROLE")
    )
    if role_id:
        try:
            role = get_role_profile(role_id)
        except ValueError as exc:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error_code": "INVALID_ROLE",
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
                        "error_code": "ROLE_MCP_DISABLED",
                        "role": role.role_id,
                        "message": (
                            f"{role.role_id} has access_mode='none' and cannot "
                            "start walter mcp"
                        ),
                    },
                    separators=(",", ":"),
                ),
                file=sys.stderr,
            )
            return 1
        os.environ["WALTER_MCP_ROLE"] = role.role_id
    agent_name = args.agent_name or os.environ.get("WALTER_AGENT_NAME")
    if agent_name is not None:
        try:
            normalized_agent_name = normalize_agent_identifier(agent_name)
        except ValueError as exc:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error_code": "INVALID_AGENT_NAME",
                        "message": str(exc),
                    },
                    separators=(",", ":"),
                ),
                file=sys.stderr,
            )
            return 1
        if normalized_agent_name is not None:
            os.environ["WALTER_AGENT_NAME"] = normalized_agent_name
    if args.action == "doctor":
        write_banner(
            sys.stdout,
            enabled=not args.no_banner,
            port=DEFAULT_BRIDGE_PORT,
        )
        print(format_doctor(run_doctor(port=43871)))
        return 0
    if args.action == "trajectory":
        from walter_mcp.trajectory import main as trajectory_main

        return trajectory_main(args.trajectory_args)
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
        if args.client == "antigravity":
            try:
                result = configure_antigravity(
                    command=args.command,
                    port=args.port,
                )
            except (OSError, ValueError, FileNotFoundError) as exc:
                print(f"Antigravity configuration failed: {exc}", file=sys.stderr)
                return 1
            print(json.dumps(result, indent=2))
            return 0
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
