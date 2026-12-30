# ADR-0079: Batched Compact Queries, Minified Read Outputs, and Write Shape Summaries

- **Status:** Accepted
- **Date:** 2026-12-30
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs`

## Context

Session telemetry across recent multi-document FreeCAD assembly workflows showed repeated `query_document` bursts (e.g., 10 calls across 4 turns) driven by five compounding causes:

1. `_apply_inline_budget` only minified read-only MCP JSON responses *after* the pretty-printed string exceeded `DEFAULT_MAX_INLINE_BYTES` (~8.5 KB), wasting ~31% of inline payload bytes on indentation whitespace.
2. `compact=True` `query_document` responses still emitted redundant `Label == Name`, empty `properties`/`expressions`, derivable `bounding_box.{x,y,z}_length`, and default/sentinel sketch constraint keys (`isDriving: true`, `isActive: true`, `isInVirtualSpace: false`, `name: null`, `-2000` sentinels).
3. Callers inspecting multi-sketch or multi-document assemblies had no `sketch_dimensions` projection, no `only_with_expressions` filter, and no way to batch multiple documents or field sets in one RPC call.
4. `NO_ACTIVE_DOCUMENT` errors omitted currently open document names, causing blind retry turns (e.g., `ControlCap` vs `ControlCap1`).
5. Mutating write RPCs returned `object` metadata without shape metrics, prompting an extra post-write `query_document` call after almost every feature edit.

## Decision

1. **Always minify read-only MCP JSON responses under `_apply_inline_budget`**:
   - Remove the early return for pretty-printed payloads `<= limit_bytes` while keeping `WALTER_MAX_INLINE_BYTES=0` as an explicit disable switch and preserving archival + binary-search trimming for oversized responses.
2. **Tighten `query_document(..., compact=True)` while preserving ADR-0051 metadata tagging and `compact=False` compatibility**:
   - Omit `Label` when equal to `Name`, omit empty `properties` / `expressions`, drop derivable `x_length`/`y_length`/`z_length` from `shape.bounding_box`, and run `compact_sketch_payload` on `sketch` payloads before rounding floats.
   - Keep `"untrusted_model_metadata": True` on both the top-level envelope and every returned object.
   - Leave `semantic_object` default `fields` unchanged so `export_semantic_snapshot` remains deterministic.
3. **Add `sketch_dimensions` field and `only_with_expressions` filter**:
   - `sketch_dimensions` returns the sketch summary plus only dimensional (`Distance`, `DistanceX`, `DistanceY`, `Radius`, `Diameter`, `Angle`, `Weight`, `SnellsLaw`) or named constraints with minimal keys.
   - `only_with_expressions=True` filters matched objects to those with at least one expression (scoped by `property_names` when supplied).
4. **Add batched multi-doc / multi-field `query_document(queries=[...])` and `open_documents` on `NO_ACTIVE_DOCUMENT`**:
   - `resolve_document` attaches sorted `open_documents` to `NO_ACTIVE_DOCUMENT` error data.
   - `query_document_batch` executes `1..10` sub-queries in one RPC call, rejects mixing `queries` with top-level filters, and isolates per-item `NO_ACTIVE_DOCUMENT` errors so valid sibling queries still succeed.
5. **Attach compact `shape_summary` on mutating write RPC responses**:
   - `BridgeDispatcher._execute_write` attaches rounded `shape_summary` (`bounding_box`, `volume`, `solid_count`, `face_count`, `is_valid` with `>1500` face validity guard) from the mutated `object` (falling back to `body`) without mutating `result["object"]`.

## Alternatives Considered

- **Option A: Remove per-object `untrusted_model_metadata` in `compact=True`** — Rejected to preserve ADR-0051's strict per-object metadata tagging invariant.
- **Option B: Add a separate `query_documents` MCP tool instead of `query_document(queries=[...])`** — Rejected to keep the MCP tool surface compact and preserve existing tool permissions/allowlists.
- **Option C: Fail the entire batch on one missing document** — Rejected because partial `NO_ACTIVE_DOCUMENT` isolation with `open_documents` avoids throwing away valid sibling results.

## Consequences

- **Positive:** Substantially fewer `query_document` round-trips across multi-document assemblies, smaller inline payloads, fewer 8.5 KB spills, and fewer post-mutation verification queries.
- **Negative / Trade-offs:** Callers relying on `Label`, empty `properties`/`expressions`, or `x_length`/`y_length`/`z_length` in `compact=True` queries must pass `compact=False` or use `query_document`'s explicit schema.
- **Mitigations:** `compact=False` preserves the full prior payload; `export_semantic_snapshot` is unaffected.

## Verification & Acceptance Checks

- `uv run pytest tests/unit/ -q --tb=line`
- `uv run ruff check walter_bridge walter_mcp walter_tools knowledge tests scripts`
- `python3 scripts/check_adr_append_only.py`
- `python3 scripts/gen_codemap.py --check`
- `./scripts/verify_local.sh --summary`
