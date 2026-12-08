from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/install_addon.py"
SPEC = importlib.util.spec_from_file_location("install_addon", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
install_addon = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(install_addon)


def test_addon_targets_cover_appimage_and_flatpak(tmp_path: Path) -> None:
    targets = install_addon.addon_targets(tmp_path)
    assert targets["appimage"].as_posix().endswith(
        ".local/share/FreeCAD/v1-1/Mod/WalterBridge"
    )
    assert targets["flatpak"].as_posix().endswith(
        ".var/app/org.freecad.FreeCAD/data/FreeCAD/v1-1/Mod/WalterBridge"
    )
    assert targets["system"].as_posix().endswith(
        ".local/share/FreeCAD/Mod/WalterBridge"
    )


def test_addon_targets_resolve_windows_appdata(
    tmp_path: Path,
    monkeypatch,
) -> None:
    appdata = tmp_path / "AppData" / "Roaming"
    monkeypatch.setattr(install_addon.sys, "platform", "win32")

    targets = install_addon.addon_targets(tmp_path, appdata=appdata)
    selected = install_addon._selected_targets(targets, "auto")

    assert selected == {
        "windows": appdata / "FreeCAD" / "Mod" / "WalterBridge"
    }


def test_install_status_and_uninstall_round_trip(tmp_path: Path) -> None:
    environment = {"HOME": str(tmp_path)}
    installed = subprocess.run(
        [sys.executable, str(SCRIPT), "--target", "flatpak"],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )
    assert installed.returncode == 0, installed.stderr
    target = (
        tmp_path
        / ".var/app/org.freecad.FreeCAD/data/FreeCAD/v1-1/Mod/WalterBridge"
    )
    assert target.is_symlink()
    assert target.resolve() == ROOT / "walter_bridge"
    status = subprocess.run(
        [sys.executable, str(SCRIPT), "--status", "--target", "flatpak"],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )
    assert status.returncode == 0
    assert "flatpak: " in status.stdout
    removed = subprocess.run(
        [sys.executable, str(SCRIPT), "--uninstall", "--target", "flatpak"],
        check=True,
        capture_output=True,
        text=True,
        env=environment,
    )
    assert "removed" in removed.stdout
    assert not target.exists()
