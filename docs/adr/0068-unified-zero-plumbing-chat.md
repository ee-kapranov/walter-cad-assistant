# ADR-0068: Unified Zero-Plumbing Engineering Chat

- **Status:** Proposed
- **Date:** 2026-12-24
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_mcp`, `walter_swarm`, `skills`, `tests`, `docs`

## Context

Interactive engineering work previously required selecting MCP or swarm commands
and knowing internal routing contracts. Bare `walter` started the MCP stdio server,
while existing AI CLI worker launchers and LM Studio worker execution were
headless and role-oriented. A natural engineering conversation therefore had no
single, backward-compatible entrypoint, and engineers lacked an atomic mechanism
for changing constraints during a running route.

At the same time, the chat host must not receive direct FreeCAD MCP access. The
isolation boundary is intentional: chat orchestration may invoke `walter swarm`,
but FreeCAD mutation remains restricted to approved role workers.

## Decision

1. Bare `walter` and `walter chat` launch interactive engineering chat. All
   existing `walter swarm ...`, `walter mcp ...`, setup, update, help, and
   version routes remain explicit and backward-compatible.
2. The chat backend is selected from the trusted default in
   `~/.config/walter-cad/swarm_config.json`. A missing or mock default returns an
   actionable setup hint instead of silently selecting a hidden backend.
3. External interactive launchers run in the resolved project root with a
   sanitized AppImage/Flatpak environment. They receive an ephemeral `0700`
   HOME/config directory containing zero FreeCAD MCP servers and delete it in a
   `finally` block.
4. Copilot flags and behavior are verified on the host before use:
   `-C`, `-i`, disabled built-in MCPs, disabled telemetry, no custom
   instructions, and isolated `COPILOT_HOME`. Claude uses verified interactive
   mode with `--system-prompt`, `--strict-mcp-config`, and an empty MCP config.
   Interactive hosts with unverified flags are rejected rather than guessed.
5. LM Studio chat is a stdlib-only terminal REPL over a loopback
   `/v1/chat/completions` endpoint. It exposes exactly five in-process wrappers:
   project status, plan initialization, next step, steering, and lease release.
6. Normal conversation never displays internal packet, verdict, lease, or role
   plumbing. Structured diagnostics and raw tool results are available only
   with `--debug`.
7. `walter swarm steer` atomically appends a validated constraint to every
   pending stage. `--rewind-to <role>` rebuilds a pending route from the latest
   completed matching stage, preserving one project state and one lease.
8. Steering never initializes a new state file and never changes the local MCP
   toolset. The `local` toolset remains exactly 16 tools.

## Alternatives Considered

- **Give the chat host direct FreeCAD MCP tools:** Rejected because it bypasses
  the worker permission boundary and makes the approval model non-physical.
- **Use one generic non-interactive prompt protocol:** Rejected because it cannot
  support mid-flight conversation or natural steering.
- **Launch existing CLI state/configuration directly:** Rejected because host
  MCP and telemetry configuration could mutate FreeCAD or cross-contaminate
  unrelated sessions.
- **Add steering as an MCP tool:** Rejected because orchestration does not need
  another FreeCAD MCP surface and the 16-tool local invariant must remain fixed.

## Consequences

- **Positive:** Engineers get one `walter` command with natural conversation and
  configuration-driven backend selection.
- **Positive:** External chat hosts are physically isolated from FreeCAD MCP
  configuration, while approved swarm workers retain role-scoped access.
- **Positive:** Mid-flight corrections are durable, validated, and atomic.
- **Negative / Trade-offs:** Ephemeral CLI homes require host login or environment
  credentials per isolated session and cannot inherit saved chat state.
- **Mitigations:** Active config errors include setup hints, CLI flags are
  verified before support is enabled, and LM Studio remains fully offline.

## Verification & Acceptance Checks

- `PYTHONPATH=. pytest tests/unit/test_swarm.py -v`
- `./scripts/verify_local.sh`
- Unit coverage verifies bare/chat routing, existing subcommand compatibility,
  private zero-MCP Copilot launch and cleanup, LM Studio loopback tool dispatch,
  atomic steering and rewind, and `len(TOOLSETS["local"]) == 16`.
- No `.github/workflows` files are added or modified, and no existing ADR is
  edited.

## Append-Only Log

- **2026-12-27:** Superseded by [ADR-0071](0071-native-antigravity-custom-agents-and-domain-profiles.md). Replaced standalone `walter_swarm/` orchestration with native Gemini Antigravity custom agents and on-demand `knowledge/domains/` profiles while preserving the defense-in-depth read-only MCP/Bridge lock.
