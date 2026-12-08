from __future__ import annotations

import json
from pathlib import Path

import pytest

from walter_bridge.runtime import (
    AI_CONNECTION_PROMPT,
    available_ai_clis,
    connection_setup_script,
    detect_terminal,
    format_ai_activity,
    launch_spec,
    load_config,
    mcp_config,
    read_preferences,
    recent_ai_activity,
    sanitize_launch_environment,
    shell_command,
    tools_root,
    workspace_path,
)


def test_runtime_paths_are_cwd_independent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert workspace_path({}).name == "walter-cad-assistant"
    assert tools_root({}) == workspace_path({}) / "walter_tools"


def test_user_config_overrides_workspace_and_paths(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "workspace_path": str(tmp_path / "workspace"),
                "walter_tools_path": "shared-tools",
                "mcp_command": ".venv/bin/custom-walter",
            }
        ),
        encoding="utf-8",
    )
    config = load_config(config_path)
    assert workspace_path(config) == (tmp_path / "workspace").resolve()
    assert tools_root(config) == (tmp_path / "workspace" / "shared-tools").resolve()
    rendered = json.loads(mcp_config(config, port=49123))
    assert rendered["mcpServers"]["walter"] == {
        "command": str((tmp_path / "workspace/.venv/bin/custom-walter").resolve()),
        "env": {"WALTER_BRIDGE_PORT": "49123"},
    }


def test_launch_environment_drops_appimage_pollution() -> None:
    clean = sanitize_launch_environment(
        {
            "PATH": "/usr/bin",
            "HOME": "/home/engineer",
            "LD_LIBRARY_PATH": "/tmp/appimage/usr/lib",
            "PYTHONHOME": "/tmp/appimage/usr",
            "PYTHONPATH": "/tmp/appimage",
            "QT_PLUGIN_PATH": "/tmp/appimage/plugins",
            "DISPLAY": ":1",
        }
    )
    assert clean == {
        "PATH": "/usr/bin",
        "HOME": "/home/engineer",
        "DISPLAY": ":1",
    }


def test_launch_spec_uses_gnome_terminal_working_directory() -> None:
    program, arguments, working_directory = launch_spec(
        terminal_command="/usr/bin/gnome-terminal --wait",
        ai_cli_command="/usr/bin/true --full-auto",
        working_directory=Path("/tmp/design"),
    )
    assert program == "/usr/bin/gnome-terminal"
    assert arguments == [
        "--wait",
        "--working-directory",
        "/tmp/design",
        "--",
        "/usr/bin/true",
        "--full-auto",
    ]
    assert working_directory == "/tmp/design"


def test_launch_spec_reports_missing_ai_cli() -> None:
    with pytest.raises(ValueError, match="AI CLI executable.*not found"):
        launch_spec(
            terminal_command="/usr/bin/gnome-terminal",
            ai_cli_command="walter-definitely-missing-cli",
            working_directory=Path("/tmp/design"),
        )


def test_launch_spec_uses_windows_terminal_working_directory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("walter_bridge.runtime.sys.platform", "win32")
    monkeypatch.setattr(
        "walter_bridge.runtime.shutil.which",
        lambda name: {
            "wt.exe": r"C:\Windows\wt.exe",
            "copilot.exe": r"C:\Tools\copilot.exe",
        }.get(name),
    )

    program, arguments, working_directory = launch_spec(
        terminal_command="wt.exe --tabColor #336699",
        ai_cli_command="copilot.exe --agent freecad",
        working_directory=Path(r"C:\Projects\CAD"),
    )

    assert program == "wt.exe"
    assert arguments == [
        "--tabColor",
        "#336699",
        "-d",
        r"C:\Projects\CAD",
        "--",
        "copilot.exe",
        "--agent",
        "freecad",
    ]
    assert working_directory == r"C:\Projects\CAD"


