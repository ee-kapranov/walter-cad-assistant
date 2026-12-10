# ADR-0040: Bounded Topology, Result Retrieval, and MCP Approval Metadata

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0032](0032-local-mcp-audit-trail.md), [ADR-0039](0039-typed-read-only-project-queries.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs`

## Context

ADR-0039 removed ad-hoc Python for object/property inspection and audit
filtering, but a review found remaining capability gaps:

- native FEM and feature workflows still needed `FaceN` and `EdgeN` discovery;
- sanitized audit events linked to result summaries rather than bounded
  structured outputs;
- project memory could only be returned as a whole Markdown blob;
- external filesystem exports were treated like retry-safe read operations;
- most MCP tools did not expose approval-oriented `ToolAnnotations`.

These gaps could again lead an agent to parse local step, transcript, or model
files outside the audited MCP path.

## Decision

1. `query_sub_elements` provides bounded, paginated topology queries for one
   live object. Supported selectors cover Face/Edge/Vertex kind, geometry kind,
   area, length, face normal direction/alignment, bounds, center of mass, and
   stable native sub-element names. Results explicitly use object-shape
   coordinates.
2. W.A.L.T.E.R. persists bounded sanitized bridge results in a local
   permission-restricted result store. Audit events record a `result_id`;
   `get_mcp_result` retrieves a result by result ID, trace ID, or bridge request
   ID. Oversized records are represented by byte size, digest, and summary.
3. `query_project_memory` parses only typed durable entries and supports bounded
   category, text, timestamp, and pagination filters.
   `get_project_memory` and `query_project_memory` are strictly non-mutating:
   a missing memory file returns `exists=false` and is created only by
   `append_project_memory`.
4. `inspect_document` and `query_document` are bounded. `query_document`
   serializes only requested semantic fields, and selected property/expression
   filters apply during serialization.
5. Export methods remain live-bridge operations but are journaled as external
   filesystem side effects rather than retry-safe reads or live CAD mutations.
   They receive request IDs and deadlines but do not open FreeCAD model
   transactions.
6. Every MCP tool publishes `ToolAnnotations` derived from an explicit
   read-only, external-side-effect, idempotent, and destructive taxonomy.
   Snapshot/export/save/project-memory side effects are never advertised as
   read-only merely because they do not mutate the live DAG.
7. A timed-out journaled operation remains outcome-unknown. The agent must use
   `get_request_status` or `get_mcp_result`; it must not retry a write or export
   blindly.
8. Agents use typed MCP queries for topology, historical results, and project
   memory. Missing typed capabilities must be reported instead of bypassed with
   generated Python, shell parsing, or direct local file reads.

## Alternatives Considered

- **Store complete MCP payloads in the audit log:** Rejected because results
  can be large, contain images, and duplicate model metadata.
- **Expose semantic snapshot files as read-only resources:** Rejected because
  agents would still need client-side parsers and results would lag the live
  DAG.
- **Retry exports after disconnect:** Rejected because overwrite-capable
  filesystem actions have uncertain outcomes and are not safe idempotent calls.
- **Rely on tool names for approval policy:** Rejected because MCP hosts need
  machine-readable annotations and names alone cannot distinguish side effects.

## Consequences

- **Positive:** FEM/DFM topology lookup, prior structured result recovery, and
  durable memory lookup no longer require generated client-side code.
- **Positive:** Host confirmation can consistently distinguish read-only calls,
  CAD mutations, and external filesystem effects.
- **Positive:** Result and memory payloads are bounded, sanitized, and paginated.
- **Negative / Trade-offs:** Tool metadata and query schemas must evolve when new
  side-effect classes or topology fields are introduced.
- **Mitigations:** Strict lists and numeric bounds, result-size truncation,
  redaction, local `0600` result storage, request journaling, focused tests, and
  explicit uncertainty recovery.

## Verification & Acceptance Checks

- Unit tests validate topology filters, bounded semantic serialization,
  memory query pagination, result retention/redaction, strict schemas, and
  complete MCP approval annotations.
- Headless FreeCAD tests validate native Face/normal/area queries.
- `pytest tests/unit/`, Ruff, ADR append-only checks, generated site-data
  checks, and available headless FreeCAD tests pass.
