---
name: walter-swarm
description: Coordinate role-isolated engineering workers through the standalone walter-swarm runner after engineering alignment and explicit approval.
---

# W.A.L.T.E.R. engineering swarm

1. Use this skill for "Волтер, запусти інженерний рій", "start engineering swarm",
   "walter swarm", or an explicitly multi-role CAD request.
2. The chat agent is the orchestrator. It may inspect, align, plan, call the
   `walter swarm` CLI, and report results. It must never call FreeCAD MCP tools
   directly while coordinating a swarm.
3. `walter` and `walter chat` are the zero-plumbing interactive entrypoints.
   Use the active trusted backend automatically and keep swarm packets, state
   files, lease details, and internal role names hidden in normal conversation.
   Reveal structured diagnostics only when the session is started with
   `--debug`.
4. Begin with Engineering Alignment: inspect durable project context and the
   live document through the pre-mutation alignment workflow, then identify
   unresolved manufacturing, parametric, interface, and verification questions.
5. Apply engineering pushback before routing work. Preserve an engineer veto
   as a durable constraint for this swarm run.
6. Propose a compact route containing the ordered roles, process profiles,
   expected state, acceptance checks, and constraints ledger. Explain which
   worker owns each FreeCAD mutation.
7. Stop for an explicit `Go`. Do not initialize state, create a lease, start a
   worker, or mutate FreeCAD before that approval.
8. After `Go`, run `walter swarm init --goal "..."` once with the approved task
   and route. A project may contain zero, one, or many nested `.FCStd` files.
   Omit selection flags for project-wide work, or use `--documents PATH ...` to
   scope the goal. `--document-path PATH` remains the one-file compatibility
   shorthand. Treat the JSON response as authoritative orchestration state.
9. `status`, `init`, `step`, `run`, `steer`, and `release-lease` resolve the project root
   upward from the current directory. They use existing `walter_docs/`, `.git`,
   and standard CAD subfolders, and work from the root or nested folders without
   path flags. `--project-root PATH` may make the root explicit.
10. Run exactly one `walter swarm step` at a time (`walter-swarm step` is an
   architecture label, not a supported CLI entrypoint). Validate the structured
   JSON status before selecting the next approved worker turn. Confirm
   `project_root`, `project_documents`, and `target_documents` before work
   begins; an empty target list means project-wide or not yet narrowed.
11. Apply mid-flight engineer corrections with
    `walter swarm steer --note "..."`; add `--rewind-to ROLE` only when an
    earlier stage must be replayed. Steering updates the existing route
    atomically and never reinitializes the project.
12. Workers receive only their immutable role card and current TaskPacket,
   including the sorted project inventory and exact target-document scope.
   Never provide prior chat history, unrelated memory, hidden planning, or
   another role's unredacted prompt.
13. Resume from `walter_docs/swarm_state.json`; never reconstruct state from
    chat. Each completed worker turn must have a durable checkpoint.
14. Consolidate `fdm`, `electroplating`, and `painting` technologist verdicts
    into one Fix Order before the builder receives manufacturing feedback.
15. If a stage exceeds two rework cycles, stop at
    `ESCALATE_TO_ENGINEER`. Report the blocker, evidence, and next safe choice;
    never bypass the circuit breaker.
16. Report `DONE` with deliverables, state revision, verification evidence,
    and residual constraints. Suggest `/clear` with a three-line Stage S2
    handoff after completion.
17. The orchestrator must not edit FreeCAD, bypass worker access policy,
    fabricate WorkerVerdicts, release an active lease, or continue past a
    blocked or escalated state.
