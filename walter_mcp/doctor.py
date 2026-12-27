"""Deterministic local diagnostics for W.A.L.T.E.R."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from walter_bridge.runtime import bridge_token_path, read_bridge_token

LMSTUDIO_CONFIGURE_COMMAND = "walter mcp configure lmstudio"


def _check(name: str, status: str, detail: str, fix: str | None = None) -> dict[str, str]:
    return {
        "name": name,
        "status": status,
        "detail": detail,
        "fix": fix or "",
    }


def find_freecad() -> str | None:
    for name in ("FreeCAD", "freecad", "freecadcmd", "FreeCADCmd"):
        found = shutil.which(name)
        if found:
            return found
    flatpak = shutil.which("flatpak")
    if flatpak:
        flatpak_id = os.environ.get("FREECAD_FLATPAK_ID", "org.freecad.FreeCAD")
        try:
            probe = subprocess.run(
                [flatpak, "info", flatpak_id],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            probe = None
        if probe is not None and probe.returncode == 0:
            return flatpak
    return None


def check_freecad() -> dict[str, str]:
    executable = find_freecad()
    if executable is None:
        return _check(
            "FreeCAD",
            "FAIL",
            "No FreeCAD executable found",
            "Install FreeCAD 1.1.4+ or add FreeCAD to PATH",
        )
    try:
        if Path(executable).name == "flatpak":
            flatpak_id = os.environ.get(
                "FREECAD_FLATPAK_ID",
                "org.freecad.FreeCAD",
            )
            command = [
                executable,
                "run",
                "--command=freecadcmd",
                flatpak_id,
                "--version",
            ]
        else:
            command = [executable, "--version"]
        probe = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        detail = (probe.stdout or probe.stderr).strip().splitlines()[0] if (
            probe.stdout or probe.stderr
        ) else executable
    except (OSError, subprocess.TimeoutExpired):
        detail = executable
    return _check("FreeCAD", "PASS", f"{detail} ({executable})")


def check_addon_install(home: Path | None = None) -> dict[str, str]:
    home = home or Path.home()
    candidates = [
        home / ".local/share/FreeCAD/v1-1/Mod/WalterBridge",
        home / ".local/share/FreeCAD/v26-3/Mod/WalterBridge",
        home / ".local/share/FreeCAD/Mod/WalterBridge",
        home / ".var/app/org.freecad.FreeCAD/data/FreeCAD/v1-1/Mod/WalterBridge",
        home / ".var/app/org.freecad.FreeCAD/data/FreeCAD/v26-3/Mod/WalterBridge",
        home / ".var/app/org.freecad.FreeCAD/data/FreeCAD/Mod/WalterBridge",
    ]
    found = [path for path in candidates if path.exists() or path.is_symlink()]
    if found:
        return _check("WalterBridge addon", "PASS", ", ".join(str(path) for path in found))
    return _check(
        "WalterBridge addon",
        "FAIL",
        "No WalterBridge addon installation found",
        "walter mcp install-addon",
    )


def check_bridge(host: str = "127.0.0.1", port: int = 43871) -> dict[str, str]:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            pass
    except OSError:
        return _check(
            "Bridge",
            "FAIL",
            f"No bridge listener at {host}:{port}",
            "Start WalterBridge from FreeCAD, then retry walter mcp doctor",
        )
    return _check("Bridge", "PASS", f"Reachable at {host}:{port}")


def check_pairing_token() -> dict[str, str]:
    path = bridge_token_path()
    try:
        token = read_bridge_token()
    except ValueError as exc:
        return _check(
            "Pairing token",
            "FAIL",
            str(exc),
            "Rotate or repair the bridge token from the FreeCAD W.A.L.T.E.R. panel",
        )
    if not token:
        return _check(
            "Pairing token",
            "WARN",
            f"No token found at {path}",
            "Start WalterBridge once, then run walter mcp --pair-bridge",
        )
    return _check("Pairing token", "PASS", f"Protected token at {path}")


def lmstudio_config_path(
    home: Path | None = None,
    *,
    platform: str | None = None,
    environ: dict[str, str] | None = None,
) -> Path:
    """Return LM Studio's per-user MCP configuration path."""
    platform = platform or sys.platform
    environ = os.environ if environ is None else environ
    if home is not None:
        user_home = home
    elif platform == "win32":
        user_home = Path(environ.get("USERPROFILE", str(Path.home())))
    else:
        user_home = Path.home()
    return user_home / ".lmstudio" / "mcp.json"


