"""CWD-independent paths and user configuration for the FreeCAD addon."""

from __future__ import annotations

import json
import logging
import os
import secrets
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path, PureWindowsPath
from typing import Any

from walter_bridge.banner import render_banner

LOGGER = logging.getLogger(__name__)

DEFAULT_BRIDGE_PORT = 43871
BRIDGE_PREFERENCES = "User parameter:BaseApp/Preferences/Mod/WalterBridge"
if sys.platform == "win32":
    CONFIG_PATH = (
        Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
        / "walter-cad"
        / "config.json"
    )
else:
    config_home = Path(
        os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))
    )
    CONFIG_PATH = config_home / "walter-cad" / "config.json"
BRIDGE_TOKEN_PATH = CONFIG_PATH.with_name("bridge.token")
PACKAGE_DIR = Path(__file__).resolve().parent
REPOSITORY_ROOT = PACKAGE_DIR.parent
FORBIDDEN_LAUNCH_ENVIRONMENT = {
    "LD_LIBRARY_PATH",
    "PYTHONHOME",
    "PYTHONPATH",
}
AI_CLI_CANDIDATES = ("agy", "copilot", "claude", "gemini", "codex")
AI_ACTIVITY_LABELS = {
    "create_box": "Create box",
    "resize_box": "Resize box",
    "cleanup_model_tree": "Clean up model tree",
    "create_body": "Create PartDesign body",
    "create_varset": "Create parameter set",
    "set_parameter": "Change parameter",
    "set_object_property": "Change object property",
    "create_sketch": "Create sketch",
    "add_sketch_geometry_and_constraints": "Constrain sketch",
    "add_datum_plane": "Create datum plane",
    "add_pad": "Add pad",
    "add_pocket": "Add pocket",
    "add_revolution": "Add revolution",
    "add_loft": "Add loft",
    "add_pattern": "Add pattern",
    "add_dressup": "Add fillet or chamfer",
    "add_countersunk_hole_pattern": "Add countersunk holes",
    "create_assembly": "Create assembly",
    "add_assembly_component": "Add assembly component",
    "add_assembly_joint": "Add assembly joint",
    "add_sheetmetal_base_wall": "Create SheetMetal wall",
    "add_sheetmetal_bend": "Add SheetMetal bend",
    "unfold_sheetmetal": "Unfold SheetMetal part",
    "run_fem_analysis": "Run FEM analysis",
    "create_techdraw_page": "Create TechDraw page",
    "run_reusable_tool": "Run reusable CAD tool",
}
HIDDEN_AI_ACTIVITY_METHODS = {"execute_freecad_python"}
AI_ACTIVITY_ERROR_LABELS = {
    "BUSY_IN_EDIT_MODE": "FreeCAD was in edit mode",
    "RECOMPUTE_FAILED": "FreeCAD could not rebuild the model",
    "REVISION_MISMATCH": "The document changed first",
    "EXPIRED_BEFORE_EXECUTION": "The request expired before it ran",
    "INVALID_REQUEST": "The AI request was invalid",
    "TIMEOUT_EXCEEDED": "The operation timed out",
}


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


def bridge_token_path(config: dict[str, Any] | None = None) -> Path:
    settings = load_config() if config is None else config
    raw = settings.get("bridge_token_path")
    if raw is None:
        return BRIDGE_TOKEN_PATH
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("bridge_token_path must be a non-empty string")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = CONFIG_PATH.parent / path
    return path.absolute()


def ensure_bridge_token(config: dict[str, Any] | None = None) -> str:
    """Create or validate the per-user bridge credential with private permissions."""
    path = bridge_token_path(config)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "nt":
        path.parent.chmod(0o700)
    if path.is_symlink():
        raise ValueError(f"W.A.L.T.E.R. bridge token path must not be a symlink: {path}")
    if not path.exists():
        descriptor: int | None = None
        try:
            descriptor = os.open(
                path,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
            )
            token = secrets.token_urlsafe(32)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                descriptor = None
                stream.write(token + "\n")
        except FileExistsError:
            LOGGER.debug(
                "W.A.L.T.E.R. pairing token already exists; reusing it",
            )
        finally:
            if descriptor is not None:
                os.close(descriptor)
    try:
        _secure_bridge_token_path(path)
        token = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise ValueError(f"Cannot read W.A.L.T.E.R. bridge token {path}: {exc}") from exc
    if len(token) < 32:
        raise ValueError(
            f"W.A.L.T.E.R. bridge token {path} must contain at least 32 characters"
        )
    return token


