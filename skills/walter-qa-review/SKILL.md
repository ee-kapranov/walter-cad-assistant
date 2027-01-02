---
name: walter-qa-review
description: Review native geometry with BOP and collision audits, multi-view or section visual checks, semantic snapshots, and TechDraw pages.
---

# Native QA review

1. After a structural edit, inspect the live document again and run `audit_geometry` on the affected internal object `Name` values.
   For heavy COTS/STEP groups (e.g., `Toolhead_COTS_STEP`), run assembly-level
   `audit_geometry` with `skip_cots_step=True`, `scope="bbox_prefiltered"` (or
   `"validity_only"` for baseline onboarding), and an explicit `timeout_s`.
   Audit heavy COTS/STEP groups in isolation once and cache the verdict in
   `walter_docs/verification.json` / `VERIFICATION.md`; do not re-run full
   pairwise BOP on unchanged COTS unless the group or a mating interface changes.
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
4. **Visual-Triggers-Math, Never Visual-as-Verdict:** Viewport PNGs (`capture_viewport`) and 2D render diffs (`oscar.analyze_model_renders`, `evidence_scope="2d_raster_advisory"`, `requires_brep_verification=true`) may ONLY raise a suspicion flag and localize a candidate region (e.g. `Z` band / face area).
   - **Forbidden:** judging geometric severity in pixels (e.g. `"~2 px cosmetic"`), dismissing surface artifacts on curved/thin walls without local B-Rep math, or using global `BoundBox` (`x_max`/`y_max`/`z_max`) equality to prove absence of local protrusion/penetration on non-planar surfaces.
   - **Mandatory:** any visual anomaly or tangent/coplanar contact suspicion MUST trigger local OpenCASCADE B-Rep verification at the suspected `Z`/region (`brep_local_clearance` via `run_reusable_tool` or the `brep_local_clearance` MCP tool with `z_range` / `section_plane`, `audit_geometry` with `measure_pairs`, and/or `audit_dfm`). Compare visual and dimensional findings to the stated requirements; never infer dimensional correctness from a screenshot alone.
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
