#!/usr/bin/env sh
set -eu

repo_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$repo_root"

summary=0
if [ "${1:-}" = "--summary" ]; then
    summary=1
fi

step() {
    label=$1
    shift
    if [ "$summary" -eq 0 ]; then
        printf '\n==> %s\n' "$label"
        "$@"
        return
    fi
    step_log=$(mktemp)
    if "$@" >"$step_log" 2>&1; then
        printf 'PASS  %s\n' "$label"
        rm -f "$step_log"
    else
        printf 'FAIL  %s\n' "$label"
        tail -n 40 "$step_log"
        rm -f "$step_log"
        exit 1
    fi
}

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

run_unit_tests() {
    if [ "$summary" -eq 1 ]; then
        uv run pytest tests/unit/ -q --tb=line
    else
        uv run pytest tests/unit/ -q
    fi
}

run_cli_smoke() {
    uv run python -m walter_mcp --help >/dev/null &&
        uv run python -m walter_mcp configure claude-code --port 43871 >/dev/null
}

run_pre_commit_hook() {
    if [ -x .githooks/pre-commit ]; then
        .githooks/pre-commit
    fi
}

run_headless() {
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
}

run_gui() {
    timeout_seconds=$1
    test_script=$2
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

step "Pure Python unit tests" run_unit_tests
step "Ruff" uv run ruff check walter_bridge walter_mcp walter_tools knowledge tests scripts
step "ADR append-only contract" python3 scripts/check_adr_append_only.py
step "Codemap" python3 scripts/gen_codemap.py
step "CLI and release smoke checks" run_cli_smoke
step "Staged ADR local hook" run_pre_commit_hook
step "Headless FreeCAD tests" run_headless

step "GUI tests/gui/run_phase1_live_smoke.py" run_gui 180 tests/gui/run_phase1_live_smoke.py
step "GUI tests/gui/run_phase5_launch_smoke.py" run_gui 180 tests/gui/run_phase5_launch_smoke.py
step "GUI tests/gui/run_phase5_native_stability_smoke.py" run_gui 180 tests/gui/run_phase5_native_stability_smoke.py
step "GUI tests/gui/run_phase2_modeling_smoke.py" run_gui 180 tests/gui/run_phase2_modeling_smoke.py
step "GUI tests/gui/run_phase3_export_smoke.py" run_gui 180 tests/gui/run_phase3_export_smoke.py
step "GUI tests/gui/run_phase3_dfm_smoke.py" run_gui 180 tests/gui/run_phase3_dfm_smoke.py
step "GUI tests/gui/run_phase3_fem_smoke.py" run_gui 180 tests/gui/run_phase3_fem_smoke.py
step "GUI tests/gui/run_phase3_documentation_smoke.py" run_gui 180 tests/gui/run_phase3_documentation_smoke.py
step "GUI tests/gui/run_phase4_promotion_smoke.py" run_gui 180 tests/gui/run_phase4_promotion_smoke.py
step "GUI tests/gui/run_e2e1_collaborative_bracket_smoke.py" run_gui 180 tests/gui/run_e2e1_collaborative_bracket_smoke.py
step "GUI tests/gui/run_e2e2_assembly_dfm_smoke.py" run_gui 180 tests/gui/run_e2e2_assembly_dfm_smoke.py
step "GUI tests/gui/run_e2e3_structural_reinforcement_smoke.py" run_gui 300 tests/gui/run_e2e3_structural_reinforcement_smoke.py
step "GUI tests/gui/run_e2e4_tool_promotion_smoke.py" run_gui 180 tests/gui/run_e2e4_tool_promotion_smoke.py

printf '\nLocal W.A.L.T.E.R. verification passed.\n'
