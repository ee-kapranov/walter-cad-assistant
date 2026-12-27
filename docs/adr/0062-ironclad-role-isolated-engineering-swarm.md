# ADR-0062: Ironclad Role-Isolated Engineering Swarm

- **Status:** Accepted
- **Date:** 2026-12-19
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_swarm`, `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs`

## Context

Complex engineering work requires independent design, manufacturing,
analysis, build, drawing, and verification specialists. One unbounded agent
session weakens least-privilege boundaries and allows prior chat context,
indirect prompt injection, or simultaneous CAD workers to affect the live DAG.
The chat client must remain able to resume work after interruption without
reconstructing state from conversation history.

## Decision

1. `walter_swarm` is a standalone, standard-library swarm coordinator. Worker
   turns receive one role card and one strict TaskPacket; prior chat history is
   never sent.
2. The immutable role registry separates no-MCP orchestration/documentation,
   read-only review, FEM work, CAD writes, and drawing writes. Unknown roles
   and extra contract fields are rejected.
3. State is atomically checkpointed at
   `<project_root>/walter_docs/swarm_state.json` after each turn. A stage permits
   at most two rework cycles and then must report `ESCALATE_TO_ENGINEER`.
4. Sequential technologist verdicts for FDM, electroplating, and painting are
   independently validated and consolidated into one Fix Order for the builder.
5. A cross-platform PID/TTL lease at `walter_docs/swarm.lock` guarantees that
   at most one external worker may actively operate on FreeCAD.
6. Configuration is trusted only from the current user's profile. Project
   directories cannot override backend, model, timeout, or permissions.
7. Read-only roles are enforced twice: MCP role dispatch rejects mutations and
   negotiates `session_mode="read_only"`; the bridge connection retains that
   mode and rejects mutations before QTimer queue submission.
8. `walter-mcp --role` exposes only the role toolset. Roles with
   `access_mode="none"` cannot start an MCP server.
9. Backend processes use an ephemeral private MCP configuration containing
   only the assigned `walter-mcp --role <role>` command. It is removed in a
   `finally` path. Existing AppImage and Flatpak environment sanitization is
   reused.
10. `walter-swarm step` executes exactly one worker turn. `run` is resumable
    and stops at DONE or mandatory engineer escalation.

## Alternatives Considered

- **One privileged MCP session for all roles:** Rejected because role
  separation and indirect-injection containment cannot be enforced.
- **MCP-only read-only filtering:** Rejected because transport or direct RPC
  bypass would leave the bridge mutation-capable.
- **Chat-history continuity:** Rejected because it leaks unrelated context,
  prevents reproducible task boundaries, and complicates state recovery.
- **Advisory worker lock:** Rejected because stale concurrent writes can
  violate optimistic locking and the one-active-worker invariant.

## Consequences

- **Positive:** Workers receive least privilege, bounded context, durable
  checkpoints, and independently testable security boundaries.
- **Positive:** Read-only enforcement survives MCP configuration mistakes.
- **Positive:** Chat-client timeouts do not require rerunning an entire swarm.
- **Negative / Trade-offs:** More state, lease, backend, and role-card code is
  required, and each role has a deliberately narrower capability surface.
- **Mitigations:** Pure-standard-library modules, one canonical state schema,
  a mock backend, structured errors, and focused unit coverage keep the core
  deterministic and testable.

## Verification & Acceptance Checks

- `pytest tests/unit/test_swarm.py` verifies role refusal, double-lock
  rejection, state consolidation, lease recovery, circuit breaking, mock
  runner isolation, and permission handling.
- `pytest tests/unit/test_skill_isolation.py` verifies the seventh top-level
  skill and isolated role-routing ownership.
- `pytest tests/unit/test_client_server.py tests/unit/test_dispatcher.py`
  verifies negotiated bridge session modes and pre-queue read-only rejection.
- `./scripts/verify_local.sh` is the final repository-wide acceptance check.

## Append-Only Log

- **2026-12-27:** Superseded by [ADR-0071](0071-native-antigravity-custom-agents-and-domain-profiles.md). Replaced standalone `walter_swarm/` orchestration with native Gemini Antigravity custom agents and on-demand `knowledge/domains/` profiles while preserving the defense-in-depth read-only MCP/Bridge lock.
