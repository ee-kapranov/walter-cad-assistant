# ADR-0018: Skill Routing Isolation and Export Ownership

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0004](0004-verified-roundtrip-exports-and-native-fem.md), [ADR-0005](0005-hot-reloading-python-tool-registry.md)
- **Affected Modules:** `skills`, `tests`, `docs`

## Context

Phase 5 defines five non-overlapping W.A.L.T.E.R. skills and requires a
15-prompt trigger-isolation check. The existing skill text did not have a
machine-checkable routing contract, and verified manufacturing export had no
single owner: the QA skill referred exports to an undefined export workflow
while the analysis/DFM skill explicitly disclaimed export mechanics.

## Decision

1. The `walter-analysis-dfm` skill owns verified manufacturing exports in
   addition to native FEM and process-specific DFM. It controls STEP, 3MF, STL,
   and face-normal DXF round-trip verification and the associated tolerances.
2. The `walter-qa-review` skill owns geometric/visual review, TechDraw, and
   semantic snapshots, but delegates process-specific DFM and manufacturing
   export verification to `walter-analysis-dfm`.
3. Each skill keeps a concise, trigger-oriented frontmatter description.
   `skills/routing.json` mirrors those descriptions, assigns non-overlapping
   trigger phrases, and defines 15 representative prompt-to-skill expectations.
4. The routing matrix is an acceptance-test contract. It does not claim to
   replace Copilot's semantic skill selection; unit tests use the explicit
   phrases to detect ambiguity, omissions, stale frontmatter, contradictions,
   and forbidden legacy references deterministically.
5. Adding a sixth export skill, moving export ownership, or materially changing
   any ownership row in the routing matrix requires a new ADR rather than
   silently rewriting this decision.

## Alternatives Considered

- **Add a dedicated export skill:** Rejected because the suite is intentionally
  limited to five skills and manufacturing export is coupled to DFM, validation,
  and native engineering output interpretation.
- **Keep export ownership implicit in QA:** Rejected because QA does not define
  format-specific round-trip checks and could duplicate the DFM pipeline.
- **Rely only on prompt-based manual inspection:** Rejected because skill drift
  and contradictory boundaries would remain undetected by local hooks.

## Consequences

- **Positive:** Every Phase 5 prompt has an explicit expected subset, ownership
  ambiguities are visible in code review, and verified exports have one
  authoritative skill.
- **Negative / Trade-offs:** The routing matrix must be updated when prompts or
  frontmatter descriptions materially change.
- **Mitigations:** Unit tests require exact frontmatter synchronization, unique
  trigger phrases, complete prompt coverage, exactly the five accepted skills,
  and zero forbidden legacy names.

## Verification & Acceptance Checks

- `pytest tests/unit/test_skill_isolation.py` evaluates all 15 routing cases.
- Exactly five skill directories are represented, every skill appears in at
  least one expected subset, and every trigger phrase belongs to one skill.
- Skill frontmatter descriptions exactly match `skills/routing.json`.
- The accepted export owner is `walter-analysis-dfm`, with QA delegating export
  verification explicitly.
- A zero-legacy scan covers every `skills/**/SKILL.md`.
- Unit, Ruff, append-only ADR, and local pre-commit checks pass.
