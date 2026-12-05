#!/usr/bin/env python3
"""Install W.A.L.T.E.R. into detected FreeCAD user addon directories."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

ADDON_NAME = "WalterBridge"
ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "walter_bridge"


def addon_targets(home: Path) -> dict[str, Path]:
    roots = (
        ("appimage", home / ".local/share/FreeCAD/v1-1/Mod"),
        ("appimage-legacy", home / ".local/share/FreeCAD/Mod"),
        ("flatpak", home / ".var/app/org.freecad.FreeCAD/data/FreeCAD/v1-1/Mod"),
        (
            "flatpak-legacy",
            home / ".var/app/org.freecad.FreeCAD/data/FreeCAD/Mod",
        ),
    )
    return {name: root / ADDON_NAME for name, root in roots}


def _selected_targets(
    targets: dict[str, Path],
    target: str,
) -> dict[str, Path]:
    if target == "all":
        return targets
    if target == "auto":
        return {
            name: targets[name]
            for name in ("appimage", "flatpak")
        }
    if target in targets:
        return {target: targets[target]}
    return {}


def _describe(path: Path) -> str:
    if path.is_symlink():
        destination = path.resolve(strict=False)
        state = "ok" if destination == SOURCE.resolve() else "wrong-target"
        return f"{path} -> {destination} [{state}]"
    if path.exists():
        return f"{path} [exists-not-symlink]"
    return f"{path} [missing]"


def status(home: Path, target: str) -> bool:
    selected = _selected_targets(addon_targets(home), target)
    valid = False
    for name, path in selected.items():
        print(f"{name}: {_describe(path)}")
        valid = valid or (path.is_symlink() and path.resolve(strict=False) == SOURCE.resolve())
    return valid


def install(home: Path, target: str, *, force: bool) -> None:
    selected = _selected_targets(addon_targets(home), target)
    for name, path in selected.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink() and path.resolve(strict=False) == SOURCE.resolve():
            print(f"{name}: already installed: {path}")
            continue
        if path.exists() or path.is_symlink():
            if not force:
                raise RuntimeError(
                    f"{path} already exists and is not the expected symlink; use --force"
                )
            if path.is_dir() and not path.is_symlink():
                raise RuntimeError(f"Refusing to replace directory with --force: {path}")
            path.unlink()
        path.symlink_to(SOURCE, target_is_directory=True)
        print(f"{name}: installed {path} -> {SOURCE}")


def uninstall(home: Path, target: str) -> None:
    for name, path in _selected_targets(addon_targets(home), target).items():
        if path.is_symlink() and path.resolve(strict=False) == SOURCE.resolve():
            path.unlink()
            print(f"{name}: removed {path}")
        elif path.exists() or path.is_symlink():
            print(f"{name}: left unrelated path untouched: {path}")
        else:
            print(f"{name}: not installed: {path}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--status", action="store_true", help="inspect addon links")
    action.add_argument("--uninstall", action="store_true", help="remove managed links")
    parser.add_argument(
        "--target",
        choices=(
            "auto",
            "all",
            "appimage",
            "appimage-legacy",
            "flatpak",
            "flatpak-legacy",
        ),
        default="auto",
    )
    parser.add_argument("--force", action="store_true", help="replace an unrelated file/symlink")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not SOURCE.is_dir():
        raise RuntimeError(f"W.A.L.T.E.R. addon source is missing: {SOURCE}")
    home = Path(os.environ.get("HOME", str(Path.home()))).expanduser()
    if args.status:
        return 0 if status(home, args.target) else 1
    if args.uninstall:
        uninstall(home, args.target)
    else:
        install(home, args.target, force=args.force)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
