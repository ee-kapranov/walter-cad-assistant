# ADR-0032: Local MCP Audit Trail

- **Status:** Accepted
- **Date:** 2026-12-05
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_mcp`, `tests`, `docs`

## Context

W.A.L.T.E.R. exposes both a schema-validated stdio MCP surface and a separate
loopback JSON-RPC bridge. The FreeCAD panel records model-changing bridge
transactions, but it does not explain which MCP tools an AI client requested,
whether validation failed before reaching FreeCAD, or whether a call was
retried after a reconnect.

An MCP server cannot observe file, shell, IDE, or Python actions performed
directly by an AI client outside the MCP process. Audit output must preserve
that observability boundary rather than claiming complete workstation tracing.

## Decision

The MCP process writes a local append-only JSONL audit trail with schema version
1. It records all inbound MCP requests through middleware and every transmitted
bridge frame in `WalterClient`.

Event types are:

- `mcp_request` for general protocol traffic;
- `mcp_tool_call` for MCP tool invocations;
- `mcp_resource_read` for MCP resource reads;
- `bridge_call` for actual loopback JSON-RPC calls.

Each record contains a unique event ID, UTC timestamp, process ID, method or
tool name, status, duration, and a bounded summary of arguments or results.
Records produced by one MCP request share a trace ID across every bridge frame,
including reconnect handshakes and retries.
Sensitive field names are redacted. Controlled-Python source is represented by
length and SHA-256 rather than copied. Image and binary result payloads are
summarized rather than duplicated.

The default path is
`$XDG_STATE_HOME/walter-cad/mcp-audit.jsonl` or
`~/.local/state/walter-cad/mcp-audit.jsonl`. `WALTER_AUDIT_LOG` overrides or
disables logging, and `WALTER_AUDIT_MAX_BYTES` controls bounded rotation. The
active file is created with mode `0600`.

A read-only `get_mcp_audit_summary` tool exposes aggregate counts and recent
sanitized events. The audit contract explicitly reports external AI file reads
as not observable by the MCP server. Full client-side or process tracing
requires hooks in the AI client, sandbox, or operating system.

The audit layer does not alter the bridge protocol, MCP tool result schema, or
transaction semantics.

## Alternatives Considered

- **Log only Bridge transactions:** Rejected because schema failures, tool
  discovery, and retries would remain invisible.
- **Log complete request and response payloads:** Rejected because images,
  snapshots, and controlled Python could make the log large and expose model or
  credential content unnecessarily.
- **Claim direct file-read coverage by instruction alone:** Rejected because
  MCP instructions constrain compliant agents but cannot observe out-of-process
  file tools.

## Consequences

- **Positive:** Engineers can correlate AI intent with actual FreeCAD calls and
  diagnose validation, connectivity, timeout, and retry failures.
- **Positive:** Audit records are local, bounded, permission-restricted, and
  exclude large payload copies.
- **Negative / Trade-offs:** Audit persistence adds local I/O to each MCP and
  bridge request and stores model metadata such as names and paths.
- **Negative / Trade-offs:** The audit cannot prove absence of direct file or
  shell access outside MCP.
- **Mitigations:** Rotation, redaction, payload summaries, `0600` permissions,
  disable/override environment variables, and explicit observability limits in
  the summary response and user guide.

## Verification & Acceptance Checks

- `pytest tests/unit/test_client_server.py` verifies MCP tool/resource and bridge
  events, code/secret redaction, observability limits, strict tool schemas, and
  `0600` file mode.
- `pytest tests/unit/` verifies the audit middleware and client do not change
  existing MCP or bridge behavior.
