# Implementation Status and Resume Context

Last updated: 2026-12-04

## Current state

Implemented work reaches native static/modal FEM, verified exports, FDM DFM
with live highlighting, TechDraw documentation, and semantic snapshots.

Completed increments:

- Sprint 1 live loopback JSON-RPC bridge and thin MCP proxy.
- Qt main-thread queue marshaling with atomic FreeCAD transactions.
- Optimistic `state_revision` checks and modal edit protection.
- Compact live DAG inspection, parameter discovery, and selection provenance.
- Native multi-view and world-space section viewport capture with exact
  camera-state and engineer-owned clip-plane preservation.
- Sprint 2 native PartDesign modeling, VarSet expressions, fully constrained
  sketches, TNP-aware supports, patterns, dress-ups, and countersunk holes.
- Capability-gated Assembly component links and supported joint types.
- Capability-verified native SheetMetal base walls, bends, and flat-pattern
  unfolds, including VarSet expressions and structured missing/incompatible
  workbench diagnostics.
- Restricted Python escape hatch with transaction and AST policy protection.
- Read-only world-space geometry and volume-thresholded interference audits.
- Verified STEP, 3MF, STL, and face-normal DXF exports with round-trip checks.
- Initial planar FDM wall-thickness and overhang auditing with live `FaceN`
  highlighting.
- SheetMetal bend-radius, ANSI-normalized K-factor, and cylindrical
  bend-to-feature clearance auditing with exact native face highlighting and
  conservative missing-metadata diagnostics.
- Native static and frequency CalculiX analyses with Gmsh, bounded solver
  processes, structured metrics, heatmap streaming, and one-step Undo/Redo.
- Native TechDraw pages with linked Front/Top/Right projections and overall
  dimensions.
- Deterministic, atomically published semantic `.fcstd.snapshot.json` exports
  containing the live DAG, expressions, parameters, constraints, and bounds.
- A validated `walter_tools/` registry with hot-reloaded modules, AST policy,
  schema checks, usage telemetry with failed-transaction rollback, auditable
  untested-candidate registration, source-hash-bound promotion evidence, five
  stable seed tools, and a promoted native cantilever snap-fit tool.
- A machine-checked Phase 5 routing contract for the five skills, including 15
  prompt cases, exact skill subsets, exclusive ownership boundaries,
  synchronized frontmatter descriptions, and zero-legacy verification.
- A single verified-manufacturing-export owner in the `walter-analysis-dfm`
  skill, with explicit delegation from QA.
- Safe native structural insertion before trailing Fillet, Chamfer, or Draft
  features, with conservative geometric edge/face rebasing and exact rollback
  of the prior Body tip and dress-up links on ambiguous topology.

## Explicitly not implemented

The following plan items remain outside the completed scope:

- CNC DFM and arbitrary curved B-Rep DFM.
- A live MCP endpoint for promoting arbitrary candidate source. Candidate
  registration and evidence-bound stabilization remain local maintainer
  operations so tools cannot self-certify through the running GUI bridge.

SheetMetal MCP tools require an installed workbench whose native entry points
can be verified. They otherwise return a structured `WORKBENCH_UNAVAILABLE`
result with missing-module and missing-entry-point diagnostics.

## Automated verification

Current commands:

```bash
.venv/bin/pytest -q tests/unit/
.venv/bin/ruff check walter_bridge walter_mcp walter_tools tests scripts
python3 scripts/check_adr_append_only.py
.githooks/pre-commit
```

Latest results:

- Unit tests: `128 passed`.
- Flatpak FreeCAD headless tests: `40 passed` across `tests/headless/` and
  `walter_tools/tests/`.
- Ruff: all checks passed.
- ADR append-only checker: passed.
- Configured pre-commit hook: passed.
- Phase 5 skill routing: `15/15` prompt cases passed.
- Structural insertion: a native Pad is inserted before an existing Fillet,
  and an ambiguous edge split rolls back the complete transaction.
