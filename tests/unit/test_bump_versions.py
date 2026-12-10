from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/bump_versions.py"
SPEC = importlib.util.spec_from_file_location("bump_versions", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
bump_versions = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bump_versions)


def test_bump_semver_modes() -> None:
    assert bump_versions.bump_semver("1.2.3", "patch") == "1.2.4"
    assert bump_versions.bump_semver("1.2.3", "minor") == "1.3.0"
    assert bump_versions.bump_semver("1.2.3", "major") == "2.0.0"


def test_bump_updates_both_repositories_independently(tmp_path: Path) -> None:
    walter = tmp_path / "walter-cad-assistant"
    oscar = tmp_path / "oscar-cad-vision"
    (walter / "walter_bridge").mkdir(parents=True)
    (walter / "walter_mcp").mkdir()
    (oscar / "oscar_vision").mkdir(parents=True)

    (walter / "pyproject.toml").write_text(
        '[project]\nname = "walter-cad-assistant"\nversion = "1.2.3"\n',
        encoding="utf-8",
    )
    (oscar / "pyproject.toml").write_text(
        '[project]\nname = "oscar-cad-vision"\nversion = "1.2.3"\n',
        encoding="utf-8",
    )
    (walter / "walter_bridge" / "__init__.py").write_text(
        '__version__ = "1.2.3"\n',
        encoding="utf-8",
    )
    (walter / "walter_mcp" / "__init__.py").write_text(
        '__version__ = "1.2.3"\n',
        encoding="utf-8",
    )
    (walter / "walter_mcp" / "server.py").write_text(
        'server = MCPServer("W.A.L.T.E.R.", version="1.2.3")\n',
        encoding="utf-8",
    )
    (walter / "uv.lock").write_text(
        '[[package]]\nname = "walter-cad-assistant"\nversion = "1.2.3"\n',
        encoding="utf-8",
    )
    (oscar / "oscar_vision" / "__init__.py").write_text(
        '__version__ = "1.2.3"\n',
        encoding="utf-8",
    )

    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--walter-root",
            str(walter),
            "--oscar-root",
            str(oscar),
            "--walter-set",
            "1.2.4",
            "--oscar-set",
            "2.3.0",
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 0, completed.stderr
    assert 'version = "1.2.4"' in (walter / "pyproject.toml").read_text(
        encoding="utf-8"
    )
    assert 'version = "2.3.0"' in (oscar / "pyproject.toml").read_text(
        encoding="utf-8"
    )
    assert '__version__ = "1.2.4"' in (
        walter / "walter_bridge" / "__init__.py"
    ).read_text(encoding="utf-8")
    assert 'name = "walter-cad-assistant"\nversion = "1.2.4"' in (
        walter / "uv.lock"
    ).read_text(encoding="utf-8")
    assert '__version__ = "2.3.0"' in (
        oscar / "oscar_vision" / "__init__.py"
    ).read_text(encoding="utf-8")
    for root in (walter, oscar):
        changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
        assert "# Changelog" in changelog
        assert "## [" in changelog
