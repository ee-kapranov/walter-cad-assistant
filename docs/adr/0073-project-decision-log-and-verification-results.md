# ADR-0073: Per-Project Decision Log and Verification Results in `walter_docs/`

- **Status:** Accepted
- **Date:** 2026-12-27
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** Storage path decision in [ADR-0061](0061-project-memory-active-document-confirmation.md) (active-document targeting and two-phase confirmation retained)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `knowledge`, `skills`, `tests`, `docs`

## Context

Each CAD project needs two durable, visible, and auditable artifacts co-located with the project:
1. A **decision log** scoped not only to the whole project and individual `.FCStd` files, but also to specific parts/bodies/components (`part_ref`), with explicit superseding history (`status` / `supersedes`).
2. **Verification results** tracking geometry audits, DFM checks, FEM solves, manufacturing exports, visual QA verdicts, reverse-engineering checks, and photo comparisons bound to `document_ref`, `part_ref`, and `state_revision`.

Previously, ADR-0059 and ADR-0061 left a split between `.walter/project_memory.json` and `walter_docs/MEMORY.md` with no `part_ref` scope and no structured verification results store.

## Decision

1. **Unified Canonical Directory (`<project_root>/walter_docs/`):**
   - Decision Log: canonical `walter_docs/decisions.json` (schema v2) + generated `walter_docs/DECISIONS.md`.
   - Verification Results: canonical `walter_docs/verification.json` (schema v1) + generated `walter_docs/VERIFICATION.md`.
   - Saved documents scaffold all four files idempotently inside `walter_docs/` (`0700` dir, `0600` files, atomic `mkstemp` + `fsync` + `os.replace`, symlink rejection). Unsaved documents touch zero files.
   - Transparent legacy read fallback reads `<project_root>/.walter/project_memory.json` when `walter_docs/decisions.json` does not yet exist, without deleting `.walter/`, and seeds legacy entries on scaffold or append.
2. **Part-Scoped Decisions with Superseding History:**
   - Entries add `part_ref` (`"*"` or validated part/body/component scope such as `Body_Bracket`, `Body001`, or `Chassis/LeftMount`), `status` (`"active"` | `"superseded"`), and `supersedes` (`UUID | None`).
   - `content` remains restricted to non-DAG intent without secrets; `part_ref` is validated separately so internal FreeCAD names can be targeted directly.
   - Appending with `supersedes=<uuid>` marks the referenced existing entry as `"superseded"`.
   - `DECISIONS.md` groups entries by Project-Wide (`*`), Project-Wide Part/Subsystem, and Per-File & Per-Part sections.
3. **Structured Verification Results & Auto-Recording:**
   - Each verification entry stores `id`, `created_at`, `document_ref`, `part_ref`, `state_revision`, `check_type` (`geometry`, `dfm`, `fem`, `export`, `visual_qa`, `reverse_engineering`, `photo_compare`, `custom`), `status` (`pass`, `fail`, `warning`, `blocked`), `source`, `summary`, bounded `metrics` (no secrets or base64 blobs), and structured `defects`.
   - `VERIFICATION.md` renders a top **Latest Verification Matrix** table followed by grouped per-file/per-part history.
   - Read-only bridge handlers (`audit_geometry`, `audit_dfm`, `run_fem_analysis` including async job completion, and `export_manufacturing`) return `file_path` metadata so `walter_mcp` auto-records structured verification entries when a saved document path is present (deduping async FEM job results via `dedupe_key`).
4. **MCP Tools & Invariants:**
   - Extend `query_project_memory` and `append_project_memory` with `part_ref` and `status`/`supersedes`, retaining ADR-0061 two-phase confirmation.
   - Add `get_verification_results` and `query_verification_results` to `CORE` and `READ_ONLY`, and `record_verification_result` to `CORE` and write roles only (never `qa_readonly`, never `LOCAL`).
   - `WALTER_TOOLSETS=local` remains strictly at `16` tools.
   - The `qa_readonly` / `session_mode="read_only"` FreeCAD double-lock remains intact.
5. **Project-Scoped FTS5 Indexing & Agent Enforcement:**
   - Project-scoped FTS5 indexes `decisions.json` (with `part_ref`) and `verification.json` (`kind="verification_result"`), excluding generated `DECISIONS.md`, `VERIFICATION.md`, and legacy `MEMORY.md` from freeform `project_doc` rows.
   - Update `skills/agents/*.md`, `skills/*/SKILL.md`, and `knowledge/domains/robotics.md` to read/write `walter_docs/DECISIONS.md` and `walter_docs/VERIFICATION.md` with exact `document_ref`, `part_ref`, and `state_revision`.

## Alternatives Considered

- **Keep `.walter/` as canonical storage:** Rejected because visible `walter_docs/` aligns with existing agent documentation and keeps decisions and verification results discoverable together in CAD projects.
- **Store verification results only as freeform Markdown:** Rejected because typed JSON enables revision-bound querying, deduplication, FTS5 indexing, and reliable Latest Verification Matrix generation.

## Consequences

- **Positive:** Every saved project has deterministic, versionable, human-readable decision and verification logs covering project, file, and part scopes.
- **Positive:** Legacy `.walter/project_memory.json` projects migrate cleanly without data loss.
- **Negative / Trade-offs:** Verification results add bounded local JSON/Markdown writes after saved-document audits and exports.
- **Mitigations:** Writes are atomic, bounded (`2 MiB`), secret-filtered, deduplicated for async jobs, and non-fatal to CAD tool results (warnings surfaced via `verification_log_warning`).

## Verification & Acceptance Checks

- `uv run pytest tests/unit/test_project_memory.py tests/unit/test_verification_log.py tests/unit/test_engineering_knowledge.py tests/unit/test_client_server.py tests/unit/test_native_agents_and_roles.py tests/unit/test_skill_isolation.py tests/unit/test_dispatcher.py`
- `uv run pytest tests/unit/`
- `uv run ruff check walter_bridge walter_mcp knowledge tests`
- `uv run python scripts/check_adr_append_only.py`
- `./scripts/verify_local.sh`

## Append-Only Log

- 2027-01-02: Updated by ADR-0085: `get_project_memory` and
  `query_project_memory` added to `READ_ONLY`, `append_project_memory` added to
  all write roles in `ROLE_TOOLSETS` (never `qa_readonly`), per-entry two-phase
  confirmation superseded by direct active-document writes, and
  `_DAG_GEOMETRY_PATTERN` narrowed to numbered FreeCAD internal DAG object IDs.
