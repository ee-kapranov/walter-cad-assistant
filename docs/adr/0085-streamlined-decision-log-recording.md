# ADR-0085: Streamlined Decision Log Recording and Role Toolset Exposure

- **Status:** Accepted
- **Date:** 2027-01-02
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** Per-entry two-phase `confirmation_token` staging in [ADR-0061](0061-project-memory-active-document-confirmation.md) (active-document targeting and unsaved-document rejection retained)
- **Affected Modules:** `walter_mcp`, `skills`, `tests`, `docs`

## Context

In live multi-agent projects, `walter_docs/decisions.json` and `walter_docs/DECISIONS.md` were scaffolded cleanly on document open/create, but remained empty because of four compounding barriers:

1. **Missing from role toolsets:** `READ_ONLY` included `get_project_handoff` and `get_verification_results`, and every write role included `save_project_handoff` and `record_verification_result`, but none included `get_project_memory`, `query_project_memory`, or `append_project_memory`. Because the orchestrator has `mcpServers: []`, no agent running in role mode could read or write decisions.
2. **Per-entry two-phase confirmation friction:** Unlike `save_project_handoff` (ADR-0077) and `record_verification_result` (ADR-0073), `append_project_memory` required a separate staging/confirmation round trip for every entry, causing agents to skip or stall before persistence.
3. **Over-broad `_DAG_GEOMETRY_PATTERN` filter:** The regex rejected any number with units (`0.4 mm nozzle`, `1.2 mm min wall`, `0.3 mm clearance`, `45 deg overhang`) and matched plain English words (`body`, `sketch`, `pad`, `pocket`, `fillet`) case-insensitively, blocking ordinary engineering decisions.
4. **Orchestrator / builder handoff gap:** `walter.md` and `walter-builder.md` did not explicitly specify delegating confirmed decisions to the write subagent for persistence via `append_project_memory`.

## Decision

1. **Expose Project Memory in Role Toolsets:**
   - Add `get_project_memory` and `query_project_memory` to `READ_ONLY`.
   - Add `append_project_memory` to every write role in `ROLE_TOOLSETS` (`builder`, `builder_solid`, `builder_sheetmetal`, `builder_truss`, `reverse_engineer`, `analyst_fem`, `drafter`).
   - Keep `qa_readonly` strictly equal to `READ_ONLY` (no `append_project_memory`).
   - Keep `WALTER_TOOLSETS=local` strictly at `16` tools.
2. **Direct Active-Document Writes in `append_project_memory`:**
   - Match `save_project_handoff` and `record_verification_result`: write directly to `<project_root>/walter_docs/decisions.json` (and regenerate `DECISIONS.md`) derived from the active saved `.FCStd` document.
   - Retain unsaved-document rejection, symlink/traversal rejection, secret filtering, size limits, `part_ref` scoping, and `supersedes` history.
   - Retain `confirmation_token` as an optional parameter for backward compatibility with existing MCP tool schemas and callers.
   - Return `active_document_path`, `project_dir`, and `project_memory_path` on the appended payload.
3. **Narrow `_DAG_GEOMETRY_PATTERN` to Numbered FreeCAD Object IDs:**
   - Match only case-sensitive numbered FreeCAD internal DAG object IDs:
     `\b(?:Body|Sketch|Pad|Pocket|Fillet|Chamfer|DatumPlane|SubShapeBinder)\d+\b`
   - Allow engineering constraints with units (nozzle diameter, wall thickness, clearances, overhang angles) and plain English words (`body`, `sketch`, `pad`, `pocket`, `fillet`).
4. **Explicit Orchestrator -> Write-Subagent Delegation:**
   - Update `walter_mcp/server.py` instructions, `skills/walter-design-alignment/SKILL.md`, `skills/walter-live-workflow/SKILL.md`, `skills/agents/walter.md`, and `skills/agents/walter-builder.md` so confirmed decisions are delegated on `"Go"` and recorded directly via `append_project_memory`.

## Alternatives Considered

- **Retain two-phase `confirmation_token` staging:** Rejected because `save_project_handoff` and `record_verification_result` already establish direct active-document writes into `walter_docs/`, and the extra round trip caused decisions to be silently dropped in practice.
- **Remove `_DAG_GEOMETRY_PATTERN` completely:** Rejected because directing raw numbered object IDs (`Body001`, `Sketch002`) into `part_ref` keeps decision prose durable and readable.

## Consequences

- **Positive:** Every role-mode write subagent can persist confirmed decisions immediately into the active project's `walter_docs/decisions.json` and `DECISIONS.md`, and every read-only role can query them.
- **Positive:** Real manufacturing/process constraints with units and ordinary English terminology are no longer falsely rejected.
- **Negative / Trade-offs:** Removes the per-entry path-confirmation prompt prior to appending to `walter_docs/decisions.json`.
- **Mitigations:** Writes remain strictly bound to the active saved `.FCStd` document, return the exact `active_document_path` and `project_memory_path`, and keep all symlink, traversal, secret, and size checks intact.

## Verification & Acceptance Checks

- `uv run pytest tests/unit/test_project_memory.py tests/unit/test_client_server.py tests/unit/test_native_agents_and_roles.py tests/unit/test_skill_isolation.py -q --tb=line`
- `uv run pytest tests/unit/ -q --tb=line`
- `./scripts/verify_local.sh --summary`
