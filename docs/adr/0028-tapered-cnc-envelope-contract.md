# ADR-0028: Tapered CNC Envelope Contract

- **Status:** Accepted
- **Date:** 2026-12-05
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0024](0024-cnc-fixture-swept-envelope-contract.md), [ADR-0025](0025-lateral-cnc-swept-path-contract.md), [ADR-0027](0027-oriented-lateral-cnc-sweep-contract.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs`

## Context

The CNC DFM contract already screens explicit stationary and straight-segment
lateral cutter/holder envelopes, but it models every cutter as a cylinder.
An explicitly selected tapered end mill therefore produces a false pass when
its widening upper diameter collides with a wall, pocket edge, or fixture.
CAM inference and controller tool definitions remain outside scope.

## Decision

1. CNC `audit_dfm` requests may provide `tool_taper_angle` as a finite value
   from 0 through 89.999 degrees. It is the straight-sided cutter half-angle:
   the radius starts at `tool_diameter / 2` at the floor and increases by
   `axial_distance * tan(tool_taper_angle)` toward the access plane.
2. A zero angle preserves the existing cylindrical envelope exactly. A positive
   angle builds a private native conical frustum for stationary checks and two
   end frusta plus a ruled loft between their translated rectangular tangent
   sections for each explicit lateral segment.
3. The holder remains cylindrical, and a taper does not alter `tool_stickout`,
   reach, corner-radius classification, or the explicit `tool_axis`.
4. Collision findings report tip diameter, minimum/maximum envelope diameter,
   taper angle, axial interval, axis, exact sub-elements, and thresholded common
   volume. Rules echo the selected taper.
5. All tapered geometry is read-only private B-Rep data and must not enter the
   live DAG, transaction history, selection, visibility, camera state, shape,
   or `state_revision`. No CAM toolpath inference, holder taper, stock
   allowance, undercut analysis, or setup inference is introduced.

## Alternatives Considered

- **Approximate the cutter with sampled cylinders:** Rejected because narrow
  obstacles can be missed and results would depend on sampling resolution.
- **Use the maximum tapered diameter as one cylinder:** Rejected because it
  overstates clearance near the cutter tip and changes existing semantics.
- **Infer taper from a CAM job:** Rejected because CAM workbench/controller
  semantics are outside the stable native DFM request contract.

## Consequences

- **Positive:** Explicit tapered tools receive deterministic continuous native
  B-Rep collision screening for stationary and lateral envelopes.
- **Negative / Trade-offs:** Ruled loft construction adds OpenCASCADE boolean
  complexity for positive-angle lateral paths.
- **Mitigations:** Zero-angle requests retain the proven cylinder/box/prism
  path, and native tests verify valid solids plus live-document immutability.

## Verification & Acceptance Checks

- Unit tests verify cone radius growth, ruled lateral taper geometry, metadata,
  invalid angle rejection, MCP schema bounds, and zero-angle compatibility.
- A native headless test detects a tapered cutter collision that a cylindrical
  cutter would miss while preserving shape hashes, object count, and revision.
- Ruff, unit tests, headless FreeCAD tests, append-only ADR enforcement, GUI
  smoke harnesses, and local E2E verification remain green without GitHub Actions.
