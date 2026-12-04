# W.A.L.T.E.R.

## Live bridge and native modeling

The current milestone provides a loopback-only, newline-delimited JSON-RPC 2.0 bridge
inside FreeCAD, a thin MCP proxy, and native PartDesign modeling operations backed
by `App::VarSet`, fully constrained sketches, DatumPlanes, Pads, Pockets,
Revolutions, Patterns, dress-ups, and expression-driven countersunk patterns.
Native Assembly component links and Fixed/Revolute/Cylindrical/Slider joints are
capability-gated. The optional SheetMetal workbench is capability-verified
through its native base-wall, bend, and unfold entry points; missing or
incompatible installations return structured errors without changing the
document. Verified installations support expression-driven native base walls,
bends, and flat-pattern objects. A restricted Python escape hatch covers
one-off gaps without bypassing transactions or revision checks.
Read-only geometry audits validate native world-space shapes, report bounds and
mass properties, and classify pairwise interference with a configurable volume
threshold without changing the document revision. Manufacturing exports publish
verified STEP, 3MF, STL, and face-normal DXF files only after native round-trip
validation, without changing source geometry, revision, camera, or Undo history.
Native FDM audits now report planar minimum-wall and downward-overhang violations,
reuse thresholded interference findings, and can add exact `FaceN` selections to
the live FreeCAD viewport without opening a document transaction.
SheetMetal audits validate native bend radius, K-factor, and bend-to-feature
clearance. CNC audits add conservative Z-axis internal-corner radius checks for
sharp concave edges and partial cylindrical fillets, plus pocket-floor tool
reach and top-down obstruction screening, with exact `EdgeN`/`FaceN`
highlighting. Named fixtures can be screened against explicit global-Z cutter
and holder swept cylinders. Engineer-supplied straight XY toolpath segments can
also be swept laterally at detected pocket floors against the workpiece and
fixtures. CAM path inference, tapered tools, arbitrary tool orientation,
undercuts, stock allowance, and multi-setup planning remain outside scope.
Native static and modal FEM analyses now use Gmsh and CalculiX through one
undoable transaction, with bounded solver processes, geometry preflight,
structured engineering metrics, and optional streamed stress heatmaps.
Native documentation now publishes deterministic semantic snapshots and creates
linked three-view TechDraw pages with overall dimensions in the live document.
The local `walter_tools/` registry now exposes schema-validated, AST-checked
native tools through search and atomic execution. Its stable library covers bolt
patterns, wall thickness, assembly clearance, enclosure lip/groove, verified DXF
export, and a promoted VarSet-driven cantilever snap-fit; untested candidates
require source-hash-bound promotion evidence before fresh sessions can discover
and reuse them.
Viewport capture supports standard and optional world-space section views while
restoring the exact camera and refusing to replace an engineer-owned active clip
plane.
The five W.A.L.T.E.R. skills use a machine-checked Phase 5 routing contract with
15 representative prompts, exclusive ownership boundaries, synchronized
frontmatter descriptions, and verified export ownership in the analysis/DFM
workflow.
Read the binding architecture and acceptance specifications in [AGENTS.md](AGENTS.md) and
[docs/PLAN.md](docs/PLAN.md) before changing it.

### Development checks

```bash
uv sync --extra dev
scripts/verify_local.sh
```

The local verification command runs unit tests, lint, ADR immutability, all
headless FreeCAD and `walter_tools` tests, every phase smoke harness, and the
four end-to-end GUI benchmarks. It uses the local Flatpak/AppImage
installations under Xvfb and does not invoke or require GitHub Actions.

The installed Flatpak FreeCAD does not embed pytest. Provision ignored pure-Python
test dependencies and run native headless tests with:

```bash
uv pip install --target .freecad-test-deps --python 3.13 'pytest>=8,<10'
printf '%s\n' \
  "import sys; sys.path[:0] = [r'$PWD', r'$PWD/.freecad-test-deps']" \
  "import pytest; raise SystemExit(pytest.main(['-q', 'tests/headless/', 'walter_tools/tests/']))" \
  | flatpak run --filesystem=host --command=/app/bin/FreeCADCmd org.freecad.FreeCAD -c
```

For the automated live-GUI smoke test, the installed AppImage is run under a
virtual display:

