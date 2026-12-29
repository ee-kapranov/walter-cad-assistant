# ADR-0075: Universal O.S.C.A.R. Image Routing and Zero-Image Viewport Staging

- **Status:** Accepted
- **Date:** 2026-12-29
- **Deciders:** Engineer / W.A.L.T.E.R. / O.S.C.A.R.
- **Supersedes:** None
- **Affected Modules:** `walter_mcp`, `skills`, `tests`, `docs`

## Context

Previously, W.A.L.T.E.R. routed images to `oscar-mcp` only when the engineer explicitly mentioned `OSCAR` or `photo-to-part` and always returned inline `Image(...)` payloads from `capture_viewport` when `output_dir` was omitted (including inside `qa_readonly` subagents where `output_dir` is blocked by `RoleWriteForbidden`). Meanwhile, raw user sketches, dimension photos, and viewport renders consumed large vision-token budgets across multi-turn conversations.

## Decision

1. **Route all image workflows through `oscar-mcp`:**
   - Calibrated part/dimension photos → `oscar.ingest_photo_set` → `calibrate_plane` → `extract_part_features` / `inspect_feature_crop` → `update_part_context` → `walter.attach_reference_image` → `compare_cad_to_photo`.
   - Uncalibrated user sketches or dimension photos without markers/scale → `oscar.analyze_sketch_image` (extracting normalized topology + compact ROI dimension crops, `include_crops=false` by default).
   - Model viewport render checks and before/after comparisons → `walter.capture_viewport(stage_for_oscar=True)` → `oscar.analyze_model_renders` (compact coverage/blank/diff summary + diff crops only when needed).
   - Exact numerical geometry/DFM facts continue to use `query_document`, `audit_geometry`, and `audit_dfm` without generating unnecessary screenshots.
2. **Add `stage_for_oscar` and `return_images` to `walter_mcp.server.capture_viewport`:**
   - `stage_for_oscar: bool = False`: writes the bridge's in-memory PNG bytes inside the MCP proxy to `WALTER_OSCAR_HANDOFF_DIR` (default `~/.cache/walter-cad/oscar_handoff/<batch_id>/`) and attaches `output_path` per image without touching the FreeCAD workspace or bypassing `qa_readonly` `output_dir` restrictions.
   - `return_images: bool | None = None`: defaults to `False` when `stage_for_oscar=True` or `output_dir` is set, and `True` otherwise, ensuring zero inline `Image(...)` tokens are injected into LLM context unless explicitly requested.

## Consequences

- **Positive:** `qa_readonly` roles (`walter-qa`, `walter-technologist`) can safely stage renders for `oscar-mcp` without gaining arbitrary filesystem write access, and full-frame vision tokens are kept out of main chat contexts.
- **Trade-offs:** Downstream O.S.C.A.R. tools (`analyze_sketch_image`, `analyze_model_renders`, defined in O.S.C.A.R. ADR-0003) are required for full sketch/render coverage.
