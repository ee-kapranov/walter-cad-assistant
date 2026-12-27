# ADR-0070: Zero-Plumbing Chat Execution Contract

- **Status:** Proposed
- **Date:** 2026-12-25
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_mcp`, `walter_swarm`, `skills`, `tests`, `docs`

## Context

The unified chat entrypoint must be usable as a single engineering interface
without exposing swarm transport contracts during normal conversation. Its chat
host must use the trusted active backend, resolve the project from the current
directory, stop for explicit approval, and remain unable to acquire direct
FreeCAD MCP tools.

The entrypoint and implementation described by ADR-0068 and ADR-0069 need an
execution contract that also covers backward compatibility, mid-flight
steering, host-specific flag verification, and the offline LM Studio path.

## Decision

1. Bare `walter` and `walter chat` are the only default interactive
   engineering entrypoints. They auto-resolve the project root, select the
   trusted default backend from the user-profile swarm configuration, and
   fail with an actionable setup hint when no interactive backend is configured.
2. Existing `walter swarm`, `walter mcp`, setup, update, help, and version
   routes retain their argument forwarding and behavior. Interactive chat adds
   no MCP tools and the `local` MCP toolset remains exactly 16 tools.
3. Copilot and Claude interactive sessions run in the resolved project root.
   Their temporary user/config homes are private, contain empty MCP
   configuration, and are removed in `finally`. Workspace MCP server names are
   parsed and explicitly disabled for Copilot. Launch flags must be verified
   against the installed host; unverified hosts are rejected.
4. Gemini chat remains unsupported until its interactive and isolation flags
   are verified. Backend selection never guesses flags or silently falls back
   to another host.
5. The chat prompt identifies only W.A.L.T.E.R., hides internal packets,
   verdicts, leases, state paths, and role names from normal conversation, and
   reveals structured diagnostics only with `--debug`. It inspects first,
   proposes a concise plan, and stops until the engineer supplies `Go`.
6. The offline LM Studio path uses only the Python standard library and a
   loopback chat-completions endpoint. Its model receives exactly five narrow
   in-process tools: project status, plan initialization, next step, steering,
   and lease release. It handles cancellation, EOF, timeouts, invalid streams,
   and offline startup remediation without exposing raw tool JSON normally.
7. `walter swarm steer --note TEXT [--rewind-to ROLE]` is the sole lightweight
   steering CLI contract. It updates the pending constraints ledger atomically,
   optionally rebuilds the pending route from a completed stage, and never
   initializes or replaces the project state.

## Alternatives Considered

- **Separate interactive commands per backend:** Rejected because it preserves
  backend-specific plumbing at the user boundary.
- **Direct FreeCAD MCP access from chat:** Rejected because it breaks the
  physical role-isolation boundary and makes worker approvals bypassable.
- **Guessing unsupported CLI flags:** Rejected because version-specific chat
  hosts can otherwise load MCP configuration or start non-interactively.
- **A raw LM Studio shell wrapper:** Rejected because it does not provide the
  fixed, in-process, five-tool contract or deterministic tool validation.

## Consequences

- **Positive:** `walter` provides one natural engineering conversation while
  retaining every existing operational subcommand.
- **Positive:** Interactive hosts cannot acquire configured FreeCAD MCP
  servers, while approved role workers retain their existing scoped access.
- **Positive:** Steering remains durable and atomic without reinitializing a
  project or expanding the MCP tool surface.
- **Negative / Trade-offs:** Private chat homes do not retain host session
  history, and unsupported hosts require explicit flag-verification work.
- **Mitigations:** Verified host flags are tested, actionable backend errors are
  shown, and LM Studio provides a fully local fallback.

## Verification & Acceptance Checks

- `PYTHONPATH=. pytest tests/unit/test_swarm.py -v`
- `./scripts/verify_local.sh`
- Unit coverage verifies bare/chat routing, preserved `swarm` and `mcp`
  forwarding, verified Copilot and Claude isolation, private-home cleanup,
  five-tool LM Studio dispatch and offline remediation, steering and rewind
  behavior, and the exact 16-tool `local` set.
- No `.github/workflows` files are added or modified and no existing ADR is
  edited.

## Append-Only Log

- **2026-12-27:** Superseded by [ADR-0071](0071-native-antigravity-custom-agents-and-domain-profiles.md). Replaced standalone `walter_swarm/` orchestration with native Gemini Antigravity custom agents and on-demand `knowledge/domains/` profiles while preserving the defense-in-depth read-only MCP/Bridge lock.
