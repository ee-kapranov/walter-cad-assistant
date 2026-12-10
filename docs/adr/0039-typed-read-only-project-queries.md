# ADR-0039: Typed Read-Only MCP Project Queries

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0032](0032-local-mcp-audit-trail.md), [ADR-0037](0037-project-local-transferable-memory.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs`

## Context

An AI client working on a rover project generated multiple ad-hoc `python3 -c`
commands to parse live-model tool output, the MCP audit trail, prior design
notes, and DFM results. Those commands were confirmed in the client UI but ran
outside W.A.L.T.E.R. MCP, so W.A.L.T.E.R. could not audit or constrain them.

The live MCP instructions already forbid direct file and shell inspection, but
the typed read surface did not provide bounded field selection for semantic DAG
data or filtered historical audit lookup. Agents therefore encountered a
capability gap that encouraged generated parsers.

## Decision

1. `query_document` is a read-only bridge and MCP method. It selects objects by
   exact internal Name, TypeId, or bounded text match; returns only selected
   semantic fields; supports property/expression selection; and requires
   bounded pagination. It executes on FreeCAD's Qt main thread through the
   existing dispatcher but does not open a transaction or alter model state.
2. `query_mcp_audit` is a read-only MCP method over the local sanitized audit
   log. It supports bounded filtering by event type, tool, bridge method,
   status, trace ID, timestamp, and contained text, with newest-first
   pagination. It never exposes controlled-Python source and preserves the
   existing redaction boundary.
3. The AI agent must not generate client-side Python, shell parsers, scripts,
   or FreeCAD CLI commands to inspect project data. If a query cannot be
   represented by a typed W.A.L.T.E.R. method, the agent reports the missing
   capability instead of bypassing MCP.
4. Durable design decisions and constraints belong in project memory, not in
   ad-hoc transcript parsing. `execute_freecad_python` remains a backward-
   compatible controlled write escape hatch for explicitly requested,
   engineer-supplied code; it is not a read-only inspection API.
5. Both query methods are idempotent, read-only, bounded, strict-schema, and
   observable through MCP audit records. The existing protocol version remains
   compatible because both additions are optional read methods.

## Alternatives Considered

- **Return complete semantic snapshots for every inspection:** Rejected because
  large projects consume unnecessary context and repeatedly expose unrelated
  properties.
- **Allow generated local Python behind user confirmation:** Rejected because
  confirmation does not restore MCP auditability, schema validation, or the
  live-document execution boundary.
- **Expose unrestricted audit JSON files as MCP resources:** Rejected because
  it invites client-side parsing, lacks typed filtering, and increases the
  chance of exposing model metadata outside the existing bounded result.

## Consequences

- **Positive:** Model and execution data can be inspected without agent-
  generated code or confirmation prompts.
- **Positive:** Field selection and pagination reduce token use and accidental
  disclosure of unrelated model data.
- **Positive:** Every supported query is attributable in the local MCP audit.
- **Negative / Trade-offs:** New data needs require evolving typed query schemas
  rather than improvised one-off parsers.
- **Mitigations:** Strict bounds, stable semantic snapshot serialization,
  redaction, explicit unsupported-field errors, focused tests, and a stop-and-
  report rule for missing query capabilities.

## Verification & Acceptance Checks

- `pytest tests/unit/test_dispatcher.py` verifies live semantic field
  filtering, pagination, and rejection of unsupported/unbounded queries.
- `pytest tests/unit/test_client_server.py` verifies strict MCP schemas,
  read-only annotations, audit filtering, redaction, and timestamp bounds.
- `pytest tests/unit/test_skill_isolation.py` verifies synchronized
  no-AI-generated-code guidance in the skill contract.
- `pytest tests/unit/` and the available headless FreeCAD suite pass.
