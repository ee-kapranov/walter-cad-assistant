# ADR-0004: Automated Round-Trip Export Verification & Native FEM Pipeline

- **Status:** Accepted
- **Date:** 2026-12-02
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge`, `skills`

## Context

AI-driven CAD pipelines frequently suffer from silent manufacturing defects: non-manifold solids, unnoticed assembly collisions, subtle DFM violations (thin walls, invalid bend-to-hole distances), and export hallucinations where 2D `DXF` projections from non-normal views stretch holes or distort scale—discovered only after costly physical fabrication. Likewise, running disconnected external FEA scripts creates friction between structural analysis and live parametric updates.

## Decision

Build verification, structural analysis, and manufacturing export directly on FreeCAD's native capabilities with mandatory automated post-checks:

1. **Automated Geometry & Interference Audit (`audit_geometry`):** Run `Part.BOPCheck` (`shape.check(True)`), verify closed manifold solids (`isValid()`, `isClosed()`), compute bounding box/volume/center of mass, and run pairwise assembly collision checks (`s1.common(s2).Volume > threshold`, default `0.05 mm³` to filter floating-point flush-face noise).
2. **Native FEM Pipeline:** Wrap FreeCAD's built-in `FEM` workbench (`Gmsh`/`Netgen` meshing + `CalculiX` solver) for static Von Mises stress, deflection, and modal vibration analysis directly on the active model. Pre-flight every FEM run with external binary availability checks (`gmsh`, `ccx`) and `BOPCheck`. Return structured numerical metrics alongside a viewport heatmap snapshot.
3. **Live Viewport DFM Highlighting:** Map process-specific DFM checks (FDM 3D printing, Sheet Metal, CNC) and collision pairs to exact sub-elements (`FaceN`/`EdgeN`) and highlight them directly in the open FreeCAD viewport via `Gui.Selection.addSelection`.
4. **Mandatory Round-Trip Export Verification (`exporter.py`):** Every `STEP`, `3MF`, `STL`, and `DXF` export MUST be re-imported into a temporary hidden FreeCAD document to verify bounding box, manifold volume (3D), or outer contour and circular hole diameters (2D DXF) within `0.01 mm` tolerance. For `DXF`, enforce explicit 1:1 projection along the exact face normal (or SheetMetal flat-pattern unfold)—never depend on active viewport camera orientation.
5. **Visual QA Loop:** Require multi-angle viewport captures (Isometric + 3 Orthographic + optional clipping section) after major structural milestones to cross-check visual intent against specifications.

## Alternatives Considered

- **Standalone External CalculiX/Meshing Pipeline:** Rejected because exporting STEP files and managing external boundary-condition scripts breaks live association with FreeCAD faces and duplicates what FreeCAD's `FEM` workbench already provides natively.
- **Trusting Native Exporters Without Round-Trip Checks:** Rejected due to real-world scale, projection, and unit bugs in DXF/STL pipelines.
- **Visual-Only QA:** Rejected because screenshots cannot reliably detect micro-interferences, non-manifold edges, or sub-millimeter dimensional drift.

## Consequences

- **Positive:** Eliminates silent DXF scale/projection errors before fabrication; closes the structural design loop (diagnose stress/vibration -> add parametric gusset -> re-verify) inside one live model; gives the engineer instant visual cues on DFM defects.
- **Negative / Trade-offs:** Slightly slower export operations due to temporary re-import checks; FEM requires `gmsh` and `ccx` binaries installed on the host machine.
- **Mitigations:** Clean up temporary hidden documents deterministically in `try...finally`; surface actionable solver installation diagnostics when `gmsh`/`ccx` are missing.

## Verification & Acceptance Checks

- Interference test: verify collision flagged strictly for `0.5 mm` overlap and ignored for `0.2 mm` clearance and `0.0 mm` flush contact.
- DXF round-trip accuracy test: export bracket with `10.00 mm` hole -> re-import -> assert `abs(measured - 10.00) < 0.005 mm`.
- FEM analytical benchmark: steel cantilever beam (`100 x 10 x 10 mm`, `100 N` tip load) — assert CalculiX deflection and bending stress within `< 5%` of Euler-Bernoulli analytical values.
- `E2E-2: Assembly Interference & DFM Loop` and `E2E-3: Structural Vibration / Stress Fix (FEM)`.
