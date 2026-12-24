from __future__ import annotations

import subprocess
import sys

import pytest

from walter_mcp.cli import parse_args
from walter_swarm.cli import build_parser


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
    "arguments",
    [
        ["--help"],
        ["init", "--help"],
        ["step", "--help"],
        ["run", "--help"],
        ["status", "--help"],
        ["release-lease", "--help"],
        ["doctor", "--help"],
        ["setup", "--help"],
    ],
)
def test_walter_swarm_help_is_available(
    arguments: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = build_parser()
    with pytest.raises(SystemExit) as exit_info:
        parser.parse_args(arguments)

    assert exit_info.value.code == 0
    assert "Example" in capsys.readouterr().out


def test_walter_swarm_root_help_lists_command_descriptions(
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = build_parser()
    with pytest.raises(SystemExit) as exit_info:
        parser.parse_args(["--help"])

    assert exit_info.value.code == 0
    help_output = capsys.readouterr().out
    assert "Initialize swarm state" in help_output
    assert "Advance one checkpoint" in help_output
    assert "Run a swarm workflow" in help_output
    assert "Print the current swarm state" in help_output
    assert "Release this document's worker lease" in help_output
    assert "Inspect trusted swarm configuration" in help_output
    assert "Configure the AI backend" in help_output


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
