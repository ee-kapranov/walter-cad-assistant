#!/usr/bin/env python3
"""Reject edits that do not append to the EOF of an existing numbered ADR."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ADR_PATTERN = re.compile(r"^docs/adr/(?!0000-)\d{4}-.+\.md$")


class CheckError(RuntimeError):
    """An actionable append-only validation failure."""


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ("git", *args),
        check=check,
        capture_output=True,
    )


def changed_paths(staged: bool) -> list[str]:
    diff_args = ["diff", "--cached"] if staged else ["diff", "HEAD"]
    result = git(
        *diff_args,
        "--name-only",
        "--diff-filter=ACDMRTUXB",
        "-z",
    )
    return [
        path
        for path in result.stdout.decode("utf-8", errors="surrogateescape").split("\0")
        if path
    ]


def git_bytes(revision: str, path: str) -> bytes:
    result = git("show", f"{revision}:{path}", check=False)
    if result.returncode != 0:
        raise CheckError(
            f"Cannot read committed version of {path} from {revision}: "
            f"{result.stderr.decode('utf-8', errors='replace').strip()}"
        )
    return result.stdout


def candidate_paths(staged: bool) -> list[str]:
    return sorted(path for path in changed_paths(staged) if ADR_PATTERN.fullmatch(path))


def validate(path: str, staged: bool) -> None:
    base_result = git("cat-file", "-e", f"HEAD:{path}", check=False)
    if base_result.returncode != 0:
        return

    base = git_bytes("HEAD", path)
    if staged:
        new_result = git("show", f":{path}", check=False)
        if new_result.returncode != 0:
            raise CheckError(f"Numbered ADR deletion is forbidden: {path}")
        updated = new_result.stdout
    else:
        current_path = Path(path)
        if not current_path.exists():
            raise CheckError(f"Numbered ADR deletion is forbidden: {path}")
        updated = current_path.read_bytes()

    if not updated.startswith(base):
        raise CheckError(
            f"Append-only ADR violation in {path}: existing committed bytes changed. "
            "Append a dated entry at EOF or supersede it with a new ADR."
        )
    if updated == base:
        return
    if base and not base.endswith((b"\n", b"\r")):
        raise CheckError(
            f"Cannot safely append to {path}: the committed file lacks a final newline."
        )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="check_adr_append_only",
        description=__doc__,
        epilog=(
            "Examples:\n"
            "  python3 scripts/check_adr_append_only.py\n"
            "  python3 scripts/check_adr_append_only.py --staged"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--staged",
        action="store_true",
        help="check the index instead of the current working tree",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    git("rev-parse", "--is-inside-work-tree")
    try:
        for path in candidate_paths(args.staged):
            validate(path, args.staged)
    except CheckError as exc:
        print(f"ADR append-only check failed: {exc}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        print(
            "ADR append-only check could not inspect Git:\n"
            f"{exc.stderr.decode('utf-8', errors='replace').strip()}",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
