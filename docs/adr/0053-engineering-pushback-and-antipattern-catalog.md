# ADR-0053: Engineering Pushback and Anti-Pattern Catalog

- **Status:** Accepted
- **Date:** 2026-12-16
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `knowledge`, `skills`, `walter_bridge`, `tests`, `docs`

## Context

Design-alignment requests can contain physically valid surfaces and
dimensions that still embed structural or manufacturability failures. A
compact assistant must detect these flaws before proposing a mutation without
turning every disagreement into a lecture or overriding the engineer's final
decision. The `local` MCP profile is intentionally bounded at 16 tools, so
anti-pattern matching cannot add another RPC tool.

## Decision

- Keep a standard-JSON engineering anti-pattern catalog in
  `knowledge/anti_patterns.json`.
- Require every entry to contain exactly `id`, `process`, `triggers`, `risk`,
  `physics_reason`, `recommended_default`, and `severity`, with unique IDs,
  valid regular-expression triggers, and constrained process and severity
  enums.
- Provide a pure-stdlib, headless-safe
  `match_design_antipatterns(request_text, process=None, material=None)`
  helper. The helper validates the catalog and ranks critical warnings before
  warnings, followed by match count and stable ID order.
- Keep anti-pattern matching local to design reasoning and tests. Do not add
  an MCP tool or expand the `local` MCP toolset.
- Add mandatory Step 2b to the design-alignment skill before any compact plan.
  A detected flaw is reported once as Risk, Physics / Why, Recommended
  Default, and Engineer Veto.
- State that the Engineer is always in command. An explicit engineer override
  ends pushback for that issue and permits the requested native design to
  proceed while preserving the warning in the handoff.

## Alternatives Considered

- **Free-form prose warnings only:** Rejected because behavior would be
  inconsistent and difficult to regression-test.
- **A new MCP anti-pattern tool:** Rejected because it would increase the
  compact profile and duplicate local prompt-time reasoning.
- **Blocking any request with a matched flaw:** Rejected because
  W.A.L.T.E.R. advises and verifies but does not remove engineer authority.
- **Embedding patterns directly in the skill:** Rejected because catalog
  validation, deterministic tests, and reusable matching would be weaker.

## Consequences

- **Positive:** Common physical and manufacturing traps are surfaced
  consistently before mutation, with testable defaults and explicit engineer
  control.
- **Negative / Trade-offs:** Text patterns are heuristic and cannot replace
  native geometric audits or engineering judgment; catalog maintenance is
  required as new processes and vendors are supported.
- **Mitigations:** The matcher is deterministic, accepts process and material
  context, and remains a pre-mutation warning rather than an autonomous
  refusal. Native DFM and FEM checks remain separate verification stages.

## Verification & Acceptance Checks

- `pytest tests/unit/test_engineering_pushback.py tests/unit/test_skill_isolation.py`
- `ruff check knowledge walter_bridge/panel.py tests/unit/test_engineering_pushback.py tests/unit/test_skill_isolation.py`
- `python scripts/check_adr_append_only.py`
- `./scripts/verify_local.sh`
