from __future__ import annotations

import json
from pathlib import Path

import pytest

from walter_bridge.runtime import (
    available_ai_clis,
    launch_spec,
    load_config,
    mcp_config,
    read_preferences,
    sanitize_launch_environment,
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
