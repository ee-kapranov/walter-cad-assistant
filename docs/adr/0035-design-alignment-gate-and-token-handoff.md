# ADR-0035: Design Alignment Gate and Token-Efficient Handoff

- **Status:** Accepted
- **Date:** 2026-12-09
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0018](0018-skill-routing-and-export-ownership.md)
- **Affected Modules:** `skills`, `walter_bridge`, `tests`, `docs`

## Context

ADR-0018 established isolated skill routing for a five-skill suite. Multi-step
CAD requests can still begin with mutations before manufacturing intent,
fastener and fit decisions, parametric controls, and stable topology anchors
are shared. Repeated visual captures and goal changes can also accumulate
context that is already represented by the live document DAG.

The dock panel is useful for frequently repeated agent workflows, but its
headless import path must remain independent of Qt and Windows installations
must not depend on an embedded terminal implementation.

## Decision

1. `walter-design-alignment` is the sixth W.A.L.T.E.R. skill and the sole
   owner of pre-mutation engineering alignment, compact plan sign-off, and
   token-efficient CAD handoffs.
2. For ambiguous or multi-step requests, its protocol first grounds silently
   in `inspect_document`, selection provenance, and reusable-tool search when
   relevant. It then asks no more than five targeted questions with proposed
   defaults.
3. It presents a compact Body/VarSet/feature/verification plan and requires an
   explicit `Go` before any mutating MCP call. Trivial one-step edits may
   skip this gate.
4. The live FreeCAD DAG remains persistent engineering memory. After major
   milestones, multi-image captures, or workflow-goal changes, the skill
   recommends a `/clear` handoff containing the document revision, completed
   milestone, and next goal.
5. `walter-live-workflow` delegates ambiguous pre-mutation work to
   `walter-design-alignment` without duplicating its questions or handoff
   rules. Geometry construction, QA, analysis, export, revision handling, and
   tool promotion remain owned by their existing skills.
6. The bridge dock exposes five static workflow prompt presets. Presets are
   defined without GUI imports and copied to the Qt clipboard only from the
   `FreeCAD.GuiUp` panel path. No terminal paste is attempted unless an
   explicit embedded-terminal capability is later introduced and verified.

## Alternatives Considered

- **Duplicate alignment rules in every skill:** Rejected because ADR-0018
  requires isolated ownership and deterministic routing.
- **Require interrogation for every request:** Rejected because trivial
  one-step edits do not benefit from the added context cost.
- **Embed an OS-specific terminal API in the panel:** Rejected because no
  embedded PTY exists and the platform behavior would be unreliable,
  especially on Windows.

## Consequences

- **Positive:** Engineers and W.A.L.T.E.R. share an explicit design model
  before mutation, while long workflows have a compact recovery boundary.
- **Negative / Trade-offs:** Ambiguous requests require one additional
  confirmation cycle, and the routing matrix now governs six skills.
- **Mitigations:** Trivial edits are exempt, questions are capped with
  proposed defaults, presets are headless-safe constants, and unit tests
  enforce trigger and ownership isolation.

## Verification & Acceptance Checks

- `pytest tests/unit/test_skill_isolation.py` verifies six-skill frontmatter
  synchronization, unique triggers, ownership isolation, five prompt presets,
  headless-safe panel import, and zero forbidden legacy terms.
- `./scripts/verify_local.sh` verifies unit tests, lint, append-only ADR
  enforcement, and the repository's local acceptance checks.
