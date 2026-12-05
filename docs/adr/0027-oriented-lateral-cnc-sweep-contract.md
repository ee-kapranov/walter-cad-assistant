# ADR-0027: Oriented Lateral CNC Sweep Contract

- **Status:** Accepted
- **Date:** 2026-12-05
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** [ADR-0026](0026-oriented-cnc-access-contract.md), decision 4
- **Extends:** [ADR-0025](0025-lateral-cnc-swept-path-contract.md), [ADR-0026](0026-oriented-cnc-access-contract.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `skills`, `docs`

## Context

ADR-0026 added exact stationary cutter and holder envelopes along an explicit
normalized tool axis, but retained the ADR-0025 restriction that lateral paths
must use global +Z. Multi-axis machining also needs bounded screening while the
oriented tool moves between explicitly supplied lateral center-line points.
Rejecting every non-Z lateral request leaves a discontinuity between oriented
stationary access and oriented path collision checks.

## Decision

1. `audit_dfm(process: "cnc")` accepts `lateral_toolpath_points` with any valid
   normalized `tool_axis` having a positive global-Z component. The supplied XY
   pairs are absolute projections of center-line points onto the plane
   perpendicular to the axis through the candidate floor point.
2. For each path segment, the bridge derives the missing point coordinate so
   the segment is perpendicular to the normalized axis. It constructs one
   exact private native B-Rep capsule for the cutter and one for the holder,
   using end cylinders and an axis-aligned prism rather than center-line
   sampling.
3. Cutter and holder axial intervals continue to use `tool_stickout` and the
   axis distance from the floor plane to the global access plane. Findings
   retain normalized `tool_axis`, axial envelope bounds, projected global-Z
   bounds, the source floor, segment, exact collision faces, and thresholded
   common volume.
4. Paths remain explicit straight-segment center lines. No CAM path, taper,
   stock allowance, curved interpolation, undercut, setup inference, or
   arbitrary-axis internal-corner classification is introduced.
5. Swept geometry is read-only private Part geometry. It must not enter the
   live DAG, transaction history, selection, visibility, camera state, shape
   state, or `state_revision`.

## Alternatives Considered

- **Keep rejecting non-Z lateral paths:** Rejected because it preserves an
  artificial gap after oriented stationary access is already supported.
- **Sample cylinders along each segment:** Rejected because finite sampling can
  miss a narrow fixture or wall collision and would make findings
  resolution-dependent.
- **Infer an arbitrary setup plane from CAM data:** Rejected because CAM job,
  stock, setup, and controller semantics remain outside the stable audit
  contract.

## Consequences

- **Positive:** Explicit multi-axis lateral moves receive continuous,
  deterministic native B-Rep collision screening with exact sub-elements.
- **Negative / Trade-offs:** XY path points define an axis-normal plane through
  each candidate floor rather than an unconstrained 3D controller path.
- **Mitigations:** Strict axis and path validation, explicit rules in results,
  and scope limitations keep interpretation bounded and reviewable.

## Verification & Acceptance Checks

- Unit tests verify oriented path construction, normalization, axial/Z bounds,
  cutter/holder classification, and invalid input rejection.
- A native headless test detects an oriented lateral cutter collision while
  preserving shape hashes, object count, and `state_revision`.
- MCP schema forwarding, Ruff, unit, native headless, append-only ADR, GUI
  smoke, and local E2E verification remain green without GitHub Actions.
