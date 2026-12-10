#!/usr/bin/env sh
set -eu

release_tag=${WALTER_RELEASE_TAG:-"v0.1.0"}
bundle_url=${WALTER_BUNDLE_URL:-"https://github.com/ee-kapranov/walter-cad-assistant/releases/download/$release_tag/walter-cad-assistant-bundle.zip"}
bundle_sha256=${WALTER_BUNDLE_SHA256:-}
bundle_source=${1:-}
temp_dir=

cleanup() {
    if [ -n "$temp_dir" ] && [ -d "$temp_dir" ]; then
        rm -rf "$temp_dir"
    fi
}
trap cleanup EXIT HUP INT TERM

require_command() {
    if ! command -v "$1" >/dev/null 2>&1; then
        printf 'ERROR: Required command is unavailable: %s\n' "$1" >&2
        exit 1
    fi
}

find_bundle_root() {
    root=$1
    if [ -f "$root/pyproject.toml" ] && [ -d "$root/walter_bridge" ]; then
        printf '%s\n' "$root"
        return 0
    fi
    candidate=$(find "$root" -mindepth 1 -maxdepth 3 -type f -name pyproject.toml \
        -exec dirname {} \; 2>/dev/null | head -n 1)
    if [ -n "$candidate" ] && [ -d "$candidate/walter_bridge" ]; then
        printf '%s\n' "$candidate"
        return 0
    fi
    return 1
}

if [ -n "$bundle_source" ]; then
    if [ ! -d "$bundle_source" ]; then
        printf 'ERROR: Bundle source is not a directory: %s\n' "$bundle_source" >&2
        exit 1
    fi
    bundle_root=$(find_bundle_root "$bundle_source") || {
        printf 'ERROR: No unpacked W.A.L.T.E.R. bundle found in %s\n' "$bundle_source" >&2
        exit 1
    }
else
    case "$release_tag/$bundle_url" in
        *"/releases/latest/"*)
            printf 'ERROR: Mutable /releases/latest/ bundle URLs are not allowed.\n' >&2
            exit 1
            ;;
    esac
    case "$bundle_sha256" in
        *[!0-9A-Fa-f]*|'')
            printf 'ERROR: WALTER_BUNDLE_SHA256 must be the expected 64-hex SHA-256.\n' >&2
            exit 1
            ;;
    esac
    if [ "${#bundle_sha256}" -ne 64 ]; then
        printf 'ERROR: WALTER_BUNDLE_SHA256 must contain exactly 64 hex characters.\n' >&2
        exit 1
    fi
    require_command curl
    require_command unzip
    if command -v sha256sum >/dev/null 2>&1; then
        checksum_command=sha256sum
    elif command -v shasum >/dev/null 2>&1; then
        checksum_command=shasum
    else
        printf 'ERROR: sha256sum or shasum is required to verify the bundle.\n' >&2
        exit 1
    fi
    temp_dir=$(mktemp -d)
    archive="$temp_dir/walter-cad-assistant-bundle.zip"
    printf '==> Downloading W.A.L.T.E.R. bundle\n'
    curl --proto '=https' --tlsv1.2 --fail --location --silent --show-error \
        "$bundle_url" --output "$archive"
    if [ "$checksum_command" = sha256sum ]; then
        actual_sha256=$(sha256sum "$archive" | cut -d ' ' -f 1)
    else
        actual_sha256=$(shasum -a 256 "$archive" | cut -d ' ' -f 1)
    fi
    normalized_sha256=$(printf '%s' "$bundle_sha256" | tr 'A-F' 'a-f')
    if [ "$actual_sha256" != "$normalized_sha256" ]; then
        printf 'ERROR: Bundle SHA-256 mismatch.\nExpected: %s\nActual:   %s\n' \
            "$bundle_sha256" "$actual_sha256" >&2
        exit 1
    fi
    unzip -q "$archive" -d "$temp_dir/unpacked"
    bundle_root=$(find_bundle_root "$temp_dir/unpacked") || {
        printf 'ERROR: The downloaded archive is not a W.A.L.T.E.R. bundle.\n' >&2
        exit 1
    }
fi

data_home=${XDG_DATA_HOME:-"$HOME/.local/share"}
config_home=${XDG_CONFIG_HOME:-"$HOME/.config"}
install_root="$data_home/walter-cad-assistant"
freecad_flavor=system

if [ "${WALTER_FREECAD_FLAVOR:-}" = flatpak ] || {
    command -v flatpak >/dev/null 2>&1 &&
        flatpak info org.freecad.FreeCAD >/dev/null 2>&1;
}; then
    freecad_flavor=flatpak
    addon_target="$HOME/.var/app/org.freecad.FreeCAD/data/FreeCAD/Mod/WalterBridge"
else
    addon_target="$HOME/.local/share/FreeCAD/Mod/WalterBridge"
    if printf '%s' "${APPIMAGE:-}" | grep -q '[^[:space:]]'; then
        freecad_flavor=appimage
    fi
fi

printf '==> Installing W.A.L.T.E.R. for FreeCAD %s\n' "$freecad_flavor"
mkdir -p "$install_root" "$(dirname "$addon_target")" "$config_home/walter-cad"
rm -rf "$install_root"
mkdir -p "$install_root"
cp -a "$bundle_root/." "$install_root/"
rm -rf "$install_root/.git" "$install_root/.venv" \
    "$install_root/.pytest_cache" "$install_root/.ruff_cache"

if command -v uv >/dev/null 2>&1; then
    printf '==> Creating walter-mcp environment with uv\n'
    uv sync --frozen --project "$install_root"
else
    printf 'ERROR: uv is required for frozen, lock-verified dependency installation.\n' >&2
    exit 1
fi

rm -rf "$addon_target"
cp -a "$install_root/walter_bridge" "$addon_target"

WALTER_INSTALL_ROOT=$install_root \
WALTER_CONFIG_PATH="$config_home/walter-cad/config.json" \
python3 - <<'PY'
import json
import os
from pathlib import Path

install_root = Path(os.environ["WALTER_INSTALL_ROOT"])
config_path = Path(os.environ["WALTER_CONFIG_PATH"])
config_path.write_text(
    json.dumps(
        {
            "workspace_path": str(install_root),
            "mcp_command": str(install_root / ".venv" / "bin" / "walter-mcp"),
        },
        indent=2,
    )
    + "\n",
    encoding="utf-8",
)
PY

printf 'OK: WalterBridge installed at %s\n' "$addon_target"
printf 'OK: walter-mcp installed at %s\n' "$install_root/.venv/bin/walter-mcp"
printf 'OK: Restart FreeCAD, then open the W.A.L.T.E.R. workbench.\n'