def check_lmstudio(
    home: Path | None = None,
    *,
    config_path: Path | None = None,
) -> dict[str, str]:
    path = config_path or lmstudio_config_path(home)
    if not path.is_file():
        return _check(
            "LM Studio",
            "INFO",
            f"LM Studio MCP configuration not found at {path}",
            LMSTUDIO_CONFIGURE_COMMAND,
        )
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return _check(
            "LM Studio",
            "WARN",
            f"Cannot read {path}: {exc}",
            f"Repair {path}, then run {LMSTUDIO_CONFIGURE_COMMAND}",
        )
    if not isinstance(content, dict):
        return _check(
            "LM Studio",
            "WARN",
            f"{path} must contain a JSON object",
            f"Repair {path}, then run {LMSTUDIO_CONFIGURE_COMMAND}",
        )

    servers = content.get("mcpServers")
    if servers is not None and not isinstance(servers, dict):
        return _check(
            "LM Studio",
            "WARN",
            f'LM Studio config field "mcpServers" is invalid in {path}',
            f"Repair {path}, then run {LMSTUDIO_CONFIGURE_COMMAND}",
        )
    walter = servers.get("walter") if isinstance(servers, dict) else None
    if not isinstance(walter, dict):
        return _check(
            "LM Studio",
            "INFO",
            f"LM Studio is available, but no mcpServers.walter entry exists in {path}",
            LMSTUDIO_CONFIGURE_COMMAND,
        )

    command = walter.get("command")
    if not isinstance(command, str) or not command.strip():
        return _check(
            "LM Studio",
            "WARN",
            "The LM Studio mcpServers.walter command is missing or invalid",
            LMSTUDIO_CONFIGURE_COMMAND,
        )
    resolved = shutil.which(command)
    if resolved is None:
        return _check(
            "LM Studio",
            "WARN",
            f"LM Studio W.A.L.T.E.R. command is not resolvable: {command}",
            LMSTUDIO_CONFIGURE_COMMAND,
        )

    if Path(command).name.casefold() in {"walter", "walter.exe"}:
        args = walter.get("args")
        if not isinstance(args, list) or not args or args[0] != "mcp":
            return _check(
                "LM Studio",
                "WARN",
                "LM Studio invokes bare walter without the mcp subcommand",
                LMSTUDIO_CONFIGURE_COMMAND,
            )

    local_cli = next(
        (binary for binary in ("lms", "llmster") if shutil.which(binary)),
        None,
    )
    if local_cli is None:
        return _check(
            "LM Studio",
            "INFO",
            f"Configured for {resolved}; lms and llmster are not available on PATH",
            "Add LM Studio's CLI/daemon to PATH for lms chat in the embedded terminal",
        )
    return _check(
        "LM Studio",
        "PASS",
        f"Configured for {resolved}; {local_cli} is available",
    )


def check_external_tools() -> list[dict[str, str]]:
    checks: list[dict[str, str]] = []
    flatpak = shutil.which("flatpak")
    flatpak_id = os.environ.get("FREECAD_FLATPAK_ID", "org.freecad.FreeCAD")
    for name, binary, fix in (
        ("Gmsh", "gmsh", "Install Gmsh and add it to PATH"),
        ("CalculiX", "ccx", "Install CalculiX and add it to PATH"),
        ("OrcaSlicer", "orca-slicer", "Install OrcaSlicer and add it to PATH"),
        ("Blender", "blender", "Install Blender and add it to PATH"),
    ):
        found = shutil.which(binary)
        if found is None and flatpak and binary in {"gmsh", "ccx"}:
            try:
                probe = subprocess.run(
                    [
                        flatpak,
                        "run",
                        "--command=sh",
                        flatpak_id,
                        "-c",
                        f"command -v {binary}",
                    ],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
            except (OSError, subprocess.TimeoutExpired):
                probe = None
            if probe is not None and probe.returncode == 0:
                flatpak_path = (probe.stdout or "").strip()
                if flatpak_path:
                    found = f"{flatpak_path} (Flatpak)"
        checks.append(
            _check(name, "PASS" if found else "WARN", found or "Not found", fix)
        )
    return checks


def run_doctor(
    *,
    home: Path | None = None,
    port: int = 43871,
    bridge_check: Callable[[str, int], dict[str, str]] | None = None,
) -> list[dict[str, str]]:
    checks = [
        check_freecad(),
        check_addon_install(home),
        (bridge_check or check_bridge)("127.0.0.1", port),
        check_pairing_token(),
        check_lmstudio(home),
        *check_external_tools(),
    ]
    return checks


def format_doctor(checks: list[dict[str, str]]) -> str:
    lines = []
    for check in checks:
        line = f"[{check['status']}] {check['name']}: {check['detail']}"
        if check["fix"]:
            line += f"\n    Fix: {check['fix']}"
        lines.append(line)
    return "\n".join(lines)
