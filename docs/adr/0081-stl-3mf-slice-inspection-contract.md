# ADR-0081: STL/3MF Slice Inspection Contract and Verification Mapping

- **Status:** Accepted
- **Date:** 2026-12-31
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0073](0073-project-decision-log-and-verification-results.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `walter_tools`, `knowledge`, `tests`, `docs`

## Context

Validating exported `.stl` / `.3mf` meshes and live `PartDesign::Body` shapes
before handing them to a slicer often triggered excessive viewport screenshots
of cross-sections, inflating context token usage without returning exact 3D
defect coordinates or minimum wall-thickness measurements.

The initial `stl_slice_inspector` implementation (`walter_bridge/mesh_slices.py`,
`walter_tools/tools/analysis/stl_slice_inspector.py`, PR #18) established a
token-first JSON cross-section inspector. Before treating it as a stable
production contract for FDM QA, three gaps remained:

1. **No formal ADR contract** locking the core tool budget (zero new MCP core
   tools; `--toolsets local` stays at 16) and the explicit scope limits of 2D
   mesh-slice heuristics.
2. **Unbounded XML/facet allocation** in the Python `.3mf` / `.stl` fallback
   parsers (`ET.fromstring` on the entire `.model` payload and intermediate
   `raw_triangles` lists), risking excessive memory usage on meshes exceeding
   100,000 triangles or malformed compressed archives.
3. **No structured opt-in mapping** from `inspect_stl_slices` results into the
   canonical per-project `VerificationLogStore` (`walter_docs/verification.json`
   and `VERIFICATION.md`).

## Decision

1. **Reusable-tool surface (zero new core MCP tools):**
   - Expose `inspect_stl_slices` exclusively through the `stl_slice_inspector`
     entry in `walter_tools/registry.json`, executed via `run_reusable_tool`.
   - Core MCP tool count remains unchanged (76) and `--toolsets local` remains
     at 16 tools.
2. **Input/output contract (`inspect_stl_slices`):**
   - Requires exactly one of `file_path` (`.stl` or `.3mf`) or `object_name`
     (live FreeCAD object); `export_mesh_path` is only valid with `object_name`.
   - Supports axis-aligned (`X`, `Y`, `Z`) or arbitrary `plane` (`point` +
     `normal`) slicing via `offsets_mm`, `step_mm`, or `slice_count` (capped at
     `_MAX_SLICES = 200`).
   - Returns compact JSON with `source`, `plane`, `thresholds`, `slice_count`,
     `anomalous_slice_count`, `truncated_slice_count`, `summary`
     (`pass_checks`, `total_open_breaks`, `total_non_manifold_junctions`,
     `total_self_intersections`, `global_min_wall_thickness_mm`), bounded
     `top_anomalies`, `slices`, `rendered_pngs` (file paths only when
     `render_anomalous_png=true`), and `limitations`.
   - Default `render_anomalous_png=false` keeps the response strictly text/JSON.
3. **Memory bounds and streaming mesh parsing:**
   - Enforce explicit caps in `walter_bridge/mesh_slices.py`:
     `_MAX_MESH_FILE_BYTES = 256 MiB`, `_MAX_3MF_XML_BYTES = 256 MiB`
     (checked both against ZIP metadata and during streaming reads via
     `_BoundedReader`), and `_MAX_FACETS = 2,000,000`.
   - Parse 3MF `.model` XML with streaming `ET.iterparse` and immediate element
     clearing/removal so peak XML tree memory stays bounded on >100k-triangle
     files.
   - Weld triangle vertices incrementally with `_MeshWelder` in both STL and
     3MF paths without allocating intermediate `raw_triangles` lists.
   - Reject oversized FreeCAD `Mesh.read` payloads via `mesh.CountFacets` before
     materializing `mesh.Topology` into Python lists.
4. **Opt-in `VerificationLogStore` recording (`record_verification`):**
   - Add optional boolean parameter `record_verification` (default `false`,
     validated strictly as a boolean). It is not echoed inside the returned
     tool dict, preserving `returns.additionalProperties: false` in
     `walter_tools/registry.json`.
   - Return the active saved document's `file_path` from the bridge's
     `run_reusable_tool` handler when present and not already set by the tool.
   - Provide `build_slice_verification_payload(result, part_ref=...)` mapping
     results to `VerificationLogStore` (`check_type="dfm"`,
     `source="auto:stl_slice_inspector"`):
     - `"pass"` when `summary.pass_checks` is `true`;
     - `"fail"` when `source.is_solid` is `false` or any open break,
       non-manifold junction, or self-intersection is detected;
     - `"warning"` for watertight/manifold meshes with thin-wall-only anomalies.
   - Defect severities map `NON_MANIFOLD_JUNCTION` to `"critical"`,
     `OPEN_CONTOUR_BREAK` / `SELF_INTERSECTION` to `"major"`, and
     `THIN_WALL_OR_BRIDGE` to `"warning"`, capped at 50 defects.
   - In `walter_mcp/tools/core.py`, only when `tool_id == "stl_slice_inspector"`
     and `params.get("record_verification") is True`, invoke
     `_auto_record_stl_slice_verification(...)`. If the active document is
     unsaved, attach `verification_log_warning` without failing the inspection.
5. **Explicit heuristic limitations:**
   - Wall thickness is estimated in the 2D slice plane only; sloped walls angled
     at $\theta$ from the slice normal appear thicker by a factor of
     $1 / \cos(\theta)$.
   - `stl_slice_inspector` does **not** replace `audit_geometry` (`BOPCheck`),
     `audit_dfm` (parametric FDM rules), `slice_for_3d_printing` (OrcaSlicer
     toolpaths/supports/print time), or `capture_viewport` (final 3D visual
     QA).

## Alternatives Considered

- **Promote `inspect_stl_slices` to a core MCP tool:** Rejected to preserve the
  76-tool MCP core budget and keep `--toolsets local` focused at 16 tools.
- **Record every `stl_slice_inspector` call automatically:** Rejected because
  exploratory slice checks against arbitrary external meshes or scratch exports
  should not pollute `walter_docs/VERIFICATION.md` unless opted in via
  `record_verification=true`.
- **Use a separate `check_type` in `VerificationLogStore`:** Rejected to avoid
  changing the existing `VERIFICATION_CHECK_TYPES` schema (ADR-0073); FDM slice
  diagnostics fit cleanly under `check_type="dfm"` with
  `source="auto:stl_slice_inspector"`.

## Consequences

- **Positive:** Safe bounded-memory parsing for >100k-triangle STL/3MF files,
  opt-in auditable persistence in `walter_docs/VERIFICATION.md`, zero MCP tool
  bloat, and documented heuristic boundaries.
- **Negative / Trade-offs:** Recording verification results requires a saved
  `.FCStd` document; calls on unsaved documents succeed with a
  `verification_log_warning`.
- **Mitigations:** `run_reusable_tool` propagates the active document
  `file_path` directly from the bridge without an extra RPC round-trip.

## Verification & Acceptance Checks

- `tests/unit/test_stl_slice_inspector.py`: payload mapping (`pass`, `fail`,
  `warning`), opt-in `record_verification` writing to `VerificationLogStore`,
  unsaved-document warning behavior, invalid non-boolean rejection, streaming
  >100k-triangle 3MF parsing, XML/facet limit enforcement, and `source_sha256`
  registry verification.
- `walter_tools/tests/test_stl_slice_inspector.py`: headless `freecadcmd` check
  for `record_verification` and saved-document `file_path` propagation.
- `uv run pytest tests/unit/ -q --tb=line`,
  `python3 scripts/check_adr_append_only.py`, and
  `./scripts/verify_local.sh --summary`.
