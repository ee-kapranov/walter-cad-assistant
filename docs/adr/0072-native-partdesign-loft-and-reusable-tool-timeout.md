# ADR-0072: Native PartDesign Loft and Reusable Tool Timeout Alignment

- **Status:** Accepted
- **Date:** 2026-12-27
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `walter_tools`, `tests`, `docs`

## Context

1. Native FreeCAD `PartDesign::Fillet` only exposes a constant `Radius` (`App::PropertyQuantityConstraint`) and cannot represent smooth variable-radius edge tapers (such as a corner radius transitioning from 15 mm at z = 0 to 6 mm at z = 80). Without a native loft primitive, W.A.L.T.E.R. had to approximate tapered corners with stepped pads.
2. `walter_mcp.server.run_reusable_tool` called `client.call("run_reusable_tool", ...)` without passing a per-call `timeout`, inheriting `WalterClient`'s 10-second default socket timeout and `deadline_ms`. Long-running analysis tools such as `mesh_to_brep_deviation` over dense meshes could finish and commit on FreeCAD's main thread while the MCP client timed out and dropped the JSON response payload.
3. Inside `walter_tools/tools/analysis/mesh_to_brep_deviation.py`, the worst-point check called `max(deviations)` inside the inner sample loop, incurring unnecessary `O(N²)` scans over all collected samples.

## Decision

1. **Add native `add_loft` RPC and MCP tool:**
   - Implement `add_loft` in `walter_bridge/modeling.py` wrapping `PartDesign::AdditiveLoft` (`loft_type="additive"`) and `PartDesign::SubtractiveLoft` (`loft_type="subtractive"`).
   - Require `body_name`, `profile_sketch_name`, non-empty `section_sketch_names`, and `expected_revision`; accept optional `object_name`, `label`, `ruled`, `closed`, `refine`, and `doc_name`.
   - Enforce all existing PartDesign invariants: every sketch must belong to `body_name`, be unique across profile and sections, solve to `DoF == 0`, rebase any existing dress-up tail cleanly, satisfy single-solid validation, hide consumed sketches, and execute inside an atomic `WALTER:` undo transaction with `BUSY_IN_EDIT_MODE` and `expected_revision` guards.
   - Register `add_loft` in `walter_bridge/dispatcher.py`, `walter_bridge/runtime.py`, `walter_mcp/client.py`, `walter_mcp/toolsets.py` (`PARTDESIGN`), and `walter_mcp/server.py`.
2. **Align `run_reusable_tool` timeout with `deadline_ms`:**
   - Add optional `timeout_seconds: float = 60.0` (validated `1 <= timeout_seconds <= 235`) to `walter_mcp.server.run_reusable_tool`.
   - Forward `timeout=min(240.0, timeout_seconds + 5.0)` to `client.call(...)` without leaking `timeout_seconds` into the bridge parameter object, so both the client socket timeout and bridge `deadline_ms` stay aligned (consistent with `run_fem_analysis`).
   - Keep `run_reusable_tool` blocked in read-only mode per ADR-0071.
3. **Eliminate `O(N²)` maximum tracking in `mesh_to_brep_deviation`:**
   - Track `max_deviation` in `O(1)` per sample while preserving the exact parameter schema, return schema, and `source_sha256` verification in `walter_tools/registry.json`.

## Alternatives Considered

- **Option A:** Expose variable-radius fillets via `execute_freecad_python` or raw B-Rep shapes — rejected because FreeCAD's native `PartDesign::Fillet` does not support variable radii directly and dumb shapes violate native-first modeling invariants.
- **Option B:** Increase `WalterClient`'s global default timeout from 10 seconds to 60+ seconds — rejected because fast queries and disconnects should still fail promptly; per-call timeouts keep `deadline_ms` accurate for long-running tools only.
- **Option C:** Make `run_reusable_tool` read-only for analysis tools — rejected to preserve ADR-0071's strict read-only lock boundary.

## Consequences

- **Positive:** Smooth native parametric corner tapers and transitions are now supported in `PartDesign::Body`; reusable analysis tools no longer drop committed JSON payloads at 10 s; `mesh_to_brep_deviation` avoids `O(N²)` overhead.
- **Negative / Trade-offs:** Adds one new MCP tool (`add_loft`) and requires restarting a live FreeCAD/MCP session to load updated modules.
- **Mitigations:** Tool schemas remain strict, existing `run_reusable_tool` callers remain backwards-compatible because `timeout_seconds` is optional, and `mesh_to_brep_deviation` keeps its exact schema and updated SHA-256.

## Verification & Acceptance Checks

- `uv run pytest tests/unit/ -q` (includes `test_next_gen.py`, `test_client_server.py`, and `test_mcp_run_reusable_tool_forwards_timeout`)
- `uv run ruff check walter_bridge walter_mcp walter_tools knowledge tests scripts`
- `python3 scripts/check_adr_append_only.py`
- Headless FreeCAD 26.3 tests covering `tests/headless/test_native_modeling.py::test_native_additive_and_subtractive_loft_preserve_one_solid`, `walter_tools/tests/test_mesh_analysis_tools.py`, and `walter_tools/tests/test_seed_tools.py`
