# ADR-0037: Project-Local Transferable Engineering Memory

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_mcp`, `tests`, `skills`, `docs`

## Context

W.A.L.T.E.R. already keeps the live FreeCAD DAG as the source of truth and
writes host-local request telemetry to its MCP audit log. Neither location
provides portable, durable engineering context for another AI agent, model, or
engineer joining the same CAD project.

Project-level decisions such as manufacturing constraints, approved
fasteners, fit intent, preferred workflows, and named engineering
requirements must survive model-specific AI sessions without relying on a
vendor memory service. They must remain inspectable and editable with normal
project files.

## Decision

The MCP process owns a project-local, append-oriented Markdown file at
`.walter/project-memory.md`. Its project root is the MCP process working
directory, which the FreeCAD panel sets to the saved document's directory,
or `WALTER_PROJECT_ROOT` when explicitly configured.

Two strict MCP tools expose the file:

- `get_project_memory` returns the current UTF-8 Markdown content and metadata.
- `append_project_memory` appends one timestamped `constraint`, `decision`,
  `note`, `preference`, or `workflow` entry.

Entries are limited and the complete file is bounded. The store rejects
symlinks, non-file targets, invalid UTF-8, category errors, and common secret
or credential patterns. Writes use append mode, and the MCP audit summarizes
memory content by length and SHA-256 instead of duplicating it.

The live FreeCAD DAG remains the sole source of truth for geometry and
parameters. Project memory stores only durable context; it must not store
generated geometry, transient conversation history, secrets, or credentials.
The host-local MCP audit trail remains a separate observability mechanism.

Agents read project memory before resumed or multi-step work and append only
engineer-confirmed durable facts. Engineers may read, edit, review, and
version the Markdown file like any other project artifact.

## Alternatives Considered

- **Vendor or IDE memory:** Rejected because it is not portable across models,
  agents, engineers, or repository copies.
- **Embed memory in the FCStd:** Rejected because project decisions would
  become difficult to review in text diffs and FreeCAD object state would be
  overloaded with non-geometric prose.
- **Reuse the MCP audit log:** Rejected because audit telemetry is
  host-local, request-oriented, bounded by rotation, and may contain tool
  timing rather than confirmed engineering decisions.
- **JSON-only storage:** Rejected because human review and manual transfer
  should not require a decoder.

## Consequences

- **Positive:** Project context is portable, human-readable, model-neutral,
  and versionable.
- **Positive:** AI memory is separated from the FreeCAD model and request
  telemetry.
- **Negative / Trade-offs:** A bounded Markdown file needs intentional
  curation and can be edited outside MCP.
- **Mitigations:** Append-oriented tooling, schema limits, secret-pattern
  rejection, symlink rejection, clear curation instructions, and regular Git
  review.

## Verification & Acceptance Checks

- `pytest tests/unit/test_project_memory.py` verifies initialization,
  append/read behavior, permissions, limits, symlink rejection, and secret
  rejection.
- `pytest tests/unit/test_client_server.py` verifies the strict MCP tool
  contracts and instructions.
- `pytest tests/unit/` verifies project memory, audit redaction, and existing
  MCP behavior together.