```bash
timeout 180 xvfb-run -a \
  /home/al4evec/Apps/FreeCAD_1.1.1-Linux-x86_64-py311.AppImage \
  "$PWD/tests/gui/run_phase1_live_smoke.py"

timeout 180 xvfb-run -a \
  /home/al4evec/Apps/FreeCAD_1.1.1-Linux-x86_64-py311.AppImage \
  "$PWD/tests/gui/run_phase2_modeling_smoke.py"

timeout 180 xvfb-run -a \
  /home/al4evec/Apps/FreeCAD_1.1.1-Linux-x86_64-py311.AppImage \
  "$PWD/tests/gui/run_phase3_export_smoke.py"

timeout 180 xvfb-run -a \
  /home/al4evec/Apps/FreeCAD_1.1.1-Linux-x86_64-py311.AppImage \
  "$PWD/tests/gui/run_phase3_dfm_smoke.py"

timeout 180 xvfb-run -a \
  /home/al4evec/Apps/FreeCAD_1.1.1-Linux-x86_64-py311.AppImage \
  "$PWD/tests/gui/run_phase3_fem_smoke.py"

timeout 180 xvfb-run -a \
  /home/al4evec/Apps/FreeCAD_1.1.1-Linux-x86_64-py311.AppImage \
  "$PWD/tests/gui/run_phase3_documentation_smoke.py"

timeout 180 xvfb-run -a \
  /home/al4evec/Apps/FreeCAD_1.1.1-Linux-x86_64-py311.AppImage \
  "$PWD/tests/gui/run_phase4_promotion_smoke.py"

timeout 180 xvfb-run -a \
  /home/al4evec/Apps/FreeCAD_1.1.1-Linux-x86_64-py311.AppImage \
  "$PWD/tests/gui/run_e2e1_collaborative_bracket_smoke.py"

timeout 180 xvfb-run -a \
  /home/al4evec/Apps/FreeCAD_1.1.1-Linux-x86_64-py311.AppImage \
  "$PWD/tests/gui/run_e2e2_assembly_dfm_smoke.py"

timeout 300 xvfb-run -a \
  /home/al4evec/Apps/FreeCAD_1.1.1-Linux-x86_64-py311.AppImage \
  "$PWD/tests/gui/run_e2e3_structural_reinforcement_smoke.py"

timeout 180 xvfb-run -a \
  /home/al4evec/Apps/FreeCAD_1.1.1-Linux-x86_64-py311.AppImage \
  "$PWD/tests/gui/run_e2e4_tool_promotion_smoke.py"
```

The Phase 1 harness verifies 50 rapid native mutations, one-step Undo/Redo, modal
edit protection, native selection provenance, section capture, active clip-plane
preservation, and exact camera restoration. The Phase 2 harness verifies
VarSet-driven native modeling, fully constrained
sketches, human co-edit conflict detection, explicit selected-face mapping with a
TNP warning, a four-hole native countersunk pattern, one-step Undo/Redo, Assembly
component links, and all four supported joint types without an implicit solver
pass. It verifies the installed SheetMetal capability result and, when available,
native base-wall, bend, one-step Undo/Redo, and unfold behavior, plus the
read-only geometry audit. The Phase 3 harness verifies atomic verified STEP
publication plus camera, revision, temporary-document, and Undo-stack
preservation through the live loopback bridge. The DFM harness verifies exact
native face highlighting with unchanged camera, visibility, revision, DAG, and
Undo stack.
The FEM harness verifies bundled Gmsh/CalculiX capability, native static
analysis, PNG heatmap capture, exact camera-pose and pre-existing visibility
restoration, and one-step Undo/Redo of the complete analysis transaction.
The documentation harness verifies byte-for-byte deterministic semantic
snapshots, native three-view TechDraw output, linked overall dimensions, source
camera/visibility preservation, and one-step Undo/Redo of the drawing.
The Phase 4 harness verifies that an untested candidate remains undiscoverable,
source-bound promotion exposes it to a fresh session, and atomic native execution
can be undone in one step.
The E2E-1 harness creates a native parametric L-bracket, preserves a human
`Thickness` edit, rejects a stale revision, resolves selected-face provenance, and
adds four fully constrained M4 countersunk holes with a `10 mm` edge margin. It
checks native BOP validity and single-step Undo/Redo.
The E2E-2 harness creates a native three-component Assembly, detects a known
`11.2 mm³` PCB/boss collision and a `0.5 mm` wall, highlights exact wall faces,
corrects both issues through `VarSet` values, re-audits, publishes verified `3MF`,
and checks native Undo/Redo plus camera and visibility preservation.
The E2E-3 harness solves a native servo mounting bracket in static and modal
FEM, maps the fixed and loaded faces by world-space geometry, adds a fully
constrained VarSet-driven gusset, re-solves both studies, and verifies
quantitative stress/deflection improvement, PNG heatmaps, BOP preflight,
camera/visibility preservation, and one-step Undo/Redo.
The E2E-4 harness registers a source-bound native cantilever snap-fit as an
untested candidate, verifies headless-test evidence before promotion, executes
it in Session 1, then proves semantic discovery and fresh-session reuse on a
second enclosure. It checks the editable VarSet bindings, one-solid BOP result,
usage telemetry, and one-step Undo/Redo.
