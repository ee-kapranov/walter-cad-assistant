#!/usr/bin/env python3
"""Install W.A.L.T.E.R. into detected FreeCAD user addon directories."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

ADDON_NAME = "WalterBridge"
ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "walter_bridge"


def addon_targets(
    home: Path,
    *,
    appdata: Path | None = None,
) -> dict[str, Path]:
    appdata_root = appdata or Path(
        os.environ.get("APPDATA", home / "AppData" / "Roaming")
    )
    roots = (
        ("appimage", home / ".local/share/FreeCAD/v1-1/Mod"),
        ("freecad-26-3", home / ".local/share/FreeCAD/v26-3/Mod"),
        ("appimage-legacy", home / ".local/share/FreeCAD/Mod"),
        ("system", home / ".local/share/FreeCAD/Mod"),
        ("flatpak", home / ".var/app/org.freecad.FreeCAD/data/FreeCAD/v1-1/Mod"),
        ("flatpak-26-3", home / ".var/app/org.freecad.FreeCAD/data/FreeCAD/v26-3/Mod"),
        (
            "flatpak-legacy",
            home / ".var/app/org.freecad.FreeCAD/data/FreeCAD/Mod",
        ),
        ("windows", appdata_root / "FreeCAD" / "Mod"),
    )
    return {name: root / ADDON_NAME for name, root in roots}


def _selected_targets(
    targets: dict[str, Path],
    target: str,
) -> dict[str, Path]:
    if target == "all":
        return targets
    if target == "auto":
        if sys.platform == "win32":
            return {"windows": targets["windows"]}
        return {
            name: targets[name]
            for name in ("appimage", "freecad-26-3", "flatpak", "flatpak-26-3")
        }
    if target in targets:
        return {target: targets[target]}
    return {}


def _describe(path: Path) -> str:
    if path.is_symlink():
        destination = path.resolve(strict=False)
        state = "ok" if destination == SOURCE.resolve() else "wrong-target"
        return f"{path} -> {destination} [{state}]"
    if _is_managed_copy(path):
        return f"{path} [ok-managed-copy]"
    if path.exists():
        return f"{path} [exists-not-symlink]"
    return f"{path} [missing]"


def _is_managed_copy(path: Path) -> bool:
    marker = path / ".walter-install.json"
    if not marker.is_file():
        return False
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return data.get("addon") == ADDON_NAME


def status(home: Path, target: str) -> bool:
    selected = _selected_targets(addon_targets(home), target)
    valid = False
    for name, path in selected.items():
        print(f"{name}: {_describe(path)}")
        valid = valid or (
            path.is_symlink() and path.resolve(strict=False) == SOURCE.resolve()
        ) or _is_managed_copy(path)
    return valid


def install(home: Path, target: str, *, force: bool) -> None:
    selected = _selected_targets(addon_targets(home), target)
    for name, path in selected.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink() and path.resolve(strict=False) == SOURCE.resolve():
            print(f"{name}: already installed: {path}")
            continue
        if _is_managed_copy(path):
            print(f"{name}: already installed: {path}")
            continue
        if path.exists() or path.is_symlink():
            if not force:
                raise RuntimeError(
                    f"{path} already exists and is not the expected symlink; use --force"
                )
            if path.is_dir() and not path.is_symlink() and sys.platform != "win32":
                raise RuntimeError(f"Refusing to replace directory with --force: {path}")
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
        if sys.platform == "win32":
            shutil.copytree(SOURCE, path)
            marker = {
                "addon": ADDON_NAME,
                "source": str(SOURCE),
                "install_mode": "copy",
            }
            (path / ".walter-install.json").write_text(
                json.dumps(marker, indent=2) + "\n",
                encoding="utf-8",
            )
            print(f"{name}: installed copy {path}")
        else:
            path.symlink_to(SOURCE, target_is_directory=True)
            print(f"{name}: installed {path} -> {SOURCE}")


def uninstall(home: Path, target: str) -> None:
    for name, path in _selected_targets(addon_targets(home), target).items():
        if path.is_symlink() and path.resolve(strict=False) == SOURCE.resolve():
            path.unlink()
            print(f"{name}: removed {path}")
        elif _is_managed_copy(path):
            shutil.rmtree(path)
            print(f"{name}: removed {path}")
        elif path.exists() or path.is_symlink():
            print(f"{name}: left unrelated path untouched: {path}")
        else:
            print(f"{name}: not installed: {path}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="install-addon",
        description=__doc__,
        epilog=(
            "Examples:\n"
            "  python3 scripts/install_addon.py --status\n"
            "  python3 scripts/install_addon.py --target auto\n"
            "  python3 scripts/install_addon.py --target all --force\n"
            "  python3 scripts/install_addon.py --uninstall --target auto"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--status",
        action="store_true",
        help="Inspect managed addon links and print their installation state",
    )
    action.add_argument(
        "--uninstall",
        action="store_true",
        help="Remove managed W.A.L.T.E.R. addon links or copies",
    )
    parser.add_argument(
        "--target",
        choices=(
            "auto",
            "all",
            "appimage",
            "freecad-26-3",
            "appimage-legacy",
            "flatpak",
            "flatpak-26-3",
            "flatpak-legacy",
            "system",
            "windows",
        ),
        default="auto",
        metavar="LOCATION",
        help="FreeCAD addon location to inspect or modify (default: auto)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Replace an existing unrelated file or symlink during installation",
    )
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
