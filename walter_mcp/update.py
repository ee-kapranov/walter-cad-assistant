"""Deterministic local refresh for the W.A.L.T.E.R. installation."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from walter_bridge.runtime import available_ai_clis, mcp_command, register_mcp
from walter_mcp.doctor import (
    check_knowledge_index,
    check_legacy_project_memory,
    check_local_toolset_budget,
    check_reusable_tools_registry,
)
from walter_mcp.help import WalterHelpFormatter

ROOT = Path(__file__).resolve().parents[1]
SKILL_SOURCE = ROOT / "skills"
SKILL_DESTINATION = Path.home() / ".local" / "share" / "walter-cad-assistant" / "skills"


def _run(command: list[str], *, timeout: int = 120) -> None:
    completed = subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if completed.returncode != 0:
        details = "\n".join(
            part.strip()
            for part in (completed.stdout, completed.stderr)
            if part.strip()
        )
        raise RuntimeError(
            details
            or f"Command failed with exit code {completed.returncode}: {command}"
        )


def _directory_matches(source: Path, destination: Path) -> bool:
    if not destination.is_dir():
        return False
    source_entries = {path.relative_to(source) for path in source.rglob("*")}
    destination_entries = {path.relative_to(destination) for path in destination.rglob("*")}
    if source_entries != destination_entries:
        return False
    for relative in source_entries:
        source_path = source / relative
        destination_path = destination / relative
        if source_path.is_dir() != destination_path.is_dir():
            return False
        if (
            source_path.is_file()
            and source_path.read_bytes() != destination_path.read_bytes()
        ):
            return False
    return True


def sync_skills(source: Path = SKILL_SOURCE, destination: Path = SKILL_DESTINATION) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".walter-skills-", dir=destination.parent))
    staged = temporary / "skills"
    shutil.copytree(source, staged)
    backup = temporary.with_name(f"{temporary.name}.backup")
    if destination.exists() or destination.is_symlink():
        if destination.is_dir() and not destination.is_symlink():
            destination.rename(backup)
        else:
            destination.unlink()
    try:
        staged.rename(destination)
    except Exception:
        if backup.exists():
            backup.rename(destination)
        raise
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
        if backup.exists():
            shutil.rmtree(backup)


def refresh_mcp_tool(root: Path = ROOT) -> Path:
    if not (root / "pyproject.toml").is_file():
        raise RuntimeError(
            "walter update refreshes editable source checkouts only. "
            "For uvx installations, run: uvx --refresh --from walter-cad-assistant walter mcp"
        )
    uv = shutil.which("uv")
    if uv is None:
        raise RuntimeError("uv is required; install uv before running walter update")
    _run([uv, "tool", "install", "--editable", "--force", str(root)])
    executable = mcp_command()
    if not executable.is_file():
        raise RuntimeError(f"W.A.L.T.E.R. MCP executable was not created: {executable}")
    return executable


def refresh_addon(root: Path = ROOT) -> None:
    _run(
        [sys.executable, str(root / "scripts" / "install_addon.py"), "--target", "auto", "--force"],
        timeout=60,
    )


def refresh_mcp_registrations(port: int = 43871) -> list[str]:
    refreshed: list[str] = []
    for cli in available_ai_clis():
        register_mcp(ai_cli_command=cli, port=port)
        refreshed.append(cli)
    return refreshed


def _detect_lmstudio_options(config_path: Path) -> tuple[bool, str]:
    from walter_mcp.cli import DEFAULT_LMSTUDIO_TOOLSETS

    use_uvx = False
    toolsets = DEFAULT_LMSTUDIO_TOOLSETS
    if not config_path.is_file():
        return use_uvx, toolsets
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return use_uvx, toolsets
    servers = payload.get("mcpServers") if isinstance(payload, dict) else None
    walter = servers.get("walter") if isinstance(servers, dict) else None
    if not isinstance(walter, dict):
        return use_uvx, toolsets
    command = walter.get("command")
    if isinstance(command, str) and Path(command).name.casefold() in {"uvx", "uvx.exe"}:
        use_uvx = True
    args = walter.get("args")
    if isinstance(args, list):
        for idx, token in enumerate(args):
            if token == "--toolsets" and idx + 1 < len(args) and isinstance(args[idx + 1], str):
                toolsets = args[idx + 1]
                break
            if isinstance(token, str) and token.startswith("--toolsets="):
                toolsets = token.split("=", 1)[1]
                break
    return use_uvx, toolsets


def refresh_lmstudio_registration(port: int = 43871) -> bool:
    from walter_mcp.cli import configure_lmstudio
    from walter_mcp.doctor import lmstudio_config_path

    config_path = lmstudio_config_path()
    if not config_path.is_file() and not config_path.parent.is_dir():
        return False
    use_uvx, toolsets = _detect_lmstudio_options(config_path)
    configure_lmstudio(
        config_path=config_path,
        port=port,
        use_uvx=use_uvx,
        toolsets=toolsets,
    )
    return True


def check_installation(root: Path = ROOT, *, cwd: Path | None = None) -> list[str]:
    del cwd
    problems: list[str] = []
    executable = mcp_command()
    if not executable.is_file():
        problems.append(f"MCP executable missing: {executable}")
    if not _directory_matches(root / "skills", SKILL_DESTINATION):
        problems.append(f"Installed skills differ: {SKILL_DESTINATION}")
    for check in (
        check_reusable_tools_registry(root),
        check_knowledge_index(),
        check_local_toolset_budget(),
    ):
        if check["status"] == "FAIL":
            problems.append(f"{check['name']}: {check['detail']}")
    return problems


def check_installation_warnings(*, cwd: Path | None = None) -> list[str]:
    warnings: list[str] = []
    legacy = check_legacy_project_memory(cwd)
    if legacy["status"] == "WARN":
        warnings.append(f"{legacy['name']}: {legacy['detail']} ({legacy['fix']})")
    return warnings


def update_installed(*, check: bool = False, port: int = 43871) -> int:
    if check:
        problems = check_installation()
        warnings = check_installation_warnings()
        for warning in warnings:
            print(f"WARN: {warning}", file=sys.stderr)
        if problems:
            for problem in problems:
                print(f"FAIL: {problem}", file=sys.stderr)
            return 1
        print("OK: installed W.A.L.T.E.R. MCP, skills, registry, and FTS5 index are current")
        return 0

    refresh_mcp_tool()
    sync_skills()
    refresh_addon()
    registrations = refresh_mcp_registrations(port=port)
    lmstudio_refreshed = refresh_lmstudio_registration(port=port)
    problems = check_installation()
    warnings = check_installation_warnings()
    for warning in warnings:
        print(f"WARN: {warning}", file=sys.stderr)
    if problems:
        for problem in problems:
            print(f"FAIL: {problem}", file=sys.stderr)
        return 1

    print("OK: refreshed W.A.L.T.E.R. MCP executable")
    print(f"OK: synchronized {len(list(SKILL_DESTINATION.glob('*')))} skill directories")
    print("OK: refreshed FreeCAD addon links")
    if registrations:
        print(f"OK: refreshed MCP registration for: {', '.join(registrations)}")
    else:
        print("INFO: no supported installed AI CLI detected")
    if lmstudio_refreshed:
        print("OK: refreshed LM Studio MCP configuration")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="walter update",
        description=(
            "Refresh the local W.A.L.T.E.R. MCP executable, skills, FreeCAD addon, "
            "and supported AI-client registrations."
        ),
        epilog=(
            "Examples:\n"
            "  walter update\n"
            "  walter update --check\n"
            "  walter update --port 43871"
        ),
        formatter_class=WalterHelpFormatter,
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify installed assets and exit without changing them",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=43871,
        metavar="PORT",
        help="W.A.L.T.E.R. FreeCAD bridge TCP port (default: 43871)",
    )
    args = parser.parse_args(argv)
    try:
        return update_installed(check=args.check, port=args.port)
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
