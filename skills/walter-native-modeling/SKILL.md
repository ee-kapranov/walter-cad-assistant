---
name: walter-native-modeling
description: Create or change parametric FreeCAD bodies, VarSets, fully constrained sketches, native pads, pockets, dress-ups, and TNP-resistant datum references.
---

# Native modeling

1. Put primary geometry in `PartDesign::Body` and use native Sketcher, Pad, Pocket, and DatumPlane objects.
2. Store dimensions and clearances in `App::VarSet`. Bind sketch and feature dimensions with expressions instead of duplicating numeric values.
3. Create sketches on Origin planes or parameterized DatumPlanes. Do not attach to generated `FaceN` supports.
4. Add geometry and constraints through `add_sketch_geometry_and_constraints`. A successful sketch must be fully constrained with zero conflicting, redundant, or partially redundant constraints.
5. If a sketch error reports `circuit_breaker_tripped: true`, stop immediately. Ask the engineer to finish constraints manually or approve simplifying the sketch; do not retry the same constraint set.
6. Resolve all objects by internal `Name`; use labels only as human-readable output. Give key features and dimensional constraints stable meaningful names.
7. Before adding a feature, verify its body and profile. A native Pad/Pocket must leave exactly one valid solid.
8. Keep dress-up features after structural features. Reject unsupported or ambiguous operations explicitly; do not replace native features with B-Rep dumps.
9. After a structural edit, inspect and recompute the live model, verify body validity, and rely on the live-workflow skill for transaction and visual checks.
10. **Minimal feature tree for flat 2.5D profiles.** For any uniform-thickness
    flat 2.5D part—plates, discs/washers with through-holes, rings, gaskets,
    mounting brackets, flat print brims, and flat compliant springs with
    rounded U-bends—prefer one clean
    fully constrained profile sketch plus one Pad (placing outer and inner
    through-cutouts as nested closed loops using geometric constraints such
    as `Concentric`, `Tangent`, `Equal`, and `Symmetric` rather than
    duplicated coordinate expressions). Do not build flat through-geometry as
    `Sketch1 (outer) -> Pad` + `Sketch2 (inner hole/slot) -> Pocket` or
    floating `DatumPlane` + `Pocket` + `LinearPattern` chains. For follow-up
    edits across requests or sessions on an existing flat 2.5D Body, inspect
    downstream dependents (`Parents`, `Fillet`/`Chamfer`/`Draft`,
    `SubShapeBinder`, `Assembly`, `TechDraw`) first: when no downstream
    `FaceN`/`EdgeN` consumers exist, fold new through-holes/cutouts into the
    existing base sketch to preserve `1 Sketch + 1 Pad`; when downstream
    topological consumers already exist, flag the TNP renumbering risk and
    either edit the base sketch with controlled dress-up re-binding or (with
    engineer sign-off) add an `Origin`-plane `Sketch` + `ThroughAll`
    `Pocket`—never attach to `FaceN` or a floating `DatumPlane`. Use a second
    sketch and Pocket only for blind/stepped geometry, off-plane cuts, large
    `VarSet`-driven variable-count patterns, or confirmed TNP preservation.
11. **Modify in place before recreating.** When changing an existing parametric model, prefer in-place edits—updating `App::VarSet` parameters, editing existing sketches or feature properties, inserting a feature at the right `Tip`, or adjusting transformation `Originals` (such as `Mirrored` or patterns)—and repairing any resulting recompute, TNP, or dress-up issues afterward. Do not roll back, delete, and rebuild existing features, sketches, or mirrors/patterns from scratch unless recreating is demonstrably more reasonable than editing in place and fixing downstream issues (for example, when the feature type itself must change or the existing feature cannot represent the new geometry). Whenever recreation is chosen, state why in-place modification is less reasonable and preserve downstream bindings (`VarSet` expressions, `SubShapeBinder`, `Assembly`, `TechDraw`) where possible.
12. **Tree hygiene.** Before modifying an existing part, inspect
    `tree_hygiene_warnings`. Reuse the intended existing `PartDesign::Body`;
    never create a duplicate Body for an edit. If duplicate or empty Body and
    `App::VarSet` clutter is reported, recommend the existing
    `cleanup_model_tree` RPC before adding geometry.
13. **Golden recipes.** For recurring FDM features (heat-set or press-fit
    inserts, captive nut pockets, sacrificial bridges, printed helix threads,
    material fit clearances) and skeleton assembly workflows, consult
    `search_engineering_knowledge(..., kind="golden_recipe")` before selecting
    dimensions or `walter_tools` parameters; keep numeric lookup tables solely
    in `knowledge/`.

## Multi-File Parametric Project Architecture

Use this standard when design alignment selects the hybrid multi-file
structure. Keep the dependency graph acyclic and unidirectional; a downstream
document may link to an upstream source, but an upstream source must never link
back into its consumer.

1. **Project layers.** Organize the project as
   `00_master/ -> 01_parts/ -> 02_subassemblies/ -> 03_assemblies/ ->
   04_drawings/` and `05_fem/`. Put reusable purchased components in
   `90_library_cots/` and generated deliverables in `99_exports/`.
   Modeling flows from master parameters to parts, then subassemblies and
   assemblies; drawings and FEM consume released geometry but do not become
   modeling dependencies.
2. **Global interface.** Keep shared product interfaces, clearances, envelopes,
   and configuration controls in one global `App::VarSet` in
   `00_master/00_params.FCStd`. Consumers link to this interface; do not
   duplicate a global value in a local VarSet.
3. **Local parameters and BOM.** Give each part a local `App::VarSet` for
   internal dimensions and behavior. Add stable BOM fields named `Material`,
   `Process`, and `PartNumber`; store only local ownership data here, not
   master-interface geometry.
4. **Shared skeleton.** Keep `00_master/00_skeleton.FCStd` lightweight and
   limited to stable interface geometry, planes, axes, points, and reference
   datums. Attach consumers with native `SubShapeBinder` links to that stable
   geometry instead of copying construction sketches or linking generated
   `FaceN` references.
5. **Part isolation.** Use 1 file = 1 `PartDesign::Body`. Split only for a
   documented split-shell exception where physically separate shells or
   manufacturing artifacts cannot remain in one body; preserve independent
   names, parameters, and revision evidence for every resulting file.
6. **Derived documents.** Keep `TechDraw` and `FEM` work in their isolated
   `04_drawings/` and `05_fem/` files. They may consume native geometry and
   parameters, but neither may become an input dependency of a master, part,
   or assembly.
7. **Arrays and assemblies.** Parameterize a `Link Array` from the global or
   local VarSet; its `Element Count` must be expression-driven when configuration
   changes the instance count. In native Assembly, constrain linked parts with
   stable Local Coordinate System (`LCS`) references rather than generated
   faces or topology-dependent vertices.
8. **Purchased components.** Keep cleaned, unit-correct COTS STEP geometry in
   `90_library_cots/`, wrapped by a small native link/container when project
   metadata is required. Remove supplier reference geometry, display-only
   artifacts, and unstable duplicates without making the COTS shape a primary
   parametric feature.
9. **Link variants.** Define and record each external `Link Copy On Change`
   configuration explicitly: use a live link where consumers must follow the
   source, and an isolated copy-on-change variant where a configuration must
   preserve independent geometry. Never mix the two policies silently inside
   one document.

This skill does not define revision handling, transport behavior, analysis, DFM, exports, or tool-registry promotion.
