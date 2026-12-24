#!/usr/bin/env python3
"""Bump W.A.L.T.E.R. and O.S.C.A.R. independently and generate changelogs."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

SEMVER_PATTERN = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


def project_version(repository: Path) -> str:
    text = (repository / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'(?m)^version = "([^"]+)"$', text)
    version = match.group(1) if match is not None else None
    if not isinstance(version, str) or not SEMVER_PATTERN.fullmatch(version):
        raise RuntimeError(f"{repository / 'pyproject.toml'} has an invalid project version")
    return version


def bump_semver(version: str, kind: str) -> str:
    match = SEMVER_PATTERN.fullmatch(version)
    if match is None:
        raise ValueError(f"Invalid semantic version: {version}")
    major, minor, patch = (int(part) for part in match.groups())
    if kind == "major":
        return f"{major + 1}.0.0"
    if kind == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def replace_once(path: Path, pattern: str, replacement: str) -> None:
    text = path.read_text(encoding="utf-8")
    updated, count = re.subn(pattern, replacement, text, count=1)
    if count != 1:
        raise RuntimeError(f"Expected one version match in {path}, found {count}")
    if updated != text:
        path.write_text(updated, encoding="utf-8")


def bump_project(root: Path, old_version: str, version: str) -> list[Path]:
    changed: list[Path] = []

    def update(path: Path, pattern: str, replacement: str) -> None:
        before = path.read_text(encoding="utf-8")
        replace_once(path, pattern, replacement)
        if path.read_text(encoding="utf-8") != before:
            changed.append(path)

    changelog = write_changelog(root, version)
    changed.append(changelog)

    update(root / "pyproject.toml", r'version = "[^"]+"', f'version = "{version}"')

    for init_path in (
        root / "oscar_vision" / "__init__.py",
        root / "walter_bridge" / "__init__.py",
        root / "walter_mcp" / "__init__.py",
    ):
        if init_path.is_file():
            update(init_path, r'__version__ = "[^"]+"', f'__version__ = "{version}"')

    walter_server = root / "walter_mcp" / "server.py"
    if walter_server.is_file():
        update(
            walter_server,
            r'version="[^"]+"',
            f'version="{version}"',
        )

    package_xml = root / "walter_bridge" / "package.xml"
    if package_xml.is_file():
        update(package_xml, r"<version>[^<]+</version>", f"<version>{version}</version>")

    uv_lock = root / "uv.lock"
    if uv_lock.is_file():
        update(
            uv_lock,
            r'(name = "walter-cad-assistant"\nversion = ")[^"]+(")',
            rf'\g<1>{version}\g<2>',
        )

    egg_info = root / "walter_cad_assistant.egg-info" / "PKG-INFO"
    if egg_info.is_file():
        update(egg_info, r"(?m)^Version: .+$", f"Version: {version}")

    site_index = root / "docs" / "index.html"
    if site_index.is_file():
        update(site_index, r" MCP [^<]+</span>", f" MCP {version}</span>")

    bootstrap = root / "bootstrap.sh"
    if bootstrap.is_file():
        update(bootstrap, r'version = "[^"]+"', f'version = "{version}"')
        update(bootstrap, r'__version__ = "[^"]+"', f'__version__ = "{version}"')
        update(bootstrap, r'assert __version__ == "[^"]+"', f'assert __version__ == "{version}"')

    linux_installer = root / "scripts" / "installers" / "install-walter-linux.sh"
    if linux_installer.is_file():
        update(
            linux_installer,
            r'release_tag=\$\{WALTER_RELEASE_TAG:-"v[^"]+"\}',
            rf'release_tag=${{WALTER_RELEASE_TAG:-"v{version}"}}',
        )

    windows_installer = root / "scripts" / "installers" / "install-walter-windows.ps1"
    if windows_installer.is_file():
        update(
            windows_installer,
            r'/releases/download/v[^/]+/',
            f"/releases/download/v{version}/",
        )

    return changed


def bump_kind_from_changes(repository: Path) -> str:
    """Derive a semver bump from local Conventional Commit messages."""
    try:
        tags = subprocess.run(
            ["git", "tag", "--merged", "HEAD", "--sort=-v:refname"],
            cwd=repository,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        return "patch"

    latest_tag = next(
        (
            tag
            for tag in tags
            if SEMVER_PATTERN.fullmatch(tag.removeprefix("v"))
        ),
        None,
    )
    range_spec = f"{latest_tag}..HEAD" if latest_tag else "HEAD"
    try:
        messages = subprocess.run(
            ["git", "log", "--format=%B%x00", range_spec],
            cwd=repository,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return "patch"

    if re.search(r"(?m)^BREAKING CHANGE:|^[^\n]*!:", messages):
        return "major"
    if re.search(r"(?m)^feat(?:\([^)\n]+\))?:", messages):
        return "minor"
    return "patch"


def changelog_entries(repository: Path) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {
        "Breaking": [],
        "Added": [],
        "Changed": [],
        "Fixed": [],
        "Documentation": [],
        "Tests": [],
        "Other": [],
    }
    try:
        tags = subprocess.run(
            ["git", "tag", "--merged", "HEAD", "--sort=-v:refname"],
            cwd=repository,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.splitlines()
        latest_tag = next(
            (
                tag
                for tag in tags
                if SEMVER_PATTERN.fullmatch(tag.removeprefix("v"))
            ),
            None,
        )
        range_spec = f"{latest_tag}..HEAD" if latest_tag else "HEAD"
        output = subprocess.run(
            ["git", "log", "--format=%h%x1f%s", range_spec],
            cwd=repository,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        for line in output.splitlines():
            if not line:
                continue
            parts = line.split("\x1f", 1)
            commit_hash = parts[0]
            subject = parts[1] if len(parts) == 2 else line
            if re.search(r"!:", subject) or "BREAKING CHANGE" in subject:
                section = "Breaking"
            elif subject.startswith("feat"):
                section = "Added"
            elif subject.startswith("fix"):
                section = "Fixed"
            elif subject.startswith("docs"):
                section = "Documentation"
            elif subject.startswith("test"):
                section = "Tests"
            elif subject.startswith(("refactor", "perf", "chore")):
                section = "Changed"
            else:
                section = "Other"
            sections[section].append(f"{subject} ({commit_hash})")
    except (OSError, subprocess.CalledProcessError):
        pass

    try:
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=repository,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.splitlines()
        for line in status:
            path = line[3:].strip()
            if path and not path.endswith("CHANGELOG.md"):
                sections["Other"].append(f"Uncommitted change: {path}")
    except (OSError, subprocess.CalledProcessError):
        pass

    return {name: entries for name, entries in sections.items() if entries}


def write_changelog(repository: Path, version: str) -> Path:
    """Prepend a versioned changelog entry generated from local repository state."""
    path = repository / "CHANGELOG.md"
    header = f"## [{version}] - {date.today().isoformat()}"
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    if header in existing:
        return path

    entries = changelog_entries(repository)
    if not entries:
        entries["Other"] = ["No recorded changes."]

    lines = ["# Changelog", "", header]
    for section, section_entries in entries.items():
        lines.extend(["", f"### {section}", *[f"- {entry}" for entry in section_entries]])
    if existing:
        existing_lines = existing.splitlines()
        if existing_lines and existing_lines[0] == "# Changelog":
            existing_lines = existing_lines[2:]
        lines.extend(["", *existing_lines])
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="bump_versions",
        description=(
            "Bump W.A.L.T.E.R. and O.S.C.A.R. independently, "
            "updating versions and changelogs."
        ),
        epilog=(
            "Examples:\n"
            "  python3 scripts/bump_versions.py --walter-bump patch\n"
            "  python3 scripts/bump_versions.py --bump minor\n"
            "  python3 scripts/bump_versions.py --walter-set 0.3.0 --oscar-set 0.2.0\n"
            "  python3 scripts/bump_versions.py --from-changes"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--walter-root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        metavar="PATH",
        help="Root directory of the W.A.L.T.E.R. repository",
    )
    parser.add_argument(
        "--oscar-root",
        type=Path,
        default=None,
        metavar="PATH",
        help="Root directory of the O.S.C.A.R. repository (default: sibling oscar-cad-vision)",
    )
    parser.add_argument(
        "--walter-bump",
        choices=("major", "minor", "patch"),
        help="Semantic-version bump type for W.A.L.T.E.R. (default: patch)",
    )
    parser.add_argument(
        "--oscar-bump",
        choices=("major", "minor", "patch"),
        help="Semantic-version bump type for O.S.C.A.R. (default: patch)",
    )
    parser.add_argument(
        "--bump",
        choices=("major", "minor", "patch"),
        help="Deprecated alias that applies the same bump type to both repositories",
    )
    parser.add_argument(
        "--walter-set",
        metavar="VERSION",
        help="Set an exact W.A.L.T.E.R. semantic version",
    )
    parser.add_argument(
        "--oscar-set",
        metavar="VERSION",
        help="Set an exact O.S.C.A.R. semantic version",
    )
    parser.add_argument(
        "--set",
        dest="explicit_version",
        metavar="VERSION",
        help="Set the same exact semantic version in both repositories",
    )
    parser.add_argument(
        "--from-changes",
        action="store_true",
        help="Derive each repository bump from its local Conventional Commits",
    )
    arguments = parser.parse_args()

    walter_root = arguments.walter_root.resolve()
    oscar_root = (
        arguments.oscar_root.resolve()
        if arguments.oscar_root is not None
        else (walter_root.parent / "oscar-cad-vision").resolve()
    )

    try:
        if not (oscar_root / "pyproject.toml").is_file():
            raise RuntimeError(f"O.S.C.A.R. repository not found: {oscar_root}")

        walter_old = project_version(walter_root)
        oscar_old = project_version(oscar_root)
        walter_kind = (
            bump_kind_from_changes(walter_root)
            if arguments.from_changes
            else arguments.walter_bump or arguments.bump or "patch"
        )
        oscar_kind = (
            bump_kind_from_changes(oscar_root)
            if arguments.from_changes
            else arguments.oscar_bump or arguments.bump or "patch"
        )
        walter_new = (
            arguments.walter_set
            or arguments.explicit_version
            or bump_semver(walter_old, walter_kind)
        )
        oscar_new = (
            arguments.oscar_set
            or arguments.explicit_version
            or bump_semver(oscar_old, oscar_kind)
        )
        if not SEMVER_PATTERN.fullmatch(walter_new):
            raise ValueError(f"Invalid W.A.L.T.E.R. semantic version: {walter_new}")
        if not SEMVER_PATTERN.fullmatch(oscar_new):
            raise ValueError(f"Invalid O.S.C.A.R. semantic version: {oscar_new}")

        changed = bump_project(walter_root, walter_old, walter_new)
        changed.extend(bump_project(oscar_root, oscar_old, oscar_new))

        print(f"W.A.L.T.E.R. {walter_old} -> {walter_new}")
        print(f"O.S.C.A.R.    {oscar_old} -> {oscar_new}")
        for path in dict.fromkeys(changed):
            print(path.relative_to(path.parents[2]) if len(path.parents) >= 3 else path)
        return 0
    except (OSError, KeyError, RuntimeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
