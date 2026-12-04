---
name: walter-native-modeling
description: Create or change parametric FreeCAD bodies, VarSets, fully constrained sketches, native pads, pockets, dress-ups, and TNP-resistant datum references.
---

# Native modeling

1. Put primary geometry in `PartDesign::Body` and use native Sketcher, Pad, Pocket, and DatumPlane objects.
2. Store dimensions and clearances in `App::VarSet`. Bind sketch and feature dimensions with expressions instead of duplicating numeric values.
3. Create sketches on Origin planes or parameterized DatumPlanes. Do not attach to generated `FaceN` supports.
4. Add geometry and constraints through `add_sketch_geometry_and_constraints`. A successful sketch must be fully constrained with zero conflicting, redundant, or partially redundant constraints.
5. Resolve all objects by internal `Name`; use labels only as human-readable output. Give key features and dimensional constraints stable meaningful names.
6. Before adding a feature, verify its body and profile. A native Pad/Pocket must leave exactly one valid solid.
7. Keep dress-up features after structural features. Reject unsupported or ambiguous operations explicitly; do not replace native features with B-Rep dumps.
8. After a structural edit, inspect and recompute the live model, verify body validity, and rely on the live-workflow skill for transaction and visual checks.

This skill does not define revision handling, transport behavior, analysis, DFM, exports, or tool-registry promotion.
