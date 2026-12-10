from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/build_release_bundle.py"


def _git(repository: Path, *arguments: str) -> None:
    subprocess.run(
        ["git", *arguments],
        cwd=repository,
        check=True,
        capture_output=True,
        text=True,
    )


def _release_repository(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    repository = tmp_path / "repository"
    repository.mkdir()
    (repository / "pyproject.toml").write_text(
        '[project]\nname = "test-release"\nversion = "1.2.3"\n',
        encoding="utf-8",
    )
    (repository / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    (repository / "tracked.txt").write_text("release\n", encoding="utf-8")
    _git(repository, "init")
    _git(repository, "config", "user.email", "release@example.invalid")
    _git(repository, "config", "user.name", "Release Test")
    _git(repository, "add", ".")
    environment = os.environ.copy()
    environment.update(
        {
            "GIT_AUTHOR_DATE": "2026-01-02T03:04:05+00:00",
            "GIT_COMMITTER_DATE": "2026-01-02T03:04:05+00:00",
        }
    )
    subprocess.run(
        ["git", "commit", "-m", "release fixture"],
        cwd=repository,
        check=True,
        capture_output=True,
        text=True,
        env=environment,
    )
    _git(repository, "tag", "v1.2.3")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    uv = bin_dir / "uv"
    uv.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    uv.chmod(0o755)
    environment["PATH"] = f"{bin_dir}:{environment['PATH']}"
    return repository, environment


def test_release_bundle_is_reproducible_and_emits_checksum(tmp_path: Path) -> None:
    repository, environment = _release_repository(tmp_path)
    hashes: list[str] = []

    for index in range(2):
        output = tmp_path / f"dist-{index}"
        completed = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--repo",
                str(repository),
                "--output-dir",
                str(output),
            ],
            check=False,
            capture_output=True,
            text=True,
            env=environment,
        )
        assert completed.returncode == 0, completed.stderr
        archive = output / "walter-cad-assistant-bundle.zip"
        checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
        assert (output / f"{archive.name}.sha256").read_text(
            encoding="utf-8"
        ).startswith(checksum)
        hashes.append(checksum)

    assert hashes[0] == hashes[1]


def test_release_bundle_rejects_dirty_worktree(tmp_path: Path) -> None:
    repository, environment = _release_repository(tmp_path)
    (repository / "untracked.txt").write_text("dirty\n", encoding="utf-8")

    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--repo",
            str(repository),
            "--output-dir",
            str(tmp_path / "dist"),
        ],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )

    assert completed.returncode != 0
    assert "clean Git worktree" in completed.stderr
    assert not (tmp_path / "dist").exists()
