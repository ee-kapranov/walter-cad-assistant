# ADR-0084: End-to-End Subagent and Role Visibility

- **Status:** Accepted
- **Date:** 2027-01-01
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** _(None)_
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs`

## Context

W.A.L.T.E.R. separates CAD work into isolated Antigravity custom subagents (`walter-builder`, `walter-qa`, `walter-technologist`, `walter-fem`, `walter-drafter`, `walter-reverse-engineer`) backed by role-restricted `walter mcp --role <role>` processes. Previously, neither the MCP audit trail nor the FreeCAD bridge/dock HUD propagated or displayed which subagent or role executed a request. Short subagent calls (<500 ms) also returned `AgentStatus` to `idle` between dock panel timer polls, leaving engineers unable to verify in FreeCAD or audit queries whether specialized subagents were running. Additionally, `walter-qa` and `walter-technologist` share `--role qa_readonly`, so role alone could not distinguish them.

## Decision

1. **Optional immutable agent identity on `walter.hello` (Protocol v2 backward-compatible):**
   - Add `normalize_agent_identifier()` in `walter_mcp/toolsets.py` (`^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`).
   - Add `--agent-name` / `WALTER_AGENT_NAME` in `walter_mcp/cli.py` and set `WALTER_AGENT_NAME` in each subagent manifest under `skills/agents/` (keeping `--role qa_readonly` unchanged for `walter-qa` and `walter-technologist`).
   - `walter_mcp/server.py` defaults `_MCP_AGENT_NAME` to `WALTER_AGENT_NAME`, falling back to `_MCP_ROLE_ID` or `"direct"`. `WalterClient.__init__` keeps `agent_role=None, agent_name=None` defaults for backward compatibility.
   - `walter_bridge/server.py` validates optional `agent_role` and `agent_name` on `walter.hello`, rejects changes after the handshake completes, passes them to `BridgeDispatcher.submit()`, and echoes them when present (`BridgeHelloResponse`).
2. **Bridge status and transaction attribution:**
   - Extend `AgentStatus` (`walter_bridge/status.py`) with `agent_name`, `agent_role`, `last_agent_name`, and `last_agent_role`. Returning to `idle` or TTL expiry clears active fields while preserving `last_agent_*` so fast subagent calls remain visible.
   - Stamp `agent_role` and `agent_name` onto `QueuedCall`, `active_requests`, `_recent_transactions` (committed and aborted), `paused_edit_mode`, `set_agent_status`, and background FEM job status updates.
   - Include `capture_viewport` in `_inferred_status` as `"inspecting"`.
3. **FreeCAD dock HUD and activity formatting:**
   - Add `WalterAgentStatusAgent` label to `WalterDockPanel` showing `[<agent>]` while active or `Last: <agent>` while idle.
   - Prefix `format_ai_activity` and `format_active_ai_activity` with `[<agent>]` and append `agent=`/`role=` metadata to tooltips when present; keep existing strings unchanged when absent.
4. **MCP audit trail attribution and filtering:**
   - Stamp `agent_role` and `agent_name` on `McpAuditLog` records, add `agent_counts` to `get_mcp_audit_summary`, and add optional `agent_names` / `agent_roles` filters plus compact fields in `query_mcp_audit`.

ADR-0084 is assigned directly after ADR-0083 (`0083-spatial-coordinate-frames-and-distance-queries.md`) on `master`, avoiding collision with in-flight ADR numbering on other branches.

## Alternatives Considered

- **Option A:** Bump `PROTOCOL_VERSION` to `"3"` and require `agent_name` on every `walter.hello`. Rejected because it breaks existing external MCP clients and tests unnecessarily when optional fields are fully backward-compatible.
- **Option B:** Infer subagent identity purely from `--role`. Rejected because `walter-qa` and `walter-technologist` both use `--role qa_readonly` for hard read-only locking.

## Consequences

- **Positive:** Engineers can immediately see in FreeCAD's live HUD, Recent AI Changes list, and `query_mcp_audit` / `get_mcp_audit_summary` whether work was performed by a specialist subagent or a direct unscoped MCP session.
- **Negative / Trade-offs:** Minor additive fields on `walter.hello`, `AgentStatus.snapshot()`, `recent_transactions`, and audit JSONL events.
- **Mitigations:** All new fields are optional; legacy formatting is preserved when identity metadata is omitted; Qt main-thread marshaling, atomic `WALTER:` undo, `BUSY_IN_EDIT_MODE`, and `qa_readonly` locks remain unchanged.

## Verification & Acceptance Checks

- `uv run pytest tests/unit/ -q --tb=line`
- `./scripts/verify_local.sh --summary`
