from __future__ import annotations

import subprocess
import sys

import pytest

from walter_mcp.cli import parse_args


def test_walter_mcp_help_lists_descriptions_and_examples() -> None:
    with pytest.raises(SystemExit) as exit_info:
        parse_args(["--help"])

    assert exit_info.value.code == 0


def test_walter_update_help_lists_options_and_examples() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "walter_mcp.update", "--help"],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0
    assert "--check" in result.stdout
    assert "--port" in result.stdout
    assert "Examples:" in result.stdout


@pytest.mark.parametrize(
    ("arguments", "required_text"),
    [
        (["doctor", "--help"], "Check the FreeCAD bridge"),
        (["install-addon", "--help"], "Install or update the WalterBridge"),
        (["configure", "--help"], "supported AI client"),
    ],
)
def test_walter_mcp_subcommand_help(
    arguments: list[str],
    required_text: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        parse_args(arguments)

    assert exit_info.value.code == 0
    assert required_text in capsys.readouterr().out


@pytest.mark.parametrize(
    "script",
    [
        "scripts/install_addon.py",
        "scripts/bump_versions.py",
        "scripts/build_release_bundle.py",
        "scripts/build_site.py",
        "scripts/check_adr_append_only.py",
    ],
)
def test_script_help_contains_examples(script: str) -> None:
    result = subprocess.run(
        [sys.executable, script, "--help"],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0
    assert "Examples:" in result.stdout
