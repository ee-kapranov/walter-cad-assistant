---
name: walter-analysis-dfm
description: Run native FEM, FDM, SheetMetal, CNC, injection-molding, robotics, or presentation export workflows with round-trip verification.
---

# Native analysis and DFM

1. Run the native geometry audit through `audit_dfm`; do not replace it with a screenshot-only assessment or disconnected mesh pipeline.
2. Resolve all target objects by internal `Name` and state the active process and numeric thresholds before interpreting results.
3. Select the manufacturing process explicitly. FDM evaluates opposing
   planar-face wall distances and planar downward overhangs. SheetMetal checks
   native bend radius, K-factor, and bend-to-feature clearance. CNC checks
   Z-accessible concave vertical corner radii on sharp planar `EdgeN` topology
   and partial cylindrical `FaceN` fillets, then screens upward-facing internal
   floors for `max_tool_reach` and tool-axis obstruction. A normalized
   `tool_axis` with a positive global-Z component may replace global +Z for
   center-line reach and stationary fixture screening. When fixture objects,
   cutter/holder diameters, and tool stickout are explicitly supplied, screen
   those floors for oriented cutter/holder fixture collisions. An optional
   `tool_taper_angle` expands the cutter diameter away from its floor contact
   while preserving the holder as cylindrical. For an explicit absolute-XY
   `lateral_toolpath_points` polyline, sweep the same dimensions laterally at
   each detected floor and report cutter or holder collisions with the native
   workpiece and named fixtures. The XY points are projected onto the plane
   perpendicular to the normalized positive-Z `tool_axis`, and the same axis is
   used for exact end frusta or cylinders and axial cutter/holder intervals.
   An explicit `stock_object_name` plus `stock_allowance` screens complete
   native-solid containment and the minimum axis-aligned margin on the six
   global X/Y/Z sides. Stock geometry is audited independently so intended
   workpiece containment does not become an assembly interference finding.
   Every process includes collision findings from `audit_geometry`.
4. Treat `scope_limitations` as explicit uncertainty. A non-planar face outside the current rule scope is not evidence that the part passes.
5. Use `highlight: true` only when live exact-sub-element feedback is useful. It adds native FreeCAD selections without opening an Undo transaction or changing the model, camera, or visibility.
6. Repair a violation with a native parametric edit, re-inspect the live DAG, and rerun `audit_dfm`; never overwrite a human edit merely to satisfy a threshold.
7. For structural checks, call `get_fem_capabilities` before `run_fem_analysis`. State the analysis type, exact `FaceN`/`EdgeN` constraints, material values, load units, and mesh size.
8. Pass the latest `expected_revision` to `run_fem_analysis`. Static and frequency solves are atomic native writes; never retry a timed-out mutation because its outcome is uncertain.
9. Require `audit_geometry` validity before interpreting FEM metrics. Report maximum displacement and von Mises stress for static solves and ordered modal frequencies for frequency solves.
10. Request a heatmap only for static GUI analysis. Do not infer structural safety from the image alone; use the structured numerical results and the supplied safety-factor input.
11. For manufacturing output, call `export_manufacturing` with the target format
    and explicit output path. Require the native STEP, 3MF, STL, or face-normal
    DXF round-trip verification result before reporting success; do not describe
    an unverified file as ready to manufacture. For print-time, filament, and
    Z-band estimates, call `slice_for_3d_printing` directly (supports OrcaSlicer
    2.x AppImage auto-discovery, `creality_k1c`/custom `.json` profiles, inline
    overrides such as `nozzle_mm`, `speed_mm_s`, `wall_loops`, `infill_percent`,
    `material`, and `z_bands` statistics) instead of invoking OrcaSlicer or
    parsing statistics JSON via shell commands.
12. Keep CNC claims within native radius, center-line reach, explicitly
    dimensioned explicit-axis stationary envelopes, and engineer-supplied
    straight-segment XY-projected lateral paths on the selected tool-axis
    normal plane, including an explicitly supplied straight-sided cutter
    taper and bounded axis-aligned stock-envelope screening. Do not infer CAM
    toolpaths, stock geometry, undercuts, setup count, tapered-holder geometry,
    or complete curved-surface accessibility from these findings.
13. Before creating or extending CAM toolpaths, call `get_cam_capabilities`;
    create native CAM jobs and operations only after a positive capability check.
14. Pre-flight native CAM operations against CNC DFM using the selected tool
    diameter, holder dimensions, tool reach, and stock containment. Refuse or
    warn on inaccessible radii, unreachable pockets, and stock-crash risk.
15. Before `export_gcode`, validate stock bounds, safe-Z, spindle RPM, feed
    rate, and the selected post-processor. Never report G-code as machine-ready
    when static stock-bounds or missing-safe-retract checks fail.
16. For Fasteners hardware, require the Fasteners addon capability. Align
    repeated instances only to verified circular `EdgeN` hole axes and use
    `audit_geometry` to verify zero interference except intentional thread fit.
17. For bonded assembly FEM, pass `object_names`, a positive `tie_tolerance`,
    exact fixed sub-elements, and latest `expected_revision`. Reject
    `DISJOINT_ASSEMBLY_FEM` preflight findings instead of retrying a singular
    solver.
18. For injection molding, explicitly set the pull direction, minimum draft
    angle, and maximum wall-thickness ratio. Treat draft, undercut, and
    non-uniform-wall findings as face-specific DFM feedback.
19. For robotics exports, report URDF/SRDF/MJCF XML only after inertia and joint
    axis validation. Convert FreeCAD millimeters and density units to meters and
    kg/m³ before interpreting the exported model.
20. For GLB and Blender presentation output, require glTF 2.0 header validation
    and bounding-box parity. Report Blender renders as unavailable rather than
    successful when the optional binary or output is missing.
21. For saved projects, confirm DFM, FEM, and verified export outcomes are
    recorded in `walter_docs/verification.json` / `VERIFICATION.md` with target
    `part_ref` and `state_revision` (`audit_dfm`, `run_fem_analysis`, and
    `export_manufacturing` auto-record; use `record_verification_result` for
    additional checks).
22. Before choosing FDM slice QA vs OrcaSlicer checks or final release gates,
    consult `search_engineering_knowledge(..., kind="golden_recipe")` and
    `kind="knowledge_card"` (e.g., `fdm-stl-3mf-slice-qa-vs-orcaslicer`,
    `fdm-stl-slice-qa`, `general-verified-export-and-dfm-gate`) rather than
    duplicating numeric tables or QA rules in prompts.

This skill does not define revision handling, geometry construction, visual QA
framing, TechDraw, semantic snapshots, or tool-registry promotion.
