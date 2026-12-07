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
AI_CONNECTION_PROMPT = (
    "Verify that the W.A.L.T.E.R. MCP server is registered for this AI CLI. "
    "Call bridge_hello and inspect_document, then report the active FreeCAD "
    "document and state_revision. Do not unpack FCStd files or bypass the live "
    "W.A.L.T.E.R. bridge."
)
AI_ACTIVITY_LABELS = {
    "create_box": "Create box",
    "resize_box": "Resize box",
    "cleanup_model_tree": "Clean up model tree",
    "create_body": "Create PartDesign body",
    "create_varset": "Create parameter set",
    "set_parameter": "Change parameter",
    "create_sketch": "Create sketch",
    "add_sketch_geometry_and_constraints": "Constrain sketch",
    "add_datum_plane": "Create datum plane",
    "add_pad": "Add pad",
    "add_pocket": "Add pocket",
    "add_revolution": "Add revolution",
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
        return workspace_path(settings) / ".venv" / "bin" / "walter-mcp"
    elif not isinstance(raw, str) or not raw.strip():
        raise ValueError("mcp_command must be a non-empty string")
    command = Path(raw).expanduser()
    if not command.is_absolute():
        command = workspace_path(settings) / command
    return command


def mcp_config(config: dict[str, Any] | None = None, *, port: int = DEFAULT_BRIDGE_PORT) -> str:
    command = mcp_command(config)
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


def format_ai_activity(item: dict[str, Any]) -> tuple[str, str]:
    """Render a write transaction as user-facing panel text and a debug tooltip."""
    method = str(item.get("method", "unknown"))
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
        text = f"Applied: {label} · {duration_text} · Ctrl+Z available"
        revision = item.get("state_revision")
        tooltip = f"{method}: committed"
        if revision is not None:
            tooltip += f", state_revision={revision}"
        return text, f"{tooltip}, duration={duration_text}"

    error_code = str(item.get("error_code", "INTERNAL_ERROR"))
    reason = AI_ACTIVITY_ERROR_LABELS.get(
        error_code,
        error_code.replace("_", " ").capitalize(),
    )
    text = f"Not applied: {label} · {reason}"
    return text, f"{method}: aborted, error_code={error_code}, duration={duration_text}"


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


def connection_setup_script(
    *,
    ai_cli_command: str,
    config: dict[str, Any] | None = None,
    port: int = DEFAULT_BRIDGE_PORT,
) -> str:
    """Build one terminal session that registers, verifies, and restarts the AI CLI."""
    ai_cli = shlex.split(ai_cli_command)
    if not ai_cli:
        raise ValueError("ai_cli_command must contain a command")
    cli_name = Path(ai_cli[0]).name
    cli_path = shutil.which(ai_cli[0])
    if cli_path is None and not Path(ai_cli[0]).is_file():
        raise ValueError(
            f"AI CLI executable {ai_cli[0]!r} was not found in PATH; "
            "install it or update W.A.L.T.E.R. launch preferences"
        )
    server = mcp_command(config)
    environment = f"WALTER_BRIDGE_PORT={port}"
    if cli_name in {"copilot", "codex"}:
        setup = [
            *ai_cli,
            "mcp",
            "add",
            "--env",
            environment,
            "walter",
            "--",
            str(server),
        ]
    elif cli_name in {"agy", "claude", "gemini"}:
        setup = [*ai_cli, "mcp", "add", "--env", environment, "walter", str(server)]
    else:
        raise ValueError(
            f"Automatic MCP setup is not supported for AI CLI {cli_name!r}; "
            "use copilot, agy, claude, gemini, or codex"
        )

    verify = (
        [*ai_cli, "exec", AI_CONNECTION_PROMPT]
        if cli_name == "codex"
        else [*ai_cli, "--prompt", AI_CONNECTION_PROMPT]
    )
    commands = (
        "set -e",
        shlex.join(setup),
        (
            f"{shlex.join(verify)} || "
            "printf '\\nW.A.L.T.E.R. verification prompt failed; "
            "starting a fresh session so you can inspect the connection.\\n' >&2"
        ),
        f"exec {shlex.join(ai_cli)}",
    )
    return "\n".join(commands)
