# ADR-0003: Native-First PartDesign, DoF=0 Sketches, VarSet & TNP Avoidance

- **Status:** Accepted
- **Date:** 2026-12-02
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge`, `skills`

## Context

For the **FreeCAD — AI — Engineer** triangle to work, geometry created by the AI must look and behave like work produced by a disciplined mechanical designer. Dumping raw B-Rep shapes (`Part.show()`) produces uneditable "dumb solids." Poorly constrained sketches drift unpredictably when modified, and attaching sketches directly to generated faces (`FaceN`) exposes models to the Topological Naming Problem (TNP) whenever upstream topology changes.

## Decision

Enforce strict native parametric modeling standards across `walter_bridge/modeling.py` and `skills/walter-native-modeling`:

1. **Native Parametric Hierarchy:** All primary design geometry MUST reside inside `PartDesign::Body` / `App::Part` structures built via native features (`Sketcher::SketchObject`, `Pad`, `Pocket`, `Revolution`, `Groove`, `LinearPattern`/`PolarPattern`, plus native `Assembly` and `SheetMetal` workbenches where applicable). Using `Part.show()` for primary geometry is forbidden.
2. **Centralized Parameters (`VarSet`):** Store all key dimensions, clearances, and fastener specs in `App::VarSet` (FreeCAD 1.0+ native standard) bound via `ExpressionEngine` (`setExpression()`). Provide read/write compatibility for legacy `Spreadsheet::Sheet` when already present in an engineer's document.
3. **Zero-DoF Sketches:** Every sketch created or edited by W.A.L.T.E.R. must run `sketch.solve()` and converge to `DoF == 0` with zero redundant or conflicting constraints. Key dimensional constraints must receive semantic names (`renameConstraint`) for stable expression references.
4. **TNP Mitigation:** Attach sketches by default to Origin planes (`XY_Plane`, `XZ_Plane`, `YZ_Plane`) or parameterized `PartDesign::DatumPlane` objects offset via `VarSet` expressions. Attaching to generated `FaceN` requires explicit override and emits a TNP warning.
5. **Feature Ordering & Body Integrity:** Place dress-up features (`Fillet`, `Chamfer`, `Draft`) strictly at the tail of `PartDesign::Body`. Verify `len(body.Shape.Solids) == 1` after additive/subtractive operations to catch accidental multi-solid splits.
6. **Deterministic Addressing:** Always expose both internal `Name` (immutable) and `Label` (human-editable) in inspections, and resolve all write operations deterministically by `Name`.

## Alternatives Considered

- **CSG / `Part` Workbench Primitives Only:** Rejected because primitive boolean trees are harder for mechanical engineers to modify iteratively than feature-based `PartDesign` sketches.
- **`Spreadsheet::Sheet` as Mandatory Default:** Rejected because `App::VarSet` is lighter, faster to recompute, native to FreeCAD 1.0+, and integrates cleanly in the property editor without cell-coordinate fragility.
- **Allowing Under-Constrained Sketches:** Rejected because subsequent human or `VarSet` edits cause geometry flips and broken profiles.

## Consequences

- **Positive:** Human engineers can adjust any dimension in `VarSet` or edit any sketch natively without breaking the tree; models resist topological face renumbering; clear, human-readable feature trees.
- **Negative / Trade-offs:** Higher initial complexity for AI sketch generation (must solve geometric/dimensional constraints to `DoF == 0`) and strict FreeCAD 1.0+ baseline for `VarSet`.
- **Mitigations:** Provide high-level native MCP primitives (`add_sketch_geometry_and_constraints`, `add_datum_plane`, `set_parameter`) that return exact unconstrained vertex/edge indices on solver failure; maintain version shims in `walter_tools/sdk.py`.

## Verification & Acceptance Checks

- Headless parametric stress sweep: vary `VarSet` parameters by ±30% across 10 permutations on a reference bracket — assert `0` recompute errors, `0` broken sketches, and valid `BOPCheck`.
- Sketch hygiene check: assert `DoF == 0` and `0` redundant constraints across all generated sketches.
- TNP resilience test: modify base sketch topology (changing face count/indices) and verify downstream `DatumPlane`-hosted features remain intact without face-flipping.
- `E2E-1: Collaborative Bracket Co-Design`.
