#!/usr/bin/env sh
set -eu

repo_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$repo_root"

pytest_bin=${PYTEST_BIN:-"$repo_root/.venv/bin/pytest"}
ruff_bin=${RUFF_BIN:-"$repo_root/.venv/bin/ruff"}
freecad_appimage=${FREECAD_APPIMAGE:-${APPIMAGE:-}}
if [ -z "$freecad_appimage" ]; then
    freecad_appimage=$(
        command -v FreeCAD 2>/dev/null ||
        command -v freecad 2>/dev/null ||
        find "$HOME/Apps/FreeCAD" -maxdepth 1 -type f \
            -perm -u+x -name 'FreeCAD*.AppImage' 2>/dev/null |
            sort -V |
            tail -n 1 ||
        true
    )
fi
freecad_headless=${FREECADCMD:-}
if [ -z "$freecad_headless" ]; then
    freecad_headless=$(
        command -v freecadcmd 2>/dev/null ||
        command -v FreeCADCmd 2>/dev/null ||
        true
    )
fi
freecad_flatpak_id=${FREECAD_FLATPAK_ID:-org.freecad.FreeCAD}
freecad_test_deps=${FREECAD_TEST_DEPS:-"$repo_root/.freecad-test-deps"}

require_file() {
    if [ ! -x "$1" ]; then
        printf 'Missing required executable: %s\n' "$1" >&2
        exit 1
    fi
}

require_command() {
    if ! command -v "$1" >/dev/null 2>&1; then
        printf 'Missing required command: %s\n' "$1" >&2
        exit 1
    fi
}

run_gui() {
    timeout_seconds=$1
    test_script=$2
    printf '\n==> %s\n' "$test_script"
    log_file=$(mktemp)
    if [ -n "$freecad_appimage" ]; then
        runner_command="native"
    else
        runner_command="flatpak"
    fi
    if [ "$runner_command" = "native" ]; then
        if ! timeout "$timeout_seconds" xvfb-run -a \
            "$freecad_appimage" "$repo_root/$test_script" >"$log_file" 2>&1; then
            cat "$log_file"
            rm -f "$log_file"
            return 1
        fi
    else
        cat >"$log_file" <<'EOF'
GUI smoke tests require a native FreeCAD/AppImage. Set FREECAD_APPIMAGE to a
FreeCAD 1.0+ executable; Flatpak `FreeCAD -c` runs in console mode without
FreeCADGui.ActiveDocument and is not a valid GUI test runner.
EOF
        cat "$log_file"
        rm -f "$log_file"
        return 1
    fi
    cat "$log_file"
    if grep -Eq '^During initialization the error|^  "error":' "$log_file"; then
        rm -f "$log_file"
        printf 'GUI smoke test reported an error: %s\n' "$test_script" >&2
        return 1
    fi
    rm -f "$log_file"
}

require_command timeout
require_command xvfb-run
require_command uv

if [ -z "$freecad_headless" ] && [ -z "$freecad_appimage" ]; then
    require_command flatpak
    if ! flatpak info "$freecad_flatpak_id" >/dev/null 2>&1; then
        printf 'Missing native FreeCAD/AppImage and Flatpak %s\n' \
            "$freecad_flatpak_id" >&2
        exit 1
    fi
fi

if [ ! -d "$freecad_test_deps" ]; then
    printf 'Missing FreeCAD test dependencies: %s\n' "$freecad_test_deps" >&2
    exit 1
fi

printf '\n==> Pure Python unit tests\n'
uv run pytest tests/unit/ -q

printf '\n==> Ruff\n'
uv run ruff check walter_bridge walter_mcp walter_swarm walter_tools tests scripts

printf '\n==> ADR append-only contract\n'
python3 scripts/check_adr_append_only.py

printf '\n==> CLI and release smoke checks\n'
uv run python -m walter_mcp --help >/dev/null
uv run python -m walter_mcp configure claude-code --port 43871 >/dev/null
uv run python -m walter_swarm.cli doctor >/dev/null

printf '\n==> Staged ADR local hook\n'
if [ -x .githooks/pre-commit ]; then
    .githooks/pre-commit
fi

printf '\n==> Headless FreeCAD tests\n'
headless_code=$(printf '%s\n' \
    "import sys; sys.path[:0] = [r'$repo_root', r'$freecad_test_deps']" \
    "import pytest; raise SystemExit(pytest.main(['-q', 'tests/headless/', 'walter_tools/tests/']))")
if [ -n "$freecad_headless" ]; then
    printf '%s\n' "$headless_code" | "$freecad_headless" -c
elif [ -n "$freecad_appimage" ]; then
    printf '%s\n' "$headless_code" | "$freecad_appimage" -c
else
    printf '%s\n' "$headless_code" |
        flatpak run --filesystem=host --command=freecadcmd \
            "$freecad_flatpak_id" -c
fi

run_gui 180 tests/gui/run_phase1_live_smoke.py
run_gui 180 tests/gui/run_phase5_launch_smoke.py
run_gui 180 tests/gui/run_phase5_native_stability_smoke.py
run_gui 180 tests/gui/run_phase2_modeling_smoke.py
run_gui 180 tests/gui/run_phase3_export_smoke.py
run_gui 180 tests/gui/run_phase3_dfm_smoke.py
run_gui 180 tests/gui/run_phase3_fem_smoke.py
run_gui 180 tests/gui/run_phase3_documentation_smoke.py
run_gui 180 tests/gui/run_phase4_promotion_smoke.py
run_gui 180 tests/gui/run_e2e1_collaborative_bracket_smoke.py
run_gui 180 tests/gui/run_e2e2_assembly_dfm_smoke.py
run_gui 300 tests/gui/run_e2e3_structural_reinforcement_smoke.py
run_gui 180 tests/gui/run_e2e4_tool_promotion_smoke.py

printf '\nLocal W.A.L.T.E.R. verification passed.\n'
