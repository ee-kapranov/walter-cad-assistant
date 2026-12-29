# ADR-0077: Project-Local Cross-Agent Handoff in `walter_docs/`

- **Status:** Accepted
- **Date:** 2026-12-29
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Affected Modules:** `walter_mcp`, `knowledge`, `skills`, `tests`, `docs`

## Context

When resuming work across sessions or switching between AI coding assistants (Antigravity, Claude Code, Codex, Gemini CLI, Cursor), agents may attempt to inspect host-specific chat logs or client brain directories (for example `~/.gemini/antigravity*/brain/`, `transcript*.jsonl`, `~/.claude/`, `~/.codex/`) to reconstruct prior context. That approach is:
1. **Non-portable:** context trapped in one client's local logs is invisible to other agents and teammates.
2. **Permission-noisy:** reading outside the active workspace triggers interactive shell permission prompts.
3. **Unstructured and stale:** chat transcripts mix transient chatter, secrets, and superseded geometry guesses with actual engineering state.

ADR-0073 established `<project_root>/walter_docs/` for durable decisions (`decisions.json` / `DECISIONS.md`) and verification evidence (`verification.json` / `VERIFICATION.md`), leaving active cross-session working state (current goal, completed milestones, in-progress work, next steps, open questions, active files, and `state_revision`) without a canonical project-local store.

## Decision

1. **Canonical Project-Local Handoff Store (`<project_root>/walter_docs/`):**
   - Store structured cross-session and cross-agent handoff state in canonical `walter_docs/handoff.json` (schema v1) + generated human-readable `walter_docs/HANDOFF.md`.
   - Maintain a `current` snapshot (`id`, `updated_at`, `document_ref`, `state_revision`, `agent`, `goal`, `completed`, `in_progress`, `next_steps`, `open_questions`, `active_files`) plus a bounded `history` list (newest-first, up to 10 entries).
   - Unlike `decisions.json`, `handoff.json` allows live object names and working dimensions because it tracks active session state, while explicitly stating that the live FreeCAD DAG remains the sole source of truth.
   - Reuse ADR-0073 durability and safety controls: saved-document project resolution via `resolve_project_root`, `0700` dir / `0600` files, atomic `mkstemp` + `fsync` + `os.replace`, symlink rejection, `512 KiB` cap, secret and base64 blob filtering, control-character checks, and project-relative path validation on `document_ref` and `active_files`.
   - Scaffold `handoff.json` and `HANDOFF.md` idempotently inside `ensure_project_memory_scaffold()` for saved documents only; unsaved documents touch zero files.
2. **MCP Tools & Toolsets:**
   - Add read-only `get_project_handoff(project_dir=None, document_path=None)` to `CORE` and `READ_ONLY`.
   - Add write tool `save_project_handoff(...)` to `CORE` and all write role toolsets (never `qa_readonly`), strictly targeting the active saved `.FCStd` document.
   - Keep `WALTER_TOOLSETS=local` strictly at `16` tools.
3. **Project-Scoped FTS5 Indexing:**
   - Exclude generated `HANDOFF.md` from freeform `project_doc` rows and index the active `handoff.json` snapshot as `kind="project_handoff"` (priority after `project_memory` and `verification_result`).
4. **Hard Prohibition on Host Chat-Transcript Inspection:**
   - Update MCP server instructions, `skills/agents/walter.md`, `skills/walter-design-alignment/SKILL.md`, and `skills/walter-live-workflow/SKILL.md` to read `get_project_handoff` on entry, save via `save_project_handoff` before ending/switching sessions, and never read, list, search, or inspect host-specific AI chat transcripts or brain directories (`~/.gemini/antigravity*/brain/`, `transcript*.jsonl`, `~/.claude/`, `~/.codex/`, `~/.cursor/`) to recall prior sessions.

## Alternatives Considered

- **Store handoffs in `decisions.json`:** Rejected because `decisions.json` is strictly for durable non-DAG intent requiring two-phase path confirmation and rejects transient session state and live DAG object names.
- **Keep handoffs in host-specific chat memory or `.walter_handoff.md` at repo root:** Rejected because host logs are non-portable across agents and root-level scratch notes bypass `walter_docs/` validation, permissions, and FTS5 indexing.

## Consequences

- **Positive:** Any AI assistant working in the CAD project folder can resume cleanly from `walter_docs/HANDOFF.md` (`handoff.json`) without reading host-specific transcripts or triggering out-of-workspace prompts.
- **Positive:** Secrets, base64 blobs, symlinks, and path-traversal references are blocked automatically.
- **Negative / Trade-offs:** Adds two MCP tools (`74` → `76`) and one additional scaffolded JSON/Markdown pair in `walter_docs/` for saved projects.
- **Mitigations:** `LOCAL` remains at 16 tools, `HANDOFF.md` is compact and deterministic, history is capped at 10 entries / 512 KiB, and `read()` creates no files when absent.

## Verification & Acceptance Checks

- `uv run pytest tests/unit/test_project_handoff.py tests/unit/test_project_memory.py tests/unit/test_verification_log.py tests/unit/test_engineering_knowledge.py tests/unit/test_client_server.py tests/unit/test_native_agents_and_roles.py tests/unit/test_dispatcher.py`
- `uv run pytest tests/unit/`
- `./scripts/verify_local.sh --summary`
