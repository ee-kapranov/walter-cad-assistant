from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest

from walter_bridge.runtime import (
    BRIDGE_TOKEN_PATH,
    available_ai_clis,
    bridge_token_path,
    detect_terminal,
    ensure_bridge_token,
    format_active_ai_activity,
    format_ai_activity,
    format_selected_ai_agent,
    launch_spec,
    load_config,
    mcp_command,
    mcp_registration_commands,
    oscar_mcp_command,
    read_bridge_token,
    read_preferences,
    recent_ai_activity,
    register_mcp,
    sanitize_launch_environment,
    shell_command,
    tools_root,
    workspace_path,
)


def test_runtime_paths_are_cwd_independent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert workspace_path({}).name == "walter-cad-assistant"
    assert tools_root({}) == workspace_path({}) / "walter_tools"


def test_bridge_token_is_created_privately_and_reused(tmp_path: Path) -> None:
    config = {"bridge_token_path": str(tmp_path / "secrets" / "bridge-token")}

    first = ensure_bridge_token(config)
    second = ensure_bridge_token(config)

    path = bridge_token_path(config)
    assert first == second
    padded = first + "=" * (-len(first) % 4)
    assert len(base64.urlsafe_b64decode(padded)) == 32
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700


def test_bridge_token_rejects_symlink(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.write_text("t" * 32, encoding="utf-8")
    link = tmp_path / "bridge-token"
    link.symlink_to(target)

    with pytest.raises(ValueError, match="must not be a symlink"):
        ensure_bridge_token({"bridge_token_path": str(link)})


def test_bridge_token_reader_rejects_insecure_permissions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "bridge-token"
    path.write_text("t" * 32, encoding="utf-8")
    path.chmod(0o644)
    monkeypatch.setenv("WALTER_BRIDGE_TOKEN_FILE", str(path))

    with pytest.raises(ValueError, match="mode 0600"):
        read_bridge_token()


def test_user_config_overrides_workspace_and_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("walter_bridge.runtime.shutil.which", lambda _name: None)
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
    assert mcp_command(config) == (
        tmp_path / "workspace/.venv/bin/custom-walter"
    )


def test_mcp_registration_includes_oscar_when_configured(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    oscar_bin = tmp_path / "oscar-cad-vision" / ".venv" / "bin" / "oscar-mcp"
    oscar_bin.parent.mkdir(parents=True)
    oscar_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    walter_bin = tmp_path / "workspace" / ".venv" / "bin" / "walter"
    walter_bin.parent.mkdir(parents=True)
    walter_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(
        "walter_bridge.runtime.shutil.which",
        lambda name: f"/usr/bin/{name}" if name == "copilot" else None,
    )
    commands = mcp_registration_commands(
        ai_cli_command="copilot",
        config={
            "workspace_path": str(tmp_path / "workspace"),
            "oscar_workspace_path": str(tmp_path / "oscar-cad-vision"),
        },
        port=49123,
    )
    assert commands[1] == (
        "oscar",
        ["copilot", "mcp", "add", "oscar", "--", str(oscar_bin.resolve())],
    )


def test_oscar_mcp_command_returns_none_when_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("walter_bridge.runtime.shutil.which", lambda _name: None)
    command = oscar_mcp_command(
        {
            "workspace_path": str(tmp_path / "workspace"),
            "oscar_workspace_path": str(tmp_path / "missing-oscar"),
        }
    )
    assert command is None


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


def test_windows_connection_setup_builds_native_command(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("walter_bridge.runtime.sys.platform", "win32")
    monkeypatch.setattr(
        "walter_bridge.runtime.shutil.which",
        lambda name: rf"C:\Tools\{name}" if name == "copilot.exe" else None,
    )

    walter_bin = tmp_path / "walter.exe"
    walter_bin.write_text("", encoding="utf-8")
    commands = mcp_registration_commands(
        ai_cli_command="copilot.exe",
        config={
            "workspace_path": str(tmp_path),
            "mcp_command": str(walter_bin),
        },
        port=43991,
    )

    assert commands == [
        (
            "walter",
            [
                "copilot.exe",
                "mcp",
                "add",
                "walter",
                "--env",
                "WALTER_BRIDGE_PORT=43991",
                "--env",
                f"WALTER_BRIDGE_TOKEN_FILE={BRIDGE_TOKEN_PATH}",
                "--",
                str(walter_bin),
                "mcp",
            ],
        )
    ]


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
        lambda name: f"/opt/walter/bin/{name}"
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
        lambda name: f"/opt/walter/bin/{name}"
        if name in {"copilot", "agy"}
        else None,
    )
    assert available_ai_clis() == ["agy", "copilot"]


@pytest.mark.parametrize("cli", ["copilot", "agy"])
def test_mcp_registration_command_is_non_interactive(
    cli: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(
        "walter_bridge.runtime.shutil.which",
        lambda name: f"/usr/bin/{name}" if name == cli else None,
    )

    walter_bin = tmp_path / "walter"
    walter_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    commands = mcp_registration_commands(
        ai_cli_command=cli,
        config={
            "mcp_command": str(walter_bin),
            "oscar_mcp_command": "missing-oscar-mcp",
        },
        port=43991,
    )

    assert len(commands) == 1
    assert commands[0][0] == "walter"
    command = commands[0][1]
    if cli == "copilot":
        assert command[:9] == [
            cli,
            "mcp",
            "add",
            "walter",
            "--env",
            "WALTER_BRIDGE_PORT=43991",
            "--env",
            f"WALTER_BRIDGE_TOKEN_FILE={BRIDGE_TOKEN_PATH}",
            "--",
        ]
    else:
        assert command[:7] == [
            cli,
            "mcp",
            "add",
            "--env",
            "WALTER_BRIDGE_PORT=43991",
            "--env",
            f"WALTER_BRIDGE_TOKEN_FILE={BRIDGE_TOKEN_PATH}",
        ]
    assert command[-2:] == [str(walter_bin), "mcp"]


@pytest.mark.parametrize("cli", ["copilot", "agy"])
def test_mcp_registration_commands_include_oscar_when_available(
    cli: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(
        "walter_bridge.runtime.shutil.which",
        lambda name: f"/usr/bin/{name}" if name in {cli, "oscar-mcp"} else None,
    )
    oscar_bin = tmp_path / "oscar-cad-vision" / ".venv" / "bin" / "oscar-mcp"
    oscar_bin.parent.mkdir(parents=True)
    oscar_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    walter_bin = tmp_path / "workspace" / ".venv" / "bin" / "walter"
    walter_bin.parent.mkdir(parents=True)
    walter_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    commands = mcp_registration_commands(
        ai_cli_command=cli,
        config={
            "workspace_path": str(tmp_path / "workspace"),
            "oscar_workspace_path": str(tmp_path / "oscar-cad-vision"),
        },
        port=43991,
    )

    expected_oscar = (
        [cli, "mcp", "add", "oscar", "--", str(oscar_bin.resolve())]
        if cli == "copilot"
        else [cli, "mcp", "add", "oscar", str(oscar_bin.resolve())]
    )
    assert commands[1] == ("oscar", expected_oscar)


def test_mcp_registration_rejects_unknown_cli(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(
        "walter_bridge.runtime.shutil.which",
        lambda name: f"/usr/bin/{name}" if name == "custom-agent" else None,
    )
    walter_bin = tmp_path / "walter"
    walter_bin.write_text("#!/bin/sh\n", encoding="utf-8")

    with pytest.raises(ValueError, match="Automatic MCP setup is not supported"):
        mcp_registration_commands(
            ai_cli_command="custom-agent",
            config={"mcp_command": str(walter_bin)},
        )


def test_register_mcp_refreshes_duplicate_entry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    walter_bin = tmp_path / "walter"
    walter_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    calls: list[list[str]] = []
    results = iter(
        [
            (1, "", 'Server "walter" already exists.'),
            (0, "removed", ""),
            (0, "added", ""),
        ]
    )

    def run(command: list[str], **_kwargs: object) -> object:
        calls.append(command)
        returncode, stdout, stderr = next(results)
        return type(
            "Completed",
            (),
            {
                "returncode": returncode,
                "stdout": stdout,
                "stderr": stderr,
            },
        )()

    monkeypatch.setattr(
        "walter_bridge.runtime.shutil.which",
        lambda name: f"/usr/bin/{name}" if name == "copilot" else None,
    )
    monkeypatch.setattr("walter_bridge.runtime.subprocess.run", run)

    register_mcp(
        ai_cli_command="copilot",
        config={
            "mcp_command": str(walter_bin),
            "oscar_mcp_command": "missing-oscar-mcp",
        },
        port=43991,
    )

    assert calls[1] == ["copilot", "mcp", "remove", "walter"]
    assert calls[0] == calls[2]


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


def test_format_active_ai_activity_reports_running_and_ready_states() -> None:
    text, tooltip = format_active_ai_activity(
        [
            {"method": "inspect_document", "status": "queued"},
            {"method": "set_object_property", "status": "running"},
        ]
    )

    assert text == "AI agent: Working — Change object property (+1 queued)"
    assert "active requests=2" in tooltip
    assert format_active_ai_activity([]) == (
        "AI agent: Ready",
        "Waiting for the next W.A.L.T.E.R. request.",
    )


def test_format_ai_activity_and_active_show_agent_badge_and_role_tooltip() -> None:
    text, tooltip = format_ai_activity(
        {
            "method": "add_pad",
            "status": "committed",
            "duration_ms": 22.0,
            "state_revision": 4,
            "agent_name": "walter-builder",
            "agent_role": "builder",
        }
    )
    assert text == "Applied [walter-builder]: Add pad · 22 ms · Ctrl+Z available"
    assert "agent=walter-builder" in tooltip
    assert "role=builder" in tooltip

    aborted_text, aborted_tooltip = format_ai_activity(
        {
            "method": "add_pad",
            "status": "aborted",
            "duration_ms": 5.0,
            "error_code": "REVISION_MISMATCH",
            "agent_role": "builder",
        }
    )
    assert aborted_text == "Not applied [builder]: Add pad · The document changed first"
    assert "agent=builder" in aborted_tooltip
    assert "role=" not in aborted_tooltip

    active_text, active_tooltip = format_active_ai_activity(
        [
            {
                "method": "audit_geometry",
                "status": "running",
                "agent_name": "walter-qa",
                "agent_role": "qa_readonly",
            }
        ]
    )
    assert active_text == "AI agent: Working [walter-qa] — Audit geometry"
    assert "agent=walter-qa" in active_tooltip
    assert "role=qa_readonly" in active_tooltip


def test_format_selected_ai_agent_uses_cli_basename() -> None:
    text, tooltip = format_selected_ai_agent("/usr/bin/copilot --agent freecad")

    assert text == "Selected AI agent: copilot"
    assert tooltip == "Configured AI CLI: /usr/bin/copilot --agent freecad"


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
