from __future__ import annotations

import subprocess
import sys

import pytest

from walter_mcp.launcher import build_parser


@pytest.mark.parametrize(
    "arguments",
    [
        ["--help"],
    ],
)
def test_unified_walter_help_is_available(
    arguments: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = build_parser()
    with pytest.raises(SystemExit) as exit_info:
        parser.parse_args(arguments)

    assert exit_info.value.code == 0
    assert "W.A.L.T.E.R." in capsys.readouterr().out


@pytest.mark.parametrize(
    ("command", "required_text"),
    [
        ("mcp", "Start the W.A.L.T.E.R. MCP server"),
        ("msp", "Start the W.A.L.T.E.R. MCP server"),
        ("doctor", "Check the FreeCAD bridge"),
        ("update", "Refresh the local W.A.L.T.E.R."),
        ("trajectory", "Opt-in export of privacy-scrubbed"),
    ],
)
def test_unified_walter_subcommand_help_is_forwarded(
    command: str,
    required_text: str,
) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "walter_mcp.launcher", command, "--help"],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0
    assert required_text in result.stdout


def test_bare_walter_launcher_prints_help() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "walter_mcp.launcher"],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0
    assert "W.A.L.T.E.R." in result.stdout
    assert "mcp" in result.stdout
    assert "swarm" not in result.stdout
