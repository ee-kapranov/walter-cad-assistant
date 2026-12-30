---
name: walter-live-workflow
description: Inspect, open, activate, or safely edit the live FreeCAD document, resolve selected-face references, preserve revisions, handle modal edit state, keep native writes atomic and undoable, and route all image/sketch/photo/render workflows through OSCAR MCP.
---

# Live FreeCAD workflow

1. Call `get_project_memory`, `get_project_handoff`, `bridge_hello`, and `inspect_document` before every
   resumed or multi-step engineering task, and call `bridge_hello` and
   `inspect_document` again before every write. Resolve the engineer's references
   with `get_selection`; never rely on cached geometry or labels.
   Never read, list, or search host-specific AI chat transcripts or brain
   directories (`~/.gemini/.../brain/`, `transcript*.jsonl`, `~/.claude/`,
   `~/.codex/`) to recall prior sessions; read `<project_root>/walter_docs/HANDOFF.md`
   via `get_project_handoff` instead.
   For ambiguous or multi-step CAD work, use `walter-design-alignment` as the
   mandatory pre-mutation gate before any write.
   Read project model facts through `query_document` (prefer `compact=true`,
   `type_id_contains`, `name_patterns`, `shape_fields`, `sketch_summary`,
   `sketch_dimensions`, `only_with_expressions`, or `queries=[...]` to batch
   multiple documents or field sets in one call; mutating write tools return
   `shape_summary` directly so avoid redundant post-write `query_document`
   checks), topology through `query_sub_elements` (use `x_range`/
   `y_range`/`z_range`, `sort_by`, and `compact=true`), durable decisions through
   `query_project_memory`, verification history through
   `get_verification_results` / `query_verification_results`, and historical
   W.A.L.T.E.R. activity through `query_mcp_audit` (`compact=true`) plus
   `get_mcp_result` / `query_mcp_result` (server-side `item_path`, `where`,
   `select`, `sort_by`). Never generate or run client-side Python,
   shell parsers, JSON scripts, or FreeCAD CLI commands to inspect, filter, or
   summarize either source. If a query cannot be represented by the typed MCP
   schema, stop and report the missing capability rather than bypassing MCP.
   If `inspect_document` reports `has_active_document: false`, offer to create a
   new `.FCStd` file. After the engineer agrees, call
   `create_document(use_file_dialog=True, name=...)`; never create a file before
   that confirmation. If the bridge reports `GUI_DIALOG_UNAVAILABLE`, ask for
   an explicit `file_path` and call `create_document` with that path.
2. When the requested `.FCStd` is not active, call `open_document`. A relative
   filename is resolved next to the active document; `open_document` also
   activates the opened file and promotes an already-open FreeCAD `PartialDoc`
   in place (preserving assembly links) while never reloading fully loaded
   documents. Never ask the engineer to use File → Open merely because
   W.A.L.T.E.R. is expected to manage the document lifecycle.
3. When the requested document is already listed by `bridge_hello`, call
   `activate_document` with its internal `Name`. If `bridge_hello` lists it in
   `partial_documents` or `inspect_document` reports `is_partial: true`,
   `activate_document` (with default `load_partial=true`) or `open_document`
   promotes the `PartialDoc` in place before editing; fully loaded documents are
   never closed or reloaded. Confirm the active document with a fresh
   `bridge_hello`.
4. Use `Name` for every mutation and preserve the latest `state_revision` as `expected_revision`.
5. Treat `BUSY_IN_EDIT_MODE` as a stop condition. Ask the engineer to finish or close the task panel; never force-close it.
6. Treat `REVISION_MISMATCH` as a required re-inspection, not permission to retry the stale operation.
   Treat a timed-out mutation or external side effect as outcome-unknown: retrieve
   the request journal with `get_request_status` or recover the structured result
   with `get_mcp_result`; never blindly repeat it.
7. Prefer one atomic MCP operation for one engineering intent. Report the transaction and revision so one native Undo can revert the operation.
8. After structural work, inspect the recomputed live DAG and use native viewport
   capture for visual verification. Append only engineer-confirmed durable facts
   with `append_project_memory`. First show its exact `project_memory_path` and
   ask whether that path is correct; submit the returned `confirmation_token`
   only after explicit approval. Project memory never replaces the live DAG.
   Persist cross-session and cross-agent working progress with
   `save_project_handoff` into `<project_root>/walter_docs/handoff.json` /
   `HANDOFF.md` at milestone completion or before ending/resetting a session.