- All seven phase smoke harnesses and the E2E-1/E2E-2/E2E-3/E2E-4 benchmarks
  passed.

The headless command is:

```bash
printf '%s\n' \
  "import sys; sys.path[:0] = [r'$PWD', r'$PWD/.freecad-test-deps']" \
  "import pytest; raise SystemExit(pytest.main(['-q', 'tests/headless/', 'walter_tools/tests/']))" \
  | flatpak run --filesystem=host --command=/app/bin/FreeCADCmd org.freecad.FreeCAD -c
```

The live GUI commands are documented in
[README.md](../README.md).

## Live GUI evidence

- Phase 1: 50 rapid native mutations, one-step Undo/Redo, modal edit blocking,
  selection provenance, and four-view exact camera restoration passed.
- Phase 2: native Parametric/VarSet flow, fully constrained sketches, revision
  conflict handling, TNP warning, four-hole countersunk pattern, Assembly
  capability, and one-step Undo/Redo passed. With the installed native
  SheetMetal workbench, expression-driven base wall/bend creation, native
  unfold, and one-step bend Undo/Redo also passed.
- Phase 3 export: verified STEP publication, temporary-document cleanup, and
  source camera, revision, and Undo-history preservation passed.
- Phase 3 DFM: exact face highlighting, thin-wall and overhang findings, and
  camera, visibility, revision, DAG, and Undo-stack preservation passed.
- Phase 3 FEM: native capability discovery, bounded Gmsh/CalculiX static solve,
  PNG heatmap, camera-pose and pre-existing visibility restoration, analytical
  cantilever accuracy, and one-step Undo/Redo passed.
- Phase 3 documentation: deterministic semantic snapshots, linked native
  three-view TechDraw dimensions, and camera, visibility, revision, and
  one-step Undo/Redo preservation passed.
- Phase 4 promotion: untested candidates remain undiscoverable, source-bound
  promotion is visible to a fresh bridge session, and execution is atomically
  undoable in one step.
- E2E-1: a native L-bracket preserves a human `7 mm` thickness edit, rejects a
  stale revision, resolves selected-face provenance, and creates four fully
  constrained M4 countersunk holes at exactly `10 mm` face-edge margins. The
  final single solid passes BOP checks and the complete hole transaction
  supports one-step Undo/Redo.
- E2E-2: a `11.2 mm³` PCB/boss collision and `0.5 mm` wall are detected and
  highlighted, corrected through native VarSet updates, cleared by re-audit,
  and exported to round-trip-verified 3MF.
- E2E-3: a native VarSet-driven bracket receives matched static and modal
  baseline solves, a fully constrained parametric gusset, and reinforced solves.
  The live benchmark verifies 80.2% displacement reduction, 67.5% peak-stress
  reduction, increased first-mode frequency, PNG heatmaps, BOP validity, and
  camera/visibility plus one-step Undo/Redo preservation.
- E2E-4: a native cantilever snap-fit is registered as an untested candidate,
  remains hidden, and is promoted only after source-bound headless evidence.
  Session 1 executes it; a fresh Session 2 discovers and reuses it on a second
  enclosure with editable VarSet bindings, one valid solid, usage telemetry, and
  atomic one-step Undo/Redo.

## Environment

- Canonical headless runtime: Flatpak `org.freecad.FreeCAD` 1.1.4 with bundled
  Python 3.13.
- Live GUI runtime: FreeCAD 1.1.1 AppImage under Xvfb.
- Bridge transport: loopback-only TCP on `127.0.0.1:43871` by default.
- Generated `.venv/` and `.freecad-test-deps/` directories remain ignored.

## Operational invariants

- FreeCAD and Qt operations execute on the main GUI thread.
- Every document mutation uses a `WALTER:` transaction and optimistic revision
  check.
- Primary geometry remains native and parametric; dumb-solid primary modeling
  is prohibited.
- Existing numbered ADRs remain append-only.
- No forbidden build123d, CadQuery, Excalidraw, or external-viewer dependency
  may be introduced.
