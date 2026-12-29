# ADR-0074: Compact Queries, Server-Side Result Filtering, and OrcaSlicer 2.x Slicing

- **Status:** Accepted
- **Date:** 2026-12-27
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `skills`, `scripts`, `tests`, `docs`

## Context

Analysis of recent live CAD sessions (`982eb514`, `d994d423`) revealed two primary reasons AI chats repeatedly fell back to `run_command` with ad-hoc `python3 -c` and shell parsers instead of staying inside W.A.L.T.E.R. MCP:

1. **`slice_for_3d_printing` failed on OrcaSlicer 2.5.5 AppImage**: `walter_bridge/slicer.py` passed legacy `--printer` / `--filament` flags (rejected with exit code 254: `Invalid option --printer`), did not auto-discover `~/Apps/OrcaSlicer/*.AppImage`, lacked a `creality_k1c` preset or inline speed/wall/infill/material overrides, errored on missing `output_3mf.parent`, and did not parse `--export-statistics` (`plate_1.statistics.json`).
2. **Verbose read payloads spilled past inline MCP output limits (~10 KB)**: `query_document` on sketches dumped full constraint lists (~125 KB), `query_sub_elements` lacked spatial bounding-box filters and sorting and embedded full parent `Children` lists (~34–40 KB), `query_mcp_audit` emitted verbose records (~14 KB), and there was no server-side filter/projection tool for stored large results in `mcp-results.jsonl`.

## Decision

1. **Upgrade `slice_for_3d_printing` for OrcaSlicer 2.x**:
   - Auto-discover the binary in order: explicit `orca_slicer_binary` → `WALTER_ORCASLICER_BINARY` → `PATH` (`orca-slicer`/`OrcaSlicer`) → newest `~/Apps/OrcaSlicer/OrcaSlicer*.AppImage`.
   - Auto-create missing parent directories for `output_3mf` and `gcode_output`.
   - Write standalone flattened JSON configs (machine, process, filament) in a temporary directory and invoke OrcaSlicer with `--load-settings <machine;process>`, `--load-filaments <filament>`, `--orient 0`, `--slice 0`, `--export-statistics`, optional `--export-gcode`, and `--outputdir`.
   - Keep the existing 4 presets (`bambu_p1s`, `bambu_x1c`, `prusa_mk4`, `klipper_generic`), add `creality_k1c`, accept `.json` user profile paths (stripping unresolved `inherits` and merging over built-in defaults), and support inline overrides (`nozzle_mm`, `layer_height_mm`, `wall_loops`, `infill_percent`, `infill_pattern`, `speed_mm_s`, `material`, `enable_support`, `export_gcode`, `z_bands`).
   - Parse `plate_1.statistics.json` natively for print/travel time, filament weight/volume/length, layer count, feature breakdown, and optional `z_band_breakdown`, preserving existing G-code/3MF fallbacks.
2. **Add compact and spatial filtering to read queries**:
   - `query_document`: add `type_id_contains`, `name_patterns`, `shape_fields`, `sketch_summary` field option (counts and DoF without full constraint arrays), and `compact=true` (omits `Parents`/`Children` and rounds floats).
   - `query_sub_elements`: add `x_range`/`y_range`/`z_range` bounding-box filters, `sort_by` (`index`, `area_desc`, `area_asc`, `length_desc`, `length_asc`, `z_max_desc`, `z_min_asc`), and `compact=true` (drops parent `Children` list, emits compact `[x_min,y_min,z_min,x_max,y_max,z_max]` bboxes and rounded floats). When `sort_by` is requested, scanning does not stop early at `offset + limit`.
   - `query_mcp_audit`: add `compact=true` returning concise event summaries (`timestamp`, `event_type`, `tool_name`, `method`, `status`, `duration_ms`, `trace_id`, `result_id`, and `error`/`error_code` when present).
3. **Add read-only `query_mcp_result` tool**:
   - Registered in `CORE`, `READ_ONLY`, and `_READ_ONLY_TOOL_NAMES` (`read_only_hint=True`).
   - Retrieves a stored result by `result_id`, `trace_id`, or `bridge_request_id`, resolves optional dot-path `item_path` (with safe auto-detection of common list keys when `where`/`sort_by` are provided), applies structured `where` conditions (`eq`, `ne`, `gt`, `gte`, `lt`, `lte`, `contains`, `in`, `exists`), projects `select` dot-paths, sorts deterministically (`sort_by`, `descending`), and paginates (`offset`, `limit`) without client-side code.
4. **Tighter `compact=true` payloads and 8.5 KB inline byte-budget guard**:
   - When `compact=true`, `query_document` and `query_sub_elements` omit `null` entries from `filters`, and `query_sub_elements` omits redundant per-item `kind` when a single `sub_element_types` kind was requested.
   - `WalterMCPServer.call_tool` enforces `WALTER_MAX_INLINE_BYTES` (default `8500`, `0` disables) on read-only single-`TextContent` JSON responses: Pass 1 re-serializes minified JSON (`separators=(",", ":")`) with zero data loss; Pass 2 (skipped for `get_mcp_result`) trims the primary list via binary search, keeps the full untruncated payload stored in `mcp-results.jsonl`, and attaches `truncated_for_inline`, `inline_returned_count`, `next_offset`, `result_id`, and a `query_mcp_result` hint.

## Alternatives Considered

- **Option A: Keep verbose queries and rely on prompt instructions alone** — Rejected because models still fall back to `python3 -c` once outputs exceed inline host thresholds.
- **Option B: Expose a generic expression/eval query language on `get_mcp_result`** — Rejected to preserve strict zero-code-execution safety and bounded Pydantic schemas.
- **Option C: Pass raw user `~/.config/OrcaSlicer/user/` JSONs directly to OrcaSlicer CLI** — Rejected because user JSONs contain `"inherits"` chains that fail in standalone AppImage invocations without extracting bundled resources.

## Consequences

- **Positive:** Dramatically reduces `python3 -c`, `grep`, and manual OrcaSlicer CLI invocations in live sessions; preserves full backward compatibility for existing callers via defaults (`compact=False`, existing preset names).
- **Negative / Trade-offs:** Adds one read-only MCP tool (`query_mcp_result`, bringing total registered tools from 72 to 73 and `CORE` from 26 to 27) and a small set of preset dictionaries in `walter_bridge/slicer.py`.
- **Mitigations:** All new parameters are optional and default to prior behavior; `query_mcp_result` reuses `audit_log.get_result` and bounded dot-path traversal with zero dynamic code evaluation.

## Verification & Acceptance Checks

- `uv run pytest tests/unit/ -q`
- `uv run ruff check walter_bridge walter_mcp walter_tools knowledge tests scripts`
- `python3 scripts/check_adr_append_only.py`
- `freecadcmd` headless tests on `tests/headless/test_native_bridge.py`
- Real OrcaSlicer 2.5.5 AppImage smoke test via `slice_for_3d_printing` with `creality_k1c`, `nozzle_mm=0.4`, `speed_mm_s=200`, `material="PETG"`, and `z_bands`.
