from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from walter_bridge.banner import render_banner, strip_ansi, write_banner
from walter_bridge.runtime import launch_spec
from walter_mcp.cli import main as mcp_main
from walter_swarm.cli import main as swarm_main


class TtyBuffer(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_banner_is_compact_7_bit_ascii() -> None:
    rendered = render_banner(color=True, port=43871, environ={})
    plain = strip_ansi(rendered)

    assert all(ord(character) < 128 for character in rendered)
    assert len(plain.splitlines()) == 4
    assert max(map(len, plain.splitlines())) <= 52
    assert plain == (
        "    \\\\        //   W.A.L.T.E.R.\n"
        "     \\\\  /\\  //    Engineer-first | Live FreeCAD\n"
        "      \\\\//\\\\//     Local MCP | 127.0.0.1:43871\n"
        "       \\/  \\/      Made in Ukraine"
    )


def test_banner_colors_only_when_allowed() -> None:
    colored = render_banner(color=True, environ={})
    assert "\x1b[1;38;2;0;87;183m" in colored
    assert "\x1b[1;38;2;255;215;0m" in colored

    assert "\x1b[" not in render_banner(color=False, environ={})
    assert "\x1b[" not in render_banner(color=True, environ={"NO_COLOR": "1"})
    assert "\x1b[" not in render_banner(color=True, environ={"TERM": "dumb"})
    assert "\x1b[" not in render_banner(
        color=True,
        stream=io.StringIO(),
        environ={},
    )


def test_banner_opt_out_and_non_tty_suppress_output() -> None:
    assert render_banner(color=True, environ={"WALTER_NO_BANNER": "1"}) == ""

    output = io.StringIO()
    assert not write_banner(output)
    assert output.getvalue() == ""

    tty_output = TtyBuffer()
    assert not write_banner(
        tty_output,
        environ={"WALTER_NO_BANNER": "1"},
    )
    assert tty_output.getvalue() == ""


def test_mcp_doctor_banner_is_tty_only_and_opt_out_works(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("walter_mcp.cli.run_doctor", lambda **_kwargs: [])
    output = TtyBuffer()
    monkeypatch.setattr("walter_mcp.cli.sys.stdout", output)

    assert mcp_main(["doctor"]) == 0
    assert output.getvalue().startswith("    \\\\")

    disabled_output = TtyBuffer()
    monkeypatch.setattr("walter_mcp.cli.sys.stdout", disabled_output)
    assert mcp_main(["doctor", "--no-banner"]) == 0
    assert "W.A.L.T.E.R." not in disabled_output.getvalue()


def test_panel_terminal_banner_wraps_ai_without_changing_direct_launch(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("walter_bridge.runtime.sys.platform", "linux")
    monkeypatch.setattr("walter_bridge.runtime.shutil.which", lambda name: f"/usr/bin/{name}")

    direct = launch_spec(
        terminal_command="gnome-terminal",
        ai_cli_command="copilot --agent freecad",
        working_directory=tmp_path,
    )
    assert direct[1][-3:] == ["copilot", "--agent", "freecad"]

    bannered = launch_spec(
        terminal_command="gnome-terminal",
        ai_cli_command="copilot --agent freecad",
        working_directory=tmp_path,
        show_banner=True,
    )
    assert bannered[1][0:3] == ["--working-directory", str(tmp_path), "--"]
    assert bannered[1][3] == "/bin/sh"
    assert "W.A.L.T.E.R." in bannered[1][7]
    assert bannered[1][-3:] == ["copilot", "--agent", "freecad"]


def test_mcp_stdio_never_emits_banner(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        "walter_mcp.cli.write_banner",
        lambda *_args, **_kwargs: pytest.fail("stdio attempted to print a banner"),
    )
    monkeypatch.setattr("walter_mcp.server.main", lambda: None)

    assert mcp_main(["--stdio"]) == 0
    assert capsys.readouterr().out == ""


def test_swarm_json_stdout_never_gets_banner(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))

    assert swarm_main(["doctor"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert "W.A.L.T.E.R." not in json.dumps(payload)