def rotate_bridge_token(config: dict[str, Any] | None = None) -> str:
    """Atomically replace the per-user bridge credential."""
    path = bridge_token_path(config)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "nt":
        path.parent.chmod(0o700)
    if path.is_symlink():
        raise ValueError(f"W.A.L.T.E.R. bridge token path must not be a symlink: {path}")
    token = secrets.token_urlsafe(32)
    descriptor: int | None = None
    temporary_path: Path | None = None
    try:
        descriptor, raw_path = tempfile.mkstemp(
            prefix=f".{path.name}.",
            dir=path.parent,
        )
        temporary_path = Path(raw_path)
        if os.name != "nt":
            os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            descriptor = None
            stream.write(token + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        _secure_bridge_token_path(temporary_path)
        os.replace(temporary_path, path)
        temporary_path = None
        _secure_bridge_token_path(path)
    finally:
        if descriptor is not None:
            os.close(descriptor)
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return token


def _secure_bridge_token_path(path: Path) -> None:
    if os.name != "nt":
        os.chmod(path, 0o600)
        return
    try:
        import getpass

        completed = subprocess.run(
            [
                "icacls",
                str(path),
                "/inheritance:r",
                "/grant:r",
                f"{getpass.getuser()}:F",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(
            f"Cannot restrict W.A.L.T.E.R. bridge token ACL {path}: {exc}"
        ) from exc
    if completed.returncode != 0:
        raise ValueError(
            f"Cannot restrict W.A.L.T.E.R. bridge token ACL {path}: "
            f"{completed.stderr.strip() or completed.stdout.strip()}"
        )


def read_bridge_token() -> str | None:
    """Resolve a token from an explicit value or the protected token file."""
    direct = os.environ.get("WALTER_BRIDGE_TOKEN", "").strip()
    if direct:
        if len(direct) < 32:
            raise ValueError(
                "WALTER_BRIDGE_TOKEN must contain at least 32 characters"
            )
        return direct
    configured = os.environ.get("WALTER_BRIDGE_TOKEN_FILE")
    path = Path(configured).expanduser() if configured else bridge_token_path()
    descriptor: int | None = None
    try:
        flags = os.O_RDONLY
        if os.name != "nt" and hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = os.open(path, flags)
        token_stat = os.fstat(descriptor)
        if not stat.S_ISREG(token_stat.st_mode):
            raise ValueError(
                f"W.A.L.T.E.R. bridge token {path} must be a regular file"
            )
        if os.name != "nt" and token_stat.st_mode & 0o077:
            raise ValueError(
                f"W.A.L.T.E.R. bridge token {path} must have mode 0600"
            )
        with os.fdopen(descriptor, "r", encoding="utf-8") as stream:
            descriptor = None
            token = stream.read().strip()
    except FileNotFoundError:
        return None
    except OSError as exc:
        if path.is_symlink():
            raise ValueError(
                f"W.A.L.T.E.R. bridge token path must not be a symlink: {path}"
            ) from exc
        raise ValueError(f"Cannot read W.A.L.T.E.R. bridge token {path}: {exc}") from exc
    finally:
        if descriptor is not None:
            os.close(descriptor)
    if token and len(token) < 32:
        raise ValueError(
            f"W.A.L.T.E.R. bridge token {path} must contain at least 32 characters"
        )
    return token or None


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


def mcp_command(config: dict[str, Any] | None = None) -> Path:
    """Resolve the configured W.A.L.T.E.R. stdio MCP executable."""
    settings = load_config() if config is None else config
    raw = settings.get("mcp_command")
    if raw is None:
        scripts_dir = "Scripts" if sys.platform == "win32" else "bin"
        executable = "walter.exe" if sys.platform == "win32" else "walter"
        return workspace_path(settings) / ".venv" / scripts_dir / executable
    elif not isinstance(raw, str) or not raw.strip():
        raise ValueError("mcp_command must be a non-empty string")
    command = Path(raw).expanduser()
    command_is_absolute = command.is_absolute() or (
        sys.platform == "win32" and PureWindowsPath(raw).is_absolute()
    )
    if not command_is_absolute:
        command = workspace_path(settings) / command
    return command


def oscar_workspace_path(config: dict[str, Any] | None = None) -> Path:
    settings = load_config() if config is None else config
    raw = settings.get("oscar_workspace_path")
    if raw is None:
        return (workspace_path(settings).parent / "oscar-cad-vision").resolve()
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("oscar_workspace_path must be a non-empty string")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = workspace_path(settings) / path
    return path.resolve()


def oscar_mcp_command(config: dict[str, Any] | None = None) -> Path | None:
    settings = load_config() if config is None else config
    raw = settings.get("oscar_mcp_command")
    if raw is not None and (not isinstance(raw, str) or not raw.strip()):
        raise ValueError("oscar_mcp_command must be a non-empty string")

    def _candidate_from_workspace(base: Path, command_name: str) -> Path | None:
        for scripts_dir in ("Scripts", "bin"):
            candidate = base / ".venv" / scripts_dir / command_name
            if candidate.is_file():
                return candidate.resolve()
        return None

    command_name = "oscar-mcp.exe" if sys.platform == "win32" else "oscar-mcp"
    if isinstance(raw, str):
        explicit = Path(raw).expanduser()
        explicit_is_absolute = explicit.is_absolute() or (
            sys.platform == "win32" and PureWindowsPath(raw).is_absolute()
        )
        if explicit_is_absolute:
            return explicit.resolve() if explicit.is_file() else None
        oscar_root = oscar_workspace_path(settings)
        for candidate in (
            oscar_root / explicit,
            workspace_path(settings) / explicit,
        ):
            if candidate.is_file():
                return candidate.resolve()
        resolved = shutil.which(raw)
        return Path(resolved).resolve() if resolved else None

    oscar_root = oscar_workspace_path(settings)
    local = _candidate_from_workspace(oscar_root, command_name)
    if local is not None:
        return local
    sibling = _candidate_from_workspace(
        workspace_path(settings).parent / "oscar-cad-vision",
        command_name,
    )
    if sibling is not None:
        return sibling
    resolved = shutil.which("oscar-mcp")
    return Path(resolved).resolve() if resolved else None


def _format_agent_label(item: dict[str, Any]) -> str | None:
    for key in ("agent_name", "agent_role"):
        value = item.get(key)
        if isinstance(value, str):
            stripped = value.strip()
            if stripped:
                return stripped
    return None


def _agent_tooltip_suffix(item: dict[str, Any]) -> str:
    agent = _format_agent_label(item)
    if agent is None:
        return ""
    role = item.get("agent_role")
    suffix = f", agent={agent}"
    if isinstance(role, str) and role.strip() and role.strip() != agent:
        suffix += f", role={role.strip()}"
    return suffix


def format_ai_activity(item: dict[str, Any]) -> tuple[str, str]:
    """Render a write transaction as user-facing panel text and a debug tooltip."""
    method = str(item.get("method", "unknown"))
    agent = _format_agent_label(item)
    agent_badge = f" [{agent}]" if agent is not None else ""
    agent_tooltip = _agent_tooltip_suffix(item)
    summary = item.get("summary")
    normalized_summary = (
        " ".join(str(summary).split())[:120] if isinstance(summary, str) else ""
    )
    label = (
        normalized_summary
        if normalized_summary
        else AI_ACTIVITY_LABELS.get(method, method.replace("_", " ").capitalize())
    )
    duration = item.get("duration_ms")
    if not isinstance(duration, (int, float)):
        duration_text = "unknown time"
    elif float(duration) < 1000:
        duration_text = f"{float(duration):.0f} ms"
    elif float(duration) < 60_000:
        duration_text = f"{float(duration) / 1000:.1f} s"
    else:
        minutes, seconds = divmod(round(float(duration) / 1000), 60)
        duration_text = f"{minutes}m {seconds}s"
    if item.get("status") == "committed":
        text = f"Applied{agent_badge}: {label} · {duration_text} · Ctrl+Z available"
        revision = item.get("state_revision")
        tooltip = f"{method}: committed"
        if revision is not None:
            tooltip += f", state_revision={revision}"
        return text, f"{tooltip}, duration={duration_text}{agent_tooltip}"

    error_code = str(item.get("error_code", "INTERNAL_ERROR"))
    reason = AI_ACTIVITY_ERROR_LABELS.get(
        error_code,
        error_code.replace("_", " ").capitalize(),
    )
    text = f"Not applied{agent_badge}: {label} · {reason}"
    return (
        text,
        f"{method}: aborted, error_code={error_code}, duration={duration_text}{agent_tooltip}",
    )


def recent_ai_activity(
    transactions: list[dict[str, Any]],
    *,
    limit: int = 8,
) -> list[tuple[str, str]]:
    """Return only user-meaningful AI changes, newest first."""
    visible = [
        item
        for item in transactions
        if (
            item.get("method") not in HIDDEN_AI_ACTIVITY_METHODS
            or (
                isinstance(item.get("summary"), str)
                and bool(str(item["summary"]).strip())
            )
        )
    ]
    return [format_ai_activity(item) for item in reversed(visible[-limit:])]


def format_active_ai_activity(requests: list[dict[str, Any]]) -> tuple[str, str]:
    """Render the current queued or running AI request for the panel."""
    if not requests:
        return "AI agent: Ready", "Waiting for the next W.A.L.T.E.R. request."
    running = next(
        (item for item in requests if item.get("status") == "running"),
        None,
    )
    current = running or requests[0]
    method = str(current.get("method", "unknown"))
    label = AI_ACTIVITY_LABELS.get(
        method,
        method.replace("_", " ").capitalize(),
    )
    state = "Working"
    agent = _format_agent_label(current)
    agent_badge = f" [{agent}]" if agent is not None else ""
    agent_tooltip = _agent_tooltip_suffix(current)
    count = len(requests)
    suffix = f" (+{count - 1} queued)" if count > 1 else ""
    return (
        f"AI agent: {state}{agent_badge} — {label}{suffix}",
        f"{current.get('status', 'unknown')}: {method}; active requests={count}{agent_tooltip}",
    )


def format_selected_ai_agent(command: str) -> tuple[str, str]:
    """Render the configured AI CLI as the Workbench's selected agent."""
    tokens = _split_command(command)
    if not tokens:
        return "Selected AI agent: Unknown", "No AI CLI command is configured."
    executable = tokens[0]
    name = Path(executable).name
    if name.lower().endswith(".exe"):
        name = name[:-4]
    return (
        f"Selected AI agent: {name}",
        f"Configured AI CLI: {command}",
    )


def read_preferences(app: Any) -> dict[str, Any]:
    group = app.ParamGet(BRIDGE_PREFERENCES)
    port = group.GetInt("port", DEFAULT_BRIDGE_PORT)
    if not 1 <= port <= 65535:
        port = DEFAULT_BRIDGE_PORT
    default_terminal = detect_terminal()
    configured_terminal = group.GetString("terminal_command", default_terminal)
    if _command_available(configured_terminal):
        terminal_command = configured_terminal
    else:
        terminal_command = default_terminal
        if configured_terminal != terminal_command:
            group.SetString("terminal_command", terminal_command)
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
        "terminal_command": terminal_command,
    }


def detect_ai_cli() -> str:
    return next((name for name in AI_CLI_CANDIDATES if shutil.which(name)), "codex")


def detect_terminal() -> str:
    """Return an installed external terminal command for the current platform."""
    candidates = (
        ("wt.exe", "powershell.exe", "pwsh.exe", "cmd.exe")
        if sys.platform == "win32"
        else ("gnome-terminal", "konsole", "xfce4-terminal", "xterm")
    )
    return next((name for name in candidates if shutil.which(name)), candidates[0])


def available_ai_clis() -> list[str]:
    return [name for name in AI_CLI_CANDIDATES if shutil.which(name)]


def _command_available(command: str) -> bool:
    tokens = _split_command(command)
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


def _split_command(command: str | list[str]) -> list[str]:
    if isinstance(command, list):
        return command.copy()
    if sys.platform != "win32":
        return shlex.split(command)
    tokens = shlex.split(command, posix=False)
    return [
        token[1:-1]
        if len(token) >= 2 and token[0] == token[-1] and token[0] in {'"', "'"}
        else token
        for token in tokens
    ]


def _powershell_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _powershell_invocation(arguments: list[str]) -> str:
    if not arguments:
        raise ValueError("Command arguments cannot be empty")
    return "& " + " ".join(_powershell_quote(value) for value in arguments)


def shell_command(script: str) -> list[str]:
    """Return a host shell invocation suitable for an external terminal."""
    if sys.platform == "win32":
        return [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-NoExit",
            "-Command",
            script,
        ]
    return ["/bin/sh", "-c", script]


def _terminal_ai_command(
    ai_cli: list[str],
    *,
    show_banner: bool,
    banner_port: int,
) -> list[str]:
    if not show_banner:
        return ai_cli
    banner = render_banner(color=True, port=banner_port)
    if not banner:
        return ai_cli
    if sys.platform == "win32":
        script = (
            f"if ($env:WALTER_NO_BANNER -ne '1') {{ "
            f"Write-Host {_powershell_quote(banner)} }}; "
            f"{_powershell_invocation(ai_cli)}"
        )
        return [
            "powershell.exe",
            "-NoProfile",
            "-Command",
            script,
        ]
    script = (
        'if [ -t 1 ] && [ "$WALTER_NO_BANNER" != "1" ] && [ -n "$1" ]; then '
        "printf '%s\\n\\n' \"$1\"; fi; shift; exec \"$@\""
    )
    return ["/bin/sh", "-c", script, "walter-banner", banner, *ai_cli]


def launch_spec(
    *,
    terminal_command: str,
    ai_cli_command: str | list[str],
    working_directory: Path,
    show_banner: bool = False,
    banner_port: int = DEFAULT_BRIDGE_PORT,
) -> tuple[str, list[str], str]:
    """Build a detached terminal request for a host-installed AI CLI."""
    terminal = _split_command(terminal_command)
    ai_cli = _split_command(ai_cli_command)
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
    terminal_ai = _terminal_ai_command(
        ai_cli,
        show_banner=show_banner,
        banner_port=banner_port,
    )
    executable_name = Path(program).name.casefold()
    if executable_name == "gnome-terminal":
        args.extend(
            ["--working-directory", str(working_directory), "--", *terminal_ai]
        )
    elif sys.platform == "win32" and executable_name == "wt.exe":
        args.extend(["-d", str(working_directory), "--", *terminal_ai])
    elif sys.platform == "win32" and executable_name in {"powershell.exe", "pwsh.exe"}:
        if show_banner:
            ai_invocation = _powershell_invocation(terminal_ai)
            location = (
                f"Set-Location -LiteralPath {_powershell_quote(str(working_directory))}; "
                f"{ai_invocation}"
            )
        else:
            location = (
                f"Set-Location -LiteralPath {_powershell_quote(str(working_directory))}; "
                f"{_powershell_invocation(ai_cli)}"
            )
        args.extend(["-NoExit", "-Command", location])
    elif sys.platform == "win32" and executable_name == "cmd.exe":
        command = (
            f'cd /d "{str(working_directory)}" && '
            f"call {subprocess.list2cmdline(terminal_ai)}"
        )
        args.extend(["/D", "/S", "/K", command])
    else:
        args.extend(["-e", *terminal_ai])
    return program, args, str(working_directory)


def mcp_registration_commands(
    *,
    ai_cli_command: str,
    config: dict[str, Any] | None = None,
    port: int = DEFAULT_BRIDGE_PORT,
) -> list[tuple[str, list[str]]]:
    """Build non-interactive MCP registration commands for an AI CLI."""
    ai_cli = _split_command(ai_cli_command)
    if not ai_cli:
        raise ValueError("ai_cli_command must contain a command")
    cli_name = Path(ai_cli[0]).name.casefold()
    if cli_name.endswith(".exe"):
        cli_name = cli_name[:-4]
    cli_path = shutil.which(ai_cli[0])
    if cli_path is None and not Path(ai_cli[0]).is_file():
        raise ValueError(
            f"AI CLI executable {ai_cli[0]!r} was not found in PATH; "
            "install it or update W.A.L.T.E.R. launch preferences"
        )
    server = mcp_command(config)
    if not server.is_file():
        raise ValueError(f"W.A.L.T.E.R. MCP executable was not found: {server}")
    oscar_server = oscar_mcp_command(config)
    environment = [
        "--env",
        f"WALTER_BRIDGE_PORT={port}",
        "--env",
        f"WALTER_BRIDGE_TOKEN_FILE={bridge_token_path(config)}",
    ]
    if cli_name == "copilot":
        walter_command = [
            *ai_cli,
            "mcp",
            "add",
            "walter",
            *environment,
            "--",
            str(server),
            "mcp",
        ]
        oscar_command = (
            [*ai_cli, "mcp", "add", "oscar", "--", str(oscar_server)]
            if oscar_server is not None
            else None
        )
    elif cli_name == "codex":
        walter_command = [
            *ai_cli,
            "mcp",
            "add",
            "walter",
            *environment,
            "--",
            str(server),
            "mcp",
        ]
        oscar_command = None
    elif cli_name == "claude":
        walter_command = [
            *ai_cli,
            "mcp",
            "add",
            "walter",
            "-e",
            f"WALTER_BRIDGE_PORT={port}",
            "-e",
            f"WALTER_BRIDGE_TOKEN_FILE={bridge_token_path(config)}",
            "--",
            str(server),
            "mcp",
        ]
        oscar_command = (
            [*ai_cli, "mcp", "add", "oscar", "--", str(oscar_server)]
            if oscar_server is not None
            else None
        )
    elif cli_name in {"agy", "gemini"}:
        walter_command = [
            *ai_cli,
            "mcp",
            "add",
            *environment,
            "walter",
            str(server),
            "mcp",
        ]
        oscar_command = (
            [*ai_cli, "mcp", "add", "oscar", str(oscar_server)]
            if oscar_server is not None
            else None
        )
    else:
        raise ValueError(
            f"Automatic MCP setup is not supported for AI CLI {cli_name!r}; "
            "use copilot, agy, claude, gemini, or codex"
        )
    commands = [("walter", walter_command)]
    if oscar_command is not None:
        commands.append(("oscar", oscar_command))
    return commands


def register_mcp(
    *,
    ai_cli_command: str,
    config: dict[str, Any] | None = None,
    port: int = DEFAULT_BRIDGE_PORT,
    timeout: float = 20.0,
) -> None:
    """Register W.A.L.T.E.R. and refresh duplicate user-level MCP entries."""
    registrations = mcp_registration_commands(
        ai_cli_command=ai_cli_command,
        config=config,
        port=port,
    )
    environment = sanitize_launch_environment(os.environ)
    for server_name, command in registrations:
        completed = subprocess.run(
            command,
            capture_output=True,
            check=False,
            env=environment,
            text=True,
            timeout=timeout,
        )
        if completed.returncode == 0:
            continue

        details = "\n".join(
            part.strip()
            for part in (completed.stdout, completed.stderr)
            if part.strip()
        )
        duplicate_markers = (
            "already exists",
            "already configured",
            "already registered",
        )
        if not any(marker in details.casefold() for marker in duplicate_markers):
            raise RuntimeError(
                details
                or f"MCP registration failed with exit code {completed.returncode}"
            )

        ai_cli = _split_command(ai_cli_command)
        removed = subprocess.run(
            [*ai_cli, "mcp", "remove", server_name],
            capture_output=True,
            check=False,
            env=environment,
            text=True,
            timeout=timeout,
        )
        if removed.returncode != 0:
            remove_details = "\n".join(
                part.strip()
                for part in (removed.stdout, removed.stderr)
                if part.strip()
            )
            raise RuntimeError(
                f"The existing {server_name} MCP entry could not be refreshed: "
                f"{remove_details or removed.returncode}"
            )

        refreshed = subprocess.run(
            command,
            capture_output=True,
            check=False,
            env=environment,
            text=True,
            timeout=timeout,
        )
        if refreshed.returncode != 0:
            refresh_details = "\n".join(
                part.strip()
                for part in (refreshed.stdout, refreshed.stderr)
                if part.strip()
            )
            raise RuntimeError(
                refresh_details
                or f"MCP registration failed with exit code {refreshed.returncode}"
            )
