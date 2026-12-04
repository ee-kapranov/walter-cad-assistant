# ADR-0025: Lateral CNC Swept-Path Contract

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0024](0024-cnc-fixture-swept-envelope-contract.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `skills`, `docs`

## Context

ADR-0024 screens only stationary global +Z cutter and holder cylinders at
candidate pocket-floor centers. A tool can clear those center lines yet collide
with a pocket wall or fixture while moving laterally. A bounded DFM preflight can
screen explicit straight lateral moves without introducing CAM interpretation
or non-vertical tool-axis simulation.

## Decision

1. `audit_dfm(process: "cnc")` optionally accepts
   `lateral_toolpath_points`: at least two finite absolute document-XY points.
   Consecutive duplicate points are invalid. The path is not inferred from FreeCAD
   geometry, selections, jobs, or CAM objects.
2. A lateral path requires explicit positive `tool_diameter`, `holder_diameter`,
   and `tool_stickout` dimensions. The same dimensions may continue to be used
   with optional fixture object names.
3. For every upward-facing internal floor already classified by ADR-0023, each
   path segment is swept at that floor's Z level. The cutter occupies the native
   capsule from the floor to its stickout limit; the holder occupies the
   capsule above that limit through the target and fixture access plane.
4. Swept shapes are private native Part geometry used only against world-space
   shape copies. They never enter the live DAG, transaction history, selection,
   or `state_revision`.
5. A common volume above `interference_threshold` produces
   `TOOLPATH_CUTTER_COLLISION` or `TOOLPATH_HOLDER_COLLISION`. Findings identify
   the source floor, collision object, exact collision sub-elements, segment,
   dimensions, Z interval, common volume, and global +Z axis.
6. This contract supports straight segmented XY moves with global +Z cylindrical
   tools only. It does not infer controller paths, curved interpolation, taper,
   stock allowance, undercuts, setups, or arbitrary tool orientation.

## Alternatives Considered

- **Infer paths from CAM workbenches:** Rejected because controller semantics,
  setup transforms, stock state, and tool models are not yet represented by a
  stable W.A.L.T.E.R. contract.
- **Sample center-line points only:** Rejected because gaps between samples can
  miss a narrow obstruction. Capsule-shaped segment envelopes continuously
  cover the declared move.
- **Analyze arbitrary 3D tool orientations:** Deferred to a separate contract
  because current floor classification and access semantics are global-Z only.

## Consequences

- **Positive:** Explicit lateral CNC moves gain conservative, explainable,
  volume-thresholded accessibility screening with exact native sub-elements.
- **Negative / Trade-offs:** The same path is evaluated at every candidate floor,
  and the engineer remains responsible for supplying valid absolute setup
  coordinates and tool dimensions.
- **Mitigations:** Strict MCP validation makes the polyline and envelope
  dimensions explicit, while findings retain exact collision topology and ADR
  scope remains conservative.

## Verification & Acceptance Checks

- Unit tests reject invalid paths and incomplete envelope inputs, verify strict
  MCP forwarding, and classify cutter/holder path collisions.
- A native headless test sweeps a cutter through a square-pocket wall and asserts
  a volume-thresholded cutter collision while shape hashes, object count, and
  `state_revision` remain unchanged.
- Ruff, unit, native headless, append-only ADR, local GUI smoke, and E2E checks
  remain green without GitHub Actions.
