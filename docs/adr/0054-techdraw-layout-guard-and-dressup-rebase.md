# ADR-0054: TechDraw Layout Guard and Clean Dress-Up Rebase

- **Status:** Accepted
- **Date:** 2026-12-16
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** _(None)_
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `scripts`, `docs`

## Context

Production drawings must reject overlapping or clipped projection views before
export, populate standard title-block fields from live model metadata, and expose
native TechDraw hole and centerline annotations. At the same time, inserting a
structural feature ahead of a trailing Fillet or Chamfer created an invalid
intermediate `PartDesign::Body` order: rebinding before group reorder produced a
forward `EdgeN` link, while reordering before rebinding left the dress-up attached
to a non-preceding feature. Flatpak `FreeCAD -c` additionally starts console
mode, where `FreeCADGui.ActiveDocument` and the GUI event loop are unavailable.

## Decision

- TechDraw creation resolves Part name, material, scale, and revision from
  explicit request values, selected feature metadata, or `App::VarSet`
  properties, in that priority order.
- Projection layouts are measured from centered `X`/`Y` coordinates plus the
  projected width and height. Views are positioned for the selected projection
  standard, scaled down within the A4 inner bounds when needed, and rejected
  with structured layout diagnostics if a valid layout cannot be produced.
- Layout is verified before PDF export. GUI PDF generation uses TechDraw's
  native SVG page export followed by local Qt vector rendering, avoiding the
  FreeCAD 26.3 direct-PDF crash path while keeping the output fully local.
- Hole diameter metadata from `VarSet` or feature properties enriches automatic
  callouts, and native `makeCenterLine` calls are supported through explicit
  centerline specifications.
- Structural insertion detaches the complete trailing dress-up chain without
  deleting it, creates and recomputes structural features after the stable base,
  maps edges against the post-reorder shape, then reattaches and rebinds the
  dress-ups in base-to-tip order. Any invalid edge-link console diagnostic
  aborts the atomic transaction with `RECOMPUTE_FAILED`.
- GUI smoke verification requires a native FreeCAD/AppImage executable.
  Flatpak remains valid for headless `freecadcmd` tests but is not treated as a
  GUI runner because `FreeCAD -c` is console mode.

## Alternatives Considered

- **Direct `TechDrawGui.exportPageAsPdf`:** Rejected for the supported FreeCAD
  26.3 AppImage because the native entry point segfaulted under Xvfb. SVG-to-Qt
  PDF avoids that crash without external services.
- **Rebind then reorder, or reorder then rebind:** Rejected because each creates
  an invalid intermediate Body chain and emits `Invalid edge link`.
- **Skip or relax GUI assertions:** Rejected because startup, undo, and native
  output must remain verified.

## Consequences

- **Positive:** Production drawings have deterministic metadata and layout
  preflight, dress-up insertion is warning-free and atomic, and GUI smoke
  teardown is stable.
- **Negative / Trade-offs:** PDF conversion depends on the Qt SVG/PDF modules
  shipped with FreeCAD, and explicit centerline sub-elements still follow the
  installed TechDraw `makeCenterLine` contract.
- **Mitigations:** Version-compatible PySide6/PySide2 imports are used,
  headless export returns a structured GUI requirement without writing a file,
  and targeted unit/headless/GUI tests cover the compatibility boundary.

## Verification & Acceptance Checks

- `uv run pytest tests/unit/test_drawing.py tests/unit/test_phase7.py -q`
- `freecadcmd -c "import pytest, sys; sys.exit(pytest.main(['tests/headless/test_documentation.py', 'tests/headless/test_native_modeling.py']))"`
- Phase 1, Phase 2, and Phase 3 documentation GUI smoke tests under Xvfb
- `uv run ruff check`
- `uv run python scripts/check_adr_append_only.py`
- `PYTEST_ADDOPTS='--ignore=tests/unit/test_build_site.py' ./scripts/verify_local.sh`
