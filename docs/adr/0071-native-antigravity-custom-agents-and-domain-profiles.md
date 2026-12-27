# ADR-0071: Native Antigravity Custom Agents and On-Demand Domain Profiles

- **Status:** Accepted
- **Date:** 2026-12-27
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** [ADR-0062](0062-ironclad-role-isolated-engineering-swarm.md), [ADR-0066](0066-lmstudio-stdio-mcp-worker.md), [ADR-0067](0067-project-rooted-multi-file-swarm.md), [ADR-0068](0068-unified-zero-plumbing-chat.md), [ADR-0069](0069-chat-host-workspace-mcp-isolation.md), [ADR-0070](0070-zero-plumbing-chat-execution-contract.md)
- **Affected Modules:** `walter_mcp`, `skills`, `knowledge`, `tests`, `scripts`

## Context

The standalone Python swarm runner (`walter_swarm/`) duplicated orchestration, session state, CLI backend plumbing, and chat hosting that Gemini Antigravity now provides natively through Markdown custom agents (`~/.gemini/config/agents/*.md`) and isolated subagent invocations (`invoke_subagent`). Maintaining two parallel orchestrators added heavy code and test surface, complex launcher indirection (`walter chat` / `walter setup` / `walter swarm`), and coupling inside `walter_mcp` (`walter_swarm.roles`).

At the same time, the defense-in-depth read-only security lock (`--role qa_readonly` -> `ROLE_WRITE_FORBIDDEN` in `walter_mcp` + `session_mode="read_only"` -> `READ_ONLY_SESSION_FORBIDDEN` in `walter_bridge`) and the exact 16-tool `local` MCP toolset remain non-negotiable invariants.

## Decision

1. **Remove `walter_swarm/` Completely:** Delete `walter_swarm/`, `skills/walter-swarm/`, `skills/swarm/`, `tests/unit/test_swarm.py`, `tests/unit/test_swarm_core.py`, the `walter-swarm` script entrypoint, and `chat`/`setup`/`swarm` subcommands from `walter_mcp/launcher.py`. Keep `walter mcp` (`msp`) and `walter update`.
2. **Decouple Role Isolation into `walter_mcp/toolsets.py`:** Move minimal immutable role profiles (`RoleProfile`, `ROLE_PROFILES`, `get_role_profile`) directly into `walter_mcp/toolsets.py` with zero imports from `walter_swarm`. Preserve `WALTER_MCP_ROLE` (with `WALTER_SWARM_ROLE` env fallback), `ROLE_WRITE_FORBIDDEN`, `ROLE_MCP_DISABLED`, and `walter_bridge` `session_mode="read_only"` / `READ_ONLY_SESSION_FORBIDDEN`.
   - Allow in-memory `capture_viewport` (`output_dir=None`) under `qa_readonly` so `walter-qa` and `walter-technologist` can perform isolated visual inspection while keeping `capture_viewport(output_dir=...)` blocked with `ROLE_WRITE_FORBIDDEN` and `capture_viewport_asset` blocked in `walter_bridge`. Leave `ToolAnnotations` on `capture_viewport` unchanged (`read_only_hint=False`, `open_world_hint=True`).
   - Keep `run_reusable_tool` blocked in read-only mode (no `read_only: true` tools exist in `walter_tools/registry.json`, and `walter_bridge/dispatcher.py` treats it as mutating).
   - Keep `WALTER_TOOLSETS=local` strictly at `16` tools (0 new MCP tools).
3. **Ship Native Antigravity Custom Agents (`skills/agents/`):**
   - `walter.md` (`mainAgent: true`, `subagent: false`, `inheritMcp: false`, `mcpServers: []`, `commandExecutionPolicy: off`): single user entrypoint, loads at most 1 domain profile on demand, runs `walter-design-alignment` (`Plan -> STOP for "Go"`), persists decisions to `<project_root>/walter_docs/MEMORY.md`, enforces strictly sequential FreeCAD subagent delegation (at most 1 active FreeCAD subagent per document), enforces a 2-iteration rework cap, and forbids running `freecad` from `PATH` or unzipping `.FCStd` files.
   - Six isolated subagents (`subagent: true`, `mainAgent: false`, `inheritMcp: false`, `commandExecutionPolicy: off`): `walter-builder`, `walter-reverse-engineer`, `walter-fem`, `walter-technologist` (`walter-ro` via `--role qa_readonly`), `walter-qa` (`walter-ro` via `--role qa_readonly`), and `walter-drafter` (`--role drafter`, including `robotics` export).
   - Add `walter mcp configure antigravity` to atomically install `skills/agents/walter*.md` into `~/.gemini/config/agents/` with resolved executable path and bridge port while preserving unrelated user agent files.
4. **Add On-Demand Domain Engineering Profiles (`knowledge/domains/`):** Provide `uav.md`, `ugv.md`, `robotics.md`, `aircraft.md`, and `marine.md` as plain Markdown references packaged in `knowledge` package-data (NOT registered as subagents, consuming zero customization-budget tokens until read).
5. **Preserve Append-Only & Local-Only Invariants:** Zero `.github/workflows/`, zero legacy CAD libraries (`build123d`, `CadQuery`, `Excalidraw`), Qt/GUI safety preserved, W.A.L.T.E.R. Source-Available License 1.0 preserved.

## Alternatives Considered

- **Option A:** Keep `walter_swarm/` alongside Antigravity agents. Rejected because it duplicates orchestration, preserves dead backend wrappers, and confuses the user-facing entrypoint.
- **Option B:** Let the main `walter` agent inherit global write `"walter"` MCP directly (`inheritMcp: true`). Rejected because it breaks role isolation and allows heavy viewport PNGs and modeling tool calls to pollute the orchestrator context.
- **Option C:** Register domain profiles (`uav`, `ugv`, etc.) as separate custom subagents. Rejected because it bloats Antigravity's customization budget and fragments single-part modeling context.

## Consequences

- **Positive:** Single zero-plumbing entrypoint (`walter` in Antigravity), smaller codebase, strict context isolation for QA PNGs and DFM audits, hard double-lock preserved on `walter-ro`, zero extra MCP tools (`local` = 16).
- **Negative / Trade-offs:** Removes the standalone `walter swarm` / `walter chat` CLI runner and LM Studio swarm backend wrapper.
- **Mitigations:** `walter mcp configure lmstudio` remains supported for direct MCP access; `walter_mcp` role enforcement stays reusable by any MCP client via `--role`.

## Verification & Acceptance Checks

- `uv run pytest tests/unit/test_native_agents_and_roles.py tests/unit/test_skill_isolation.py tests/unit/test_client_server.py tests/unit/test_cli_launcher.py tests/unit/test_cli_help.py tests/unit/test_banner.py`
- `uv run walter mcp configure antigravity` and `agy agents`
- `uv run ruff check walter_bridge walter_mcp walter_tools knowledge tests scripts`
- `uv run python scripts/check_adr_append_only.py`
- `./scripts/verify_local.sh`
