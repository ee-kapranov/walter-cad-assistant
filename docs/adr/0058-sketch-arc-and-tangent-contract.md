# ADR-0058: Native Sketch Arc and Tangent Contract

- **Status:** Accepted
- **Date:** 2026-12-17
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** _(None)_
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `skills`, `tests`

## Context

The existing `add_sketch_geometry_and_constraints` contract supports line,
circle, and point geometry but cannot express native rounded profile
transitions. This forced agents to approximate a single closed 2.5D profile
with multiple features or controlled Python, obscuring the intended feature
tree and weakening deterministic local modeling.

## Decision

Extend the existing MCP operation instead of adding another tool. A sketch arc
is a discriminated `arc` geometry item with `center`, positive `radius`,
`start_angle`, and `end_angle`; angles are in radians and the positive span must
be greater than zero and no greater than two pi. The bridge constructs native
`Part.ArcOfCircle` geometry in the active `Sketcher::SketchObject`.

Add a discriminated `tangent` constraint with `first_geometry` and
`second_geometry`. Optional paired `first_position` and `second_position`
values select Sketcher's native endpoint-tangent form, which establishes both
coincidence and tangency at the shared endpoint without redundant separate
constraints. Omitting both positions uses whole-curve tangency. Arc and
tangent additions continue to use the existing solve, `DoF == 0`,
fully-constrained, optimistic-locking, transaction, and Stage 2
circuit-breaker paths.

Flat 2.5D parts should prefer one fully constrained profile sketch and one Pad,
with a separate hole sketch and Pocket only when required. Unspecified mounting
interface placement must be resolved during design alignment.

## Alternatives Considered

- **Add separate arc and tangency MCP tools:** Rejected because it would
  increase the local tool count and duplicate sketch transaction behavior.
- **Use controlled Python for rounded profiles:** Rejected because the public
  typed contract should represent common native Sketcher geometry directly.
- **Support only complete circles:** Rejected because rounded U-bends and
  tangent transitions require bounded circular arcs.

## Consequences

- **Positive:** Closed rounded profiles can be created as one native sketch
  and one Pad with deterministic schema validation.
- **Positive:** The local MCP tool count remains unchanged at 16.
- **Negative / Trade-offs:** The first arc contract intentionally supports the
  center-radius-angle form only.
- **Mitigations:** The schema is strict and existing sketch diagnostics expose
  solver failures; additional representations can be added through a future
  append-only ADR if needed.

## Verification & Acceptance Checks

- Targeted unit assertions validate the discriminated `arc` and `tangent`
  schemas.
- A headless native modeling test creates a closed lines-plus-arc profile with
  tangent constraints, verifies `DoF == 0`, and extrudes it with exactly one
  sketch and one Pad into one BOP-valid solid.
- `uv run ruff check`, `uv run python scripts/check_adr_append_only.py`, and
  `./scripts/verify_local.sh` remain passing.
