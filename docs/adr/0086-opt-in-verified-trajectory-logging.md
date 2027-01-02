# ADR-0086: Opt-In Verified Trajectory JSONL Logging and Privacy Scrubbing

- **Status:** Accepted
- **Date:** 2027-01-02
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_mcp`, `tests`, `docs`

## Context

W.A.L.T.E.R. already records raw MCP activity in `mcp-audit.jsonl`, bounded bridge results in `mcp-results.jsonl`, and structured per-project checks in `walter_docs/verification.json`. However, those streams cannot be used directly for evaluating local models or building clean regression datasets because:

1. Raw audit logs mix incomplete/failing runs, rollbacks, and unverified mutations with successful workflows.
2. Audit and result records can contain absolute local paths (`/home/<user>/...`, `/tmp/...`), hostnames, `process_id`, external `file_path` values, binary/base64 payloads, or accidental secret substrings.
3. Trajectory export must be strictly opt-in and add zero new MCP tools so the `--toolsets local` budget stays unchanged.

Note: ADR-0085 is already assigned to streamlined decision log recording; this decision is recorded as ADR-0086.

## Decision

1. **Opt-in by default (disabled unless requested):**
   - Add `walter_mcp/trajectory.py` providing `is_trajectory_export_enabled()`, `export_verified_trajectories()`, `export_if_enabled()`, and the CLI subcommand `walter trajectory export --verified-only` (also reachable as `walter mcp trajectory export --verified-only`).
   - Environment flags `WALTER_TRAJECTORY_EXPORT` and `WALTER_TRAJECTORY_LOG` default to disabled; only explicit truthy values (`1`, `true`, `yes`, `on`) enable automatic export.
   - Zero new MCP tools or wire-protocol changes are introduced.

2. **Public read-only audit helpers:**
   - Add `McpAuditLog.read_all_records(include_rotated=True)` and `McpAuditLog.read_all_results(include_rotated=True)` in `walter_mcp/audit.py` without changing the existing audit/result format.

3. **Verified-only stitching contract (`schema_version: 1`):**
   - Stitch `mcp-audit.jsonl` + `mcp-results.jsonl` by `trace_id` and correlate `walter_docs/verification.json` entries by `trace_id`, `state_revision`, or episode timestamp window.
   - Group `mcp_tool_call` events into candidate episodes by `(process_id, gap_bucket)`.
   - By default (`verified_only=True`), discard any episode that ends in a non-`ok` status, lacks a passing geometry audit, has a failing DFM/STL-slice/`verification.json` gate, has unresolved sketch `DoF > 0`, or reports `interference_mm3 > 1e-6`.
   - Record `verified_gate`, `metrics` (`turn_count`, `tool_call_count`, `rollback_count`, `python_escape_count`, `reusable_tool_calls`), and sanitized `steps`.

4. **Mandatory privacy and secret scrubbing:**
   - Normalize `project_root` → `<PROJECT_ROOT>`, home directories (`/home/<user>`, `/Users/<user>`, `C:\Users\<user>`) → `<HOME>`, temporary directories → `<TMP>`, and hostnames → `<HOST>`.
   - Omit `process_id`, external absolute `file_path`/`raw_file_path` outside `project_root`, and replace base64/image payloads with `[OMITTED_BINARY]`.
   - Reuse `_SECRET_PATTERN` from `walter_mcp.project_memory` and `_SENSITIVE_KEYS` from `walter_mcp.audit`, plus Bearer token detection. Redact matches to `[REDACTED]` by default, or drop the entire episode when `--strict-secrets` is set.
   - Write exported JSONL files with `0o600` permissions via atomic temp-file replacement.

## Alternatives Considered

- **Option A: Export directly from `AuditMiddleware` on every MCP call.** Rejected because live calls cannot know upfront whether the episode ends with a passing audit, and always-on trajectory logging violates the opt-in privacy requirement.
- **Option B: Expose a new MCP tool for trajectory export.** Rejected to keep the core MCP tool count and `--toolsets local` budget unchanged.

## Consequences

- **Positive:** Clean, reproducible, privacy-scrubbed JSONL dataset of verified CAD episodes; zero overhead when disabled; zero impact on MCP tool budgets or live FreeCAD undo/threading invariants.
- **Negative / Trade-offs:** Offline stitching relies on heuristics (idle time gap + `process_id`) to group tool calls into episodes; un-audited sessions are conservatively discarded when `--verified-only` is active.
- **Mitigations:** Make `--episode-gap-seconds`, `--require-all-gates`, `--include-unverified`, and `--strict-secrets` explicit CLI options.

## Verification & Acceptance Checks

- `uv run pytest tests/unit/test_trajectory_export.py tests/unit/test_cli_launcher.py tests/unit/test_cli_help.py tests/unit/test_codemap.py -q --tb=line`
- `uv run pytest tests/unit/ -q --tb=line`
- `./scripts/verify_local.sh --summary`
