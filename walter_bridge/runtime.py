"""CWD-independent paths and user configuration for the FreeCAD addon."""

from __future__ import annotations

import json
import os
import shlex
import shutil
from pathlib import Path
from typing import Any

DEFAULT_BRIDGE_PORT = 43871
BRIDGE_PREFERENCES = "User parameter:BaseApp/Preferences/Mod/WalterBridge"
CONFIG_PATH = Path("~/.config/walter-cad/config.json").expanduser()
PACKAGE_DIR = Path(__file__).resolve().parent
REPOSITORY_ROOT = PACKAGE_DIR.parent
FORBIDDEN_LAUNCH_ENVIRONMENT = {
    "LD_LIBRARY_PATH",
    "PYTHONHOME",
    "PYTHONPATH",
}
AI_CLI_CANDIDATES = ("copilot", "agy", "claude", "gemini", "codex")


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    """Load an optional user config without inventing fallback values on errors."""
    if not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot read W.A.L.T.E.R. config {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"W.A.L.T.E.R. config {path} must contain a JSON object")
    return value


def workspace_path(config: dict[str, Any] | None = None) -> Path:
    settings = load_config() if config is None else config
    raw = settings.get("workspace_path")
    if raw is None:
        return REPOSITORY_ROOT
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("workspace_path must be a non-empty string")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = REPOSITORY_ROOT / path
    return path.resolve()


def tools_root(config: dict[str, Any] | None = None) -> Path:
    settings = load_config() if config is None else config
    raw = settings.get("walter_tools_path")
    if raw is None:
        return REPOSITORY_ROOT / "walter_tools"
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("walter_tools_path must be a non-empty string")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = workspace_path(settings) / path
    return path.resolve()


def mcp_config(config: dict[str, Any] | None = None, *, port: int = DEFAULT_BRIDGE_PORT) -> str:
    settings = load_config() if config is None else config
    raw = settings.get("mcp_command")
    if raw is None:
        command = workspace_path(settings) / ".venv" / "bin" / "walter-mcp"
    elif not isinstance(raw, str) or not raw.strip():
        raise ValueError("mcp_command must be a non-empty string")
    else:
        command = Path(raw).expanduser()
        if not command.is_absolute():
            command = workspace_path(settings) / command
    return json.dumps(
        {
            "mcpServers": {
                "walter": {
                    "command": str(command),
                    "env": {"WALTER_BRIDGE_PORT": str(port)},
                }
            }
        },
        indent=2,
    )


def read_preferences(app: Any) -> dict[str, Any]:
    group = app.ParamGet(BRIDGE_PREFERENCES)
    port = group.GetInt("port", DEFAULT_BRIDGE_PORT)
    if not 1 <= port <= 65535:
        port = DEFAULT_BRIDGE_PORT
    default_terminal = shutil.which("gnome-terminal") or "gnome-terminal"
    default_ai = detect_ai_cli()
    configured_ai = group.GetString("ai_cli_command", default_ai)
    if _command_available(configured_ai):
        ai_cli_command = configured_ai
    else:
        ai_cli_command = default_ai
        if configured_ai != ai_cli_command:
            group.SetString("ai_cli_command", ai_cli_command)
    return {
        "auto_start": bool(group.GetBool("auto_start", False)),
        "port": port,
        "ai_cli_command": ai_cli_command,
        "terminal_command": group.GetString("terminal_command", default_terminal),
    }


def detect_ai_cli() -> str:
    return next((name for name in AI_CLI_CANDIDATES if shutil.which(name)), "codex")


def available_ai_clis() -> list[str]:
    return [name for name in AI_CLI_CANDIDATES if shutil.which(name)]


def _command_available(command: str) -> bool:
    tokens = shlex.split(command)
    if not tokens:
        return False
    executable = Path(tokens[0]).expanduser()
    return shutil.which(tokens[0]) is not None or executable.is_file()


def write_preferences(app: Any, values: dict[str, Any]) -> None:
    group = app.ParamGet(BRIDGE_PREFERENCES)
    group.SetBool("auto_start", bool(values.get("auto_start", False)))
    port = int(values.get("port", DEFAULT_BRIDGE_PORT))
    if not 1 <= port <= 65535:
        raise ValueError(f"Bridge port must be from 1 to 65535, got {port}")
    group.SetInt("port", port)
    for key in ("ai_cli_command", "terminal_command"):
        if key in values:
            group.SetString(key, str(values[key]))


def sanitize_launch_environment(
    environment: os._Environ[str] | dict[str, str],
) -> dict[str, str]:
    """Remove AppImage runtime variables that break host CLI executables."""
    return {
        key: value
        for key, value in environment.items()
        if key not in FORBIDDEN_LAUNCH_ENVIRONMENT and not key.startswith("QT_")
    }


def launch_spec(
    *,
    terminal_command: str,
    ai_cli_command: str,
    working_directory: Path,
) -> tuple[str, list[str], str]:
    """Build a detached terminal request for a host-installed AI CLI."""
    terminal = shlex.split(terminal_command)
    ai_cli = shlex.split(ai_cli_command)
    if not terminal or not ai_cli:
        raise ValueError("terminal_command and ai_cli_command must contain commands")
    terminal_path = shutil.which(terminal[0])
    if terminal_path is None and not Path(terminal[0]).is_file():
        raise ValueError(f"Terminal executable {terminal[0]!r} was not found in PATH")
    ai_path = shutil.which(ai_cli[0])
    if ai_path is None and not Path(ai_cli[0]).is_file():
        raise ValueError(
            f"AI CLI executable {ai_cli[0]!r} was not found in PATH; "
            "install it or update W.A.L.T.E.R. launch preferences"
        )
    program = terminal[0]
    args = terminal[1:]
    if Path(program).name == "gnome-terminal":
        args.extend(["--working-directory", str(working_directory), "--", *ai_cli])
    else:
        args.extend(["-e", *ai_cli])
    return program, args, str(working_directory)
