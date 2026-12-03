---
name: walter-analysis-dfm
description: Run native W.A.L.T.E.R. DFM checks and act on exact live FreeCAD sub-elements.
---

# Native analysis and DFM

1. Run the native geometry audit through `audit_dfm`; do not replace it with a screenshot-only assessment or disconnected mesh pipeline.
2. Resolve all target objects by internal `Name` and state the active process and numeric thresholds before interpreting results.
3. The current FDM implementation evaluates opposing planar-face wall distances and planar downward overhangs, plus collision findings from `audit_geometry`.
4. Treat `scope_limitations` as explicit uncertainty. A non-planar face outside the current rule scope is not evidence that the part passes.
5. Use `highlight: true` only when live exact-sub-element feedback is useful. It adds native FreeCAD selections without opening an Undo transaction or changing the model, camera, or visibility.
6. Repair a violation with a native parametric edit, re-inspect the live DAG, and rerun `audit_dfm`; never overwrite a human edit merely to satisfy a threshold.
7. Do not claim FEM, SheetMetal, CNC, or curved-surface DFM support from the current FDM audit. Stop with an explicit capability limitation until those native workflows exist.

This skill does not define revision handling, geometry construction, visual QA framing, verified export mechanics, or tool-registry promotion.
