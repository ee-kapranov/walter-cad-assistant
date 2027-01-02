---
name: walter-qa-review
description: Review native geometry with BOP and collision audits, multi-view or section visual checks, semantic snapshots, and TechDraw pages.
---

# Native QA review

1. After a structural edit, inspect the live document again and run `audit_geometry` on the affected internal object `Name` values.
2. Treat invalid BOP state, non-manifold solids, multi-solid Bodies, or thresholded collisions as stop conditions until corrected.
3. Prefer exact B-Rep queries (`audit_geometry`, `query_document`) before
   rendering. When visual checks are needed, call `capture_viewport` with a
   standardized preset (`output_dir` omitted): `preset="qa_ortho"` for parts
   (`iso`, `front`, `top`, `right`) or `preset="qa_assembly_section"` (with
   optional `section_axis="x" | "y" | "z"`) for assemblies and internal
   features. Both presets default to `stage_for_oscar=True` (0 inline image
   tokens); pass the staged PNG paths to `oscar.analyze_model_renders`
   (`include_crops=False` first; inspect crops or inline `capture_viewport`
   only when diff/blank checks or 3D shading require it). For offline / LM
   Studio users without O.S.C.A.R., run `audit_geometry` +
   `stl_slice_inspector` first and trigger targeted `capture_viewport` presets
   only on concrete visual triggers (interference, overhang/internal ambiguity,
   mating verification, or explicit request).
4. **Visual-Triggers-Math:** Treat `oscar.analyze_model_renders` (`evidence_scope="2d_raster_advisory"`, `requires_brep_verification=true`) strictly as advisory 2D raster evidence — it MUST always trigger an OpenCASCADE B-Rep check (`brep_local_clearance` on the suspected 3D ROI / optional `section_plane`, and/or `audit_geometry` with `measure_pairs`), MUST never serve as a 3D geometric verdict, and MUST never be dismissed via global `BoundBox` equality. Compare visual and dimensional findings to the stated requirements; never infer dimensional correctness from a screenshot alone.
5. Preserve the engineer's camera and selection unless an explicit DFM highlighting operation is requested.
6. Use `export_semantic_snapshot` for deterministic, human-readable DAG diffs. For saved documents, omit `output_path`; for unsaved documents, require an explicit path ending in `.fcstd.snapshot.json`. Never treat snapshot success as proof of geometric validity.
7. Use `create_techdraw_page` only after geometric review. Pass the latest `expected_revision`; verify the returned page contains native Front/Top/Right projections and linked overall dimensions, and use one-step Undo to check rollback when running a live acceptance harness.
8. Hand process-specific fabrication checks and verified manufacturing exports to the
   analysis/DFM workflow; do not duplicate their rules here.
9. After review, use `cleanup_model_tree` to hide retained reference objects and
   delete confirmed temporary geometry in one revision-locked transaction.
10. For every saved project, confirm the QA verdict (`document_ref`, `part_ref`,
    `state_revision`, status, and defects) is recorded in
    `walter_docs/verification.json` / `VERIFICATION.md` (`audit_geometry`
    auto-records; log visual QA findings with `record_verification_result`).

This skill does not define geometry creation, process-specific DFM thresholds,
FEM behavior, manufacturing export verification, or reusable-tool promotion.