9. Never reload a saved file, restart FreeCAD, or use a headless replacement document to apply an accepted live edit.
10. Use `cleanup_model_tree` with explicit internal object names to hide reference
   geometry and delete confirmed temporary objects. Do not attempt direct
   `removeObject` or `ViewObject` access through `execute_freecad_python`.
   Do not use `execute_freecad_python` for read-only inspection, analysis of tool
   output, historical audit lookup, or any purpose expressible by
   `query_document`, `query_mcp_audit`, `audit_geometry`, or `audit_dfm`.
11. Route **all** image-based work through O.S.C.A.R. (`oscar` MCP) — including
    model render inspection, user sketch images, and user photos with
    dimensions or calibration references — even when the engineer does not say
    `OSCAR`. First verify that `oscar` MCP tools are present in the current session.
12. If `oscar` tools are missing, immediately register `oscar` without changing
    `walter`: use `<cli> mcp add oscar <oscar-mcp-command>` for `agy`/`claude`/`gemini`
    and `<cli> mcp add oscar -- <oscar-mcp-command>` for `copilot`/`codex`.
    When the active CLI cannot run `mcp add`, update `~/.gemini/config/mcp_config.json`
    with an `oscar` server entry that points to the discovered `oscar-mcp` binary.
13. Explicitly confirm whether `oscar-mcp` was found. If registration happened after
    the current chat started, tell the engineer that MCP tool discovery may require
    restarting the CLI session.
14. If the external OSCAR skill file is not loaded, align with
    the configured OSCAR workspace's `skills/oscar-photo-to-part/SKILL.md` (commonly
    the sibling directory `../oscar-cad-vision`)
    before continuing any photo-to-part flow.
15. Never analyze full-resolution user photos/sketches or raw viewport renders
    directly in main chat when O.S.C.A.R. can pre-process them:
    - **Calibrated part/dimension photo:** `generate_calibration_mat` (if needed)
      → `ingest_photo_set` → `calibrate_plane` → `extract_part_features` →
      `inspect_feature_crop` → `update_part_context`.
    - **Uncalibrated user sketch or dimension photo (no markers/mat):**
      `oscar.analyze_sketch_image` (`include_crops=false` first; request
      `include_crops=true` only when reading small cropped dimension labels).
    - **Model render inspection / before-after visual diff:**
      `walter.capture_viewport(stage_for_oscar=True)` (zero inline image tokens)
      → `oscar.analyze_model_renders` (`include_crops=false` first; request crops
      only for flagged diff regions). Stop on any `ErrorPayload`.
16. For calibrated photos, authoritative dimensions come from the returned OSCAR
    `spec`; preserve `raw_mm` and use confirmed `snapped_mm`. Attach calibrated
    references with `attach_reference_image` (`calibrated_image_path`,
    `plane_size_mm`, latest `expected_revision`). Build only native parametric
    sketches/features.
17. Finish every calibrated OSCAR photo-to-part task with `capture_viewport` in
    `wireframe` mode, orthographic calibrated view, matching aspect ratio,
    `output_dir` set, `return_images=False`, and `frame_object_name` set to the
    returned `Image::ImagePlane` name. Pass the returned `output_path` to OSCAR
    `compare_cad_to_photo`; repeat native corrections until `passed = true`.
    Never raise the threshold or hide mismatched geometry to force a pass.

## Multi-File Link Lifecycle

When the hybrid project standard is selected:

1. Save every source FCStd before creating an external link. Use project-relative
   paths and create links only while all referenced files occupy their final
   project locations.
2. Activate and inspect each source in dependency order before mutating it:
   `00_master` first, then `01_parts`, `02_subassemblies`, and
   `03_assemblies`, followed by `04_drawings` or `05_fem`. Recompute and verify
   each upstream document before opening downstream consumers; stop on missing,
   unresolved, or cyclic external references.
3. Preserve the active document's `state_revision` for every write. One native
   transaction and one `Ctrl+Z` apply only to the active FCStd; never describe a
   multi-file operation as one undoable transaction unless the engineer has
   explicitly performed and verified a repository-level handoff.
4. Before closing a session, inspect upstream-to-downstream validity, confirm no
   consumer points backward into a modeling source, report which FCStd files
   remain dirty or require an explicit save, and call `save_project_handoff` to
   update `<project_root>/walter_docs/HANDOFF.md` (`handoff.json`).
5. Use Git hygiene for portable projects: ignore generated backups matching
   `*.FCStd[0-9]*`, track source `.FCStd` files and their deterministic
   `.fcstd.snapshot.json` companions, and store binary CAD assets with Git LFS.
   Generated manufacturing files remain in `99_exports/` and follow the
   repository's export policy.

This skill does not define pre-mutation engineering alignment,
geometry-construction strategy, sketch constraint policy, analysis, exports,
or reusable-tool promotion.
