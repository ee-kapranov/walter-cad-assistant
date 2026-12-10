from __future__ import annotations

import hashlib
import importlib.util
import os
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/install_addon.py"
LINUX_INSTALLER = ROOT / "scripts/installers/install-walter-linux.sh"
WINDOWS_INSTALLER = ROOT / "scripts/installers/install-walter-windows.ps1"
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


def _release_archive(tmp_path: Path) -> Path:
    archive = tmp_path / "bundle.zip"
    with zipfile.ZipFile(archive, "w") as stream:
        stream.writestr("walter-cad-assistant/pyproject.toml", "[project]\n")
        stream.writestr("walter-cad-assistant/walter_bridge/__init__.py", "")
        stream.writestr("walter-cad-assistant/uv.lock", "version = 1\n")
    return archive


def _installer_environment(
    tmp_path: Path,
    archive: Path,
    *,
    checksum: str,
) -> dict[str, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "curl").write_text(
        "#!/bin/sh\n"
        'while [ "$#" -gt 0 ]; do\n'
        '  if [ "$1" = "--output" ]; then\n'
        '    cp "$WALTER_TEST_ARCHIVE" "$2"\n'
        '    exit 0\n'
        "  fi\n"
        "  shift\n"
        "done\n"
        "exit 2\n",
        encoding="utf-8",
    )
    (bin_dir / "uv").write_text(
        '#!/bin/sh\nprintf "%s\\n" "$@" >"$WALTER_TEST_UV_LOG"\n',
        encoding="utf-8",
    )
    for command in ("curl", "uv"):
        (bin_dir / command).chmod(0o755)
    environment = os.environ.copy()
    environment.update(
        {
            "PATH": f"{bin_dir}:{environment['PATH']}",
            "HOME": str(tmp_path / "home"),
            "WALTER_BUNDLE_URL": "https://release.example.test/walter-bundle.zip",
            "WALTER_BUNDLE_SHA256": checksum,
            "WALTER_TEST_ARCHIVE": str(archive),
            "WALTER_TEST_UV_LOG": str(tmp_path / "uv.log"),
        }
    )
    return environment


def test_linux_installer_rejects_checksum_mismatch_before_install(
    tmp_path: Path,
) -> None:
    archive = _release_archive(tmp_path)
    environment = _installer_environment(
        tmp_path,
        archive,
        checksum="0" * 64,
    )

    completed = subprocess.run(
        ["sh", str(LINUX_INSTALLER)],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )

    assert completed.returncode != 0
    assert "SHA-256 mismatch" in completed.stderr
    assert not (tmp_path / "home/.local/share/walter-cad-assistant").exists()
    assert not (tmp_path / "uv.log").exists()


def test_linux_installer_verifies_bundle_and_uses_frozen_lock(
    tmp_path: Path,
) -> None:
    archive = _release_archive(tmp_path)
    checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
    environment = _installer_environment(
        tmp_path,
        archive,
        checksum=checksum,
    )

    completed = subprocess.run(
        ["sh", str(LINUX_INSTALLER)],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )

    assert completed.returncode == 0, completed.stderr
    assert (tmp_path / "uv.log").read_text(encoding="utf-8").splitlines() == [
        "sync",
        "--frozen",
        "--project",
        str(tmp_path / "home/.local/share/walter-cad-assistant"),
    ]


def test_windows_installer_requires_checksum_and_frozen_dependencies() -> None:
    source = WINDOWS_INSTALLER.read_text(encoding="utf-8")

    assert 'releases/latest/download' not in source
    assert "Get-FileHash" in source
    assert '"--frozen"' in source
    assert "pip" not in source
