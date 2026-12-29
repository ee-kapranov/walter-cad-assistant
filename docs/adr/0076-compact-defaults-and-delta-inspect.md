# ADR-0076: Compact Query Defaults, Delta Document Inspection, and Grouped DFM Audit

- **Status:** Accepted
- **Date:** 2026-12-29
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `scripts`, `docs`

## Context

ADR-0074 introduced opt-in `compact=true` payloads and `query_mcp_result` filtering to reduce MCP output bloat. In practice, callers still frequently omit `compact` and receive verbose DAG relationship lists, unrounded floats, full audit payloads, or repeated full `inspect_document` snapshots between sequential turns, and `audit_dfm` can return dozens of repeated violation dicts for the same rule on tessellated or patterned parts.

## Decision

1. **Default `compact=True` for high-volume read queries**:
   - `query_document`, `query_sub_elements`, and `query_mcp_audit` now default to `compact=True` at both the MCP tool layer (`walter_mcp/server.py`) and the underlying query implementations (`walter_bridge/inspector.py`, `walter_bridge/dispatcher.py`, `walter_mcp/audit.py`).
   - Full verbose payloads remain available by explicitly passing `compact=False`.
2. **Delta inspection via `inspect_document(since_revision=...)`**:
   - `RevisionObserver` retains a bounded per-document history (last 32 revisions) of per-object summaries, lightweight content fingerprints, and dirty object names touched during both human edits and `managed_write` transactions.
   - `inspect_document(since_revision=N)` returns a compact empty delta (`delta: True, changed: False, added: [], modified: [], removed: []`) when `N == state_revision`.
   - When `N < state_revision` and a baseline snapshot exists, it returns `added`, `modified`, and `removed` object summaries plus `parameter_sets` only for changed objects.
   - When `N` is ahead of `state_revision` or no baseline snapshot is retained, it falls back cleanly to a full snapshot with `delta: False`, `changed: True`, and `delta_fallback_reason`.
   - `BridgeDispatcher._execute_write` snapshots both the pre-write revision (if missing) and post-write revision so delta queries work immediately after the first mutation.
3. **Grouped DFM violations via `audit_dfm(..., compact: bool = True)`**:
   - The MCP `audit_dfm` tool defaults to `compact=True`, while keeping the underlying bridge RPC call uncompacted (`compact=False` default on the bridge) so `WalterClient` archives the full flat `violations` list in `mcp-results.jsonl` and `_auto_record_verification` inspects every defect.
   - When `compact=True`, `audit_dfm` groups `violations` by `(code, severity)` with `count`, sorted `object_names`, and up to 3 rounded `examples`, preserving `violation_count`, adding `rule_count`, and attaching `result_id` (plus a `query_mcp_result` hint when any rule exceeds 3 items).
   - Passing `compact=False` returns the full flat `violations` list. The bridge `audit_dfm` RPC also accepts `compact: bool` for direct callers.
   - `"violations"` is added to `_INLINE_LIST_KEYS` so large `compact=False` DFM outputs remain protected by the inline byte budget.

## Alternatives Considered

- **Option A: Keep `compact=False` defaults and rely solely on `server.instructions`** — Rejected because default tool calls remained unnecessarily verbose and consumed extra context tokens on every session.
- **Option B: Send `compact=True` over the bridge RPC from `walter_mcp` for `audit_dfm`** — Rejected because that would prevent `mcp-results.jsonl` from archiving the full flat violation list for follow-up `query_mcp_result` inspection and truncate `_auto_record_verification` defect counts.
- **Option C: Store unbounded revision snapshots in `RevisionObserver`** — Rejected to prevent unbounded memory growth in long-running FreeCAD sessions; capping at 32 revisions covers normal multi-turn co-editing with clean fallback.

## Consequences

- **Positive:** Lower default token usage across `query_document`, `query_sub_elements`, `query_mcp_audit`, `inspect_document`, and `audit_dfm`; full flat data remains one parameter (`compact=False`) or `query_mcp_result` call away.
- **Negative / Trade-offs:** Breaking default change for any caller expecting verbose `Parents`/`Children`, full audit rows, or flat `violations` without passing `compact=False`; modest bounded memory footprint in `RevisionObserver` (up to 32 revision snapshots per open document).
- **Mitigations:** `compact=False` preserves the exact prior schema; missing/stale delta baselines fall back cleanly to full snapshots.

## Verification & Acceptance Checks

- `uv run pytest tests/unit/ -q --tb=line`
- `uv run ruff check walter_bridge walter_mcp walter_tools knowledge tests scripts`
- `python3 scripts/check_adr_append_only.py`
- `python3 scripts/gen_codemap.py --check`
- `./scripts/verify_local.sh --summary`
