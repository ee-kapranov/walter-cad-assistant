#!/usr/bin/env sh
set -eu

repo_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$repo_root"

pytest_bin=${PYTEST_BIN:-"$repo_root/.venv/bin/pytest"}
ruff_bin=${RUFF_BIN:-"$repo_root/.venv/bin/ruff"}
freecad_appimage=${FREECAD_APPIMAGE:-${APPIMAGE:-}}
if [ -z "$freecad_appimage" ]; then
    freecad_appimage=$(command -v FreeCAD 2>/dev/null || command -v freecad 2>/dev/null || true)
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
    if ! timeout "$timeout_seconds" xvfb-run -a \
        "$freecad_appimage" "$repo_root/$test_script" >"$log_file" 2>&1; then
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

require_file "$pytest_bin"
require_file "$ruff_bin"
require_file "$freecad_appimage"
require_command flatpak
require_command timeout
require_command xvfb-run

if [ ! -d "$freecad_test_deps" ]; then
    printf 'Missing FreeCAD test dependencies: %s\n' "$freecad_test_deps" >&2
    exit 1
fi

printf '\n==> Pure Python unit tests\n'
"$pytest_bin" -q tests/unit/

printf '\n==> Ruff\n'
"$ruff_bin" check walter_bridge walter_mcp walter_tools tests scripts

printf '\n==> ADR append-only contract\n'
python3 scripts/check_adr_append_only.py

printf '\n==> CLI and release smoke checks\n'
python3 -m walter_mcp --help >/dev/null
python3 -m walter_mcp configure claude-code --port 43871 >/dev/null

printf '\n==> Staged ADR local hook\n'
if [ -x .githooks/pre-commit ]; then
    .githooks/pre-commit
fi

printf '\n==> Headless FreeCAD tests\n'
printf '%s\n' \
    "import sys; sys.path[:0] = [r'$repo_root', r'$freecad_test_deps']" \
    "import pytest; raise SystemExit(pytest.main(['-q', 'tests/headless/', 'walter_tools/tests/']))" \
    | flatpak run --filesystem=host --command=/app/bin/FreeCADCmd \
        "$freecad_flatpak_id" -c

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