def test_windows_terminal_falls_back_to_powershell(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("walter_bridge.runtime.sys.platform", "win32")
    monkeypatch.setattr(
        "walter_bridge.runtime.shutil.which",
        lambda name: r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        if name == "powershell.exe"
        else None,
    )

    assert detect_terminal() == "powershell.exe"
    assert shell_command("Write-Host 'ready'") == [
        "powershell.exe",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-NoExit",
        "-Command",
        "Write-Host 'ready'",
    ]


def test_windows_connection_setup_uses_powershell(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("walter_bridge.runtime.sys.platform", "win32")
    monkeypatch.setattr(
        "walter_bridge.runtime.shutil.which",
        lambda name: rf"C:\Tools\{name}" if name == "copilot.exe" else None,
    )

    script = connection_setup_script(
        ai_cli_command="copilot.exe",
        config={"workspace_path": r"C:\Walter", "mcp_command": r"C:\Walter\walter.exe"},
        port=43991,
    )

    assert script.startswith("$ErrorActionPreference = 'Stop'")
    assert "'copilot.exe' 'mcp' 'add'" in script
    assert r"C:\Walter\walter.exe" in script
    assert "/bin/sh" not in script


def test_invalid_config_surfaces_error(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON object"):
        load_config(path)


def test_stale_codex_preference_migrates_to_installed_copilot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class PreferenceGroup:
        def __init__(self) -> None:
            self.ai_cli_command = "codex"

        def GetInt(self, _name: str, default: int) -> int:
            return default

        def GetBool(self, _name: str, default: bool) -> bool:
            return default

        def GetString(self, name: str, default: str) -> str:
            if name == "ai_cli_command":
                return self.ai_cli_command
            return default

        def SetString(self, name: str, value: str) -> None:
            if name == "ai_cli_command":
                self.ai_cli_command = value

    group = PreferenceGroup()
    monkeypatch.setattr(
        "walter_bridge.runtime.shutil.which",
        lambda name: f"/home/al4evec/.local/bin/{name}"
        if name in {"copilot", "gnome-terminal"}
        else None,
    )
    app = type("App", (), {"ParamGet": lambda self, _path: group})()

    preferences = read_preferences(app)

    assert preferences["ai_cli_command"] == "copilot"
    assert group.ai_cli_command == "copilot"


def test_available_ai_clis_lists_installed_supported_commands(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "walter_bridge.runtime.shutil.which",
        lambda name: f"/home/al4evec/.local/bin/{name}"
        if name in {"copilot", "agy"}
        else None,
    )
    assert available_ai_clis() == ["copilot", "agy"]


@pytest.mark.parametrize("cli", ["copilot", "agy"])
def test_connection_setup_script_registers_verifies_and_restarts(
    cli: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "walter_bridge.runtime.shutil.which",
        lambda name: f"/usr/bin/{name}" if name == cli else None,
    )

    script = connection_setup_script(
        ai_cli_command=cli,
        config={"workspace_path": "/workspace"},
        port=43991,
    )

    lines = script.splitlines()
    assert lines[0] == "set -e"
    assert lines[1].startswith(
        f"{cli} mcp add --env WALTER_BRIDGE_PORT=43991 walter "
    )
    if cli == "copilot":
        assert " walter -- " in lines[1]
    assert "/workspace/.venv/bin/walter-mcp" in lines[1]
    assert lines[2].startswith(f"{cli} --prompt ")
    assert AI_CONNECTION_PROMPT in lines[2]
    assert lines[3] == f"exec {cli}"


def test_connection_setup_script_rejects_unknown_cli(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "walter_bridge.runtime.shutil.which",
        lambda name: f"/usr/bin/{name}" if name == "custom-agent" else None,
    )

    with pytest.raises(ValueError, match="Automatic MCP setup is not supported"):
        connection_setup_script(ai_cli_command="custom-agent")


def test_format_ai_activity_explains_committed_undo() -> None:
    text, tooltip = format_ai_activity(
        {
            "method": "set_parameter",
            "status": "committed",
            "duration_ms": 12.4,
            "state_revision": 7,
        }
    )

    assert text == "Applied: Change parameter · 12 ms · Ctrl+Z available"
    assert "state_revision=7" in tooltip
    long_text, _ = format_ai_activity(
        {
            "method": "execute_freecad_python",
            "status": "committed",
            "duration_ms": 83_275,
        }
    )
    assert "1m 23s" in long_text


@pytest.mark.parametrize(
    ("error_code", "reason"),
    [
        ("BUSY_IN_EDIT_MODE", "FreeCAD was in edit mode"),
        ("REVISION_MISMATCH", "The document changed first"),
    ],
)
def test_format_ai_activity_explains_unapplied_failures(
    error_code: str,
    reason: str,
) -> None:
    text, tooltip = format_ai_activity(
        {
            "method": "add_pad",
            "status": "aborted",
            "duration_ms": 4,
            "error_code": error_code,
        }
    )

    assert text == f"Not applied: Add pad · {reason}"
    assert error_code in tooltip


def test_recent_ai_activity_hides_internal_custom_python() -> None:
    entries = recent_ai_activity(
        [
            {
                "method": "execute_freecad_python",
                "status": "committed",
                "duration_ms": 200,
            },
            {
                "method": "add_pad",
                "status": "committed",
                "duration_ms": 20,
            },
        ]
    )

    assert len(entries) == 1
    assert entries[0][0].startswith("Applied: Add pad")


def test_recent_ai_activity_uses_custom_python_reason() -> None:
    entries = recent_ai_activity(
        [
            {
                "method": "execute_freecad_python",
                "summary": "Add the mounting bosses selected by the engineer",
                "status": "committed",
                "duration_ms": 200,
            }
        ]
    )

    assert entries[0][0].startswith(
        "Applied: Add the mounting bosses selected by the engineer"
    )
