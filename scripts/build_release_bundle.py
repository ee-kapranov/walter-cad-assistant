"""Build an immutable release ZIP only from a clean, tagged Git commit."""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

import tomllib


def run(command: list[str], *, cwd: Path) -> str:
    completed = subprocess.run(
        command,
        cwd=cwd,
        capture_output=True,
        check=False,
        text=True,
    )
    if completed.returncode != 0:
        details = completed.stderr.strip() or completed.stdout.strip()
        raise RuntimeError(
            f"Command failed ({' '.join(command)}): {details or completed.returncode}"
        )
    return completed.stdout


def project_version(repository: Path) -> str:
    with (repository / "pyproject.toml").open("rb") as stream:
        document = tomllib.load(stream)
    version = document["project"]["version"]
    if not isinstance(version, str) or not version:
        raise RuntimeError("pyproject.toml project.version must be a non-empty string")
    return version


def verify_release_source(repository: Path) -> str:
    dirty = run(["git", "status", "--porcelain"], cwd=repository)
    if dirty:
        raise RuntimeError("Release requires a clean Git worktree and index")
    version = project_version(repository)
    expected_tag = f"v{version}"
    tags = {
        line.strip()
        for line in run(["git", "tag", "--points-at", "HEAD"], cwd=repository).splitlines()
        if line.strip()
    }
    if expected_tag not in tags:
        raise RuntimeError(f"Release commit must be tagged exactly {expected_tag}")
    run(["uv", "lock", "--check"], cwd=repository)
    return version


def build_release_bundle(repository: Path, output_dir: Path) -> tuple[Path, Path]:
    version = verify_release_source(repository)
    output_dir.mkdir(parents=True, exist_ok=True)
    archive = output_dir / "walter-cad-assistant-bundle.zip"
    checksum_path = output_dir / f"{archive.name}.sha256"
    run(
        [
            "git",
            "archive",
            "--format=zip",
            "--output",
            str(archive),
            "--prefix=walter-cad-assistant/",
            "HEAD",
        ],
        cwd=repository,
    )
    checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
    checksum_path.write_text(
        f"{checksum}  {archive.name}\n",
        encoding="utf-8",
    )
    print(f"Built v{version}: {archive}")
    print(f"SHA-256: {checksum}")
    return archive, checksum_path


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="build_release_bundle",
        description=(
            "Build an immutable W.A.L.T.E.R. release ZIP only from a clean, "
            "tagged Git commit."
        ),
        epilog=(
            "Examples:\n"
            "  python3 scripts/build_release_bundle.py\n"
            "  python3 scripts/build_release_bundle.py --output-dir ./dist\n"
            "  python3 scripts/build_release_bundle.py --repo /path/to/walter-cad-assistant"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        metavar="PATH",
        help="W.A.L.T.E.R. repository root (default: detected repository)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path.cwd() / "dist",
        metavar="PATH",
        help="Directory for the release ZIP and SHA-256 checksum (default: ./dist)",
    )
    arguments = parser.parse_args()
    repository = arguments.repo.resolve()
    try:
        build_release_bundle(repository, arguments.output_dir.resolve())
    except (OSError, KeyError, RuntimeError, tomllib.TOMLDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
