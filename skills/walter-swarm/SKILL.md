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
3. Begin with Engineering Alignment: inspect durable project context and the
   live document through the pre-mutation alignment workflow, then identify
   unresolved manufacturing, parametric, interface, and verification questions.
4. Apply engineering pushback before routing work. Preserve an engineer veto
   as a durable constraint for this swarm run.
5. Propose a compact route containing the ordered roles, process profiles,
   expected state, acceptance checks, and constraints ledger. Explain which
   worker owns each FreeCAD mutation.
6. Stop for an explicit `Go`. Do not initialize state, create a lease, start a
   worker, or mutate FreeCAD before that approval.
7. After `Go`, run `walter swarm init` once with the approved task and route.
   Inside a project directory, a single `.FCStd` file is selected automatically;
   use `--document-path` only for explicit selection or backwards-compatible
   automation. Treat its JSON response as authoritative orchestration state.
8. Run exactly one `walter swarm step` (`walter-swarm step` in architecture
   contracts) at a time. Validate the structured JSON status before selecting
   the next approved worker turn. From the project root or a nested project
   folder, `walter swarm status` and `walter swarm step` resume the nearest
   initialized `walter_docs/swarm_state.json` without path flags.
9. Workers receive only their immutable role card and current TaskPacket.
   Never provide prior chat history, unrelated memory, hidden planning, or
   another role's unredacted prompt.
10. Resume from `walter_docs/swarm_state.json`; never reconstruct state from
    chat. Each completed worker turn must have a durable checkpoint.
11. Consolidate `fdm`, `electroplating`, and `painting` technologist verdicts
    into one Fix Order before the builder receives manufacturing feedback.
12. If a stage exceeds two rework cycles, stop at
    `ESCALATE_TO_ENGINEER`. Report the blocker, evidence, and next safe choice;
    never bypass the circuit breaker.
13. Report `DONE` with deliverables, state revision, verification evidence,
    and residual constraints. Suggest `/clear` with a three-line Stage S2
    handoff after completion.
14. The orchestrator must not edit FreeCAD, bypass worker access policy,
    fabricate WorkerVerdicts, release an active lease, or continue past a
    blocked or escalated state.
