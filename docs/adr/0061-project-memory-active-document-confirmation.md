# ADR-0061: Active-Document Project Memory Confirmation

- **Status:** Accepted
- **Date:** 2026-12-19
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs`

## Context

Project memory could be written from the MCP process working directory or an
explicit caller-supplied project path. That path did not prove that the memory
belonged to the model currently active in FreeCAD and could send durable
engineering context to an unrelated repository folder. The append operation
also had no explicit path-confirmation step for the engineer.

## Decision

1. Project-memory writes inspect the live active FreeCAD document and derive
   their project from its saved `.FCStd` path. A caller cannot substitute an
   unrelated working directory or project directory for an append.
2. For a normal document outside a recognized multi-file CAD subfolder, the
   project root is the active document's directory. Documents below
   `00_master`, `01_parts`, `02_subassemblies`, `03_assemblies`, `04_drawings`,
   `05_fem`, or `90_library_cots` retain that recognized shared CAD project root.
   Ancestor `.git` or `.walter` markers alone do not redirect memory away from
   the active file's directory.
3. Canonical memory remains under `.walter/project_memory.json` with the
   generated `.walter/MEMORY.md` view.
4. `append_project_memory` is a two-phase write. The first call performs no file
   mutation and returns the exact active document path, derived document
   reference, project directory, memory path, and one-time expiring
   `confirmation_token`. The agent must show that path and ask the engineer to
   confirm it.
5. A second call with the token may append only when the active document and the
   staged category, content, document reference, and memory path still match.
   A token is single-use and expires after ten minutes.
6. Read-only project-memory APIs retain explicit project or document selection.
   Unsaved active documents cannot receive project memory.

## Alternatives Considered

- **Trust the MCP working directory:** Rejected because the IDE repository may
  be unrelated to the active FreeCAD file.
- **Accept a caller-provided project path alone:** Rejected because it does not
  bind the write to the live active document.
- **Write immediately and report the path afterward:** Rejected because a
  wrong location is discovered only after mutation.

## Consequences

- **Positive:** Durable intent follows the active model and wrong-folder writes
  are prevented before disk mutation.
- **Positive:** Engineer approval is explicit, auditable, and bound to a stable
  staged entry.
- **Negative / Trade-offs:** Project-memory append requires one additional MCP
  round trip and transient host-local confirmation state.
- **Mitigations:** Tokens are short-lived and one-time; active-document and
  staged-entry identity are checked again before append.

## Verification & Acceptance Checks

- `pytest tests/unit/test_project_memory.py tests/unit/test_client_server.py`
  verifies active-file targeting, no-write staging, exact-path confirmation,
  and stale active-document rejection.
- `uv run ruff check` verifies the changed Python modules and tests.
- `uv run python scripts/check_adr_append_only.py` verifies ADR immutability.

## Append-Only Log

- 2026-12-27: Storage path updated by ADR-0073 to
  `<project_root>/walter_docs/decisions.json` and `DECISIONS.md` (with read
  fallback for legacy `.walter/project_memory.json`). Active-document targeting
  and two-phase path confirmation remain unchanged.
- 2027-01-02: Per-entry two-phase `confirmation_token` staging superseded by
  ADR-0085 in favor of direct active-document writes (matching ADR-0073 and
  ADR-0077). Active-document targeting and unsaved-document rejection remain
  unchanged.
