# ADR-0022: CNC Internal-Corner DFM Contract

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0004](0004-verified-roundtrip-exports-and-native-fem.md), [ADR-0014](0014-fdm-dfm-audit-and-live-highlighting.md), [ADR-0021](0021-sheetmetal-dfm-rule-contract.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs`

## Context

The Phase 3 DFM requirement calls for process-specific CNC checks, while the
existing `audit_dfm` RPC supports FDM and SheetMetal only. A small initial CNC
increment must remain native and read-only, and it must not claim full CAM
capability from geometry alone. A conservative Z-axis internal-corner check can
identify square-pocket corners and undersized concave fillets that cannot admit
a round cutter.

## Decision

1. `audit_dfm` accepts `process: "cnc"` and one process-specific threshold,
   `min_internal_corner_radius`, in millimeters. It defaults to `1.0`, accepts
   zero to disable the radius requirement, and rejects non-finite or negative
   values.
2. The audit remains read-only. It evaluates private world-space native shape
   copies after the existing `audit_geometry` preflight and preserves document
   objects, `state_revision`, camera, visibility, and Undo history.
3. Straight corners are candidate violations only when an edge is linear and
   parallel to the global Z axis, has exactly two adjacent planar faces, and
   local solid-occupancy probes show a concave three-quadrant junction.
   Convex exterior corners and non-vertical edges are ignored by this initial
   Z-access rule.
4. A sharp concave vertical `EdgeN` is measured as radius `0.0`. Its exact
   native edge is returned in `MIN_INTERNAL_CORNER_RADIUS` when the configured
   minimum is positive.
5. Cylindrical topology is considered a corner only for a partial cylindrical
   surface. The native cylinder axis point must fall outside the solid, which
   classifies it as concave. A radius below the threshold is reported on the
   exact `FaceN`; convex fillets, full-circular cylindrical faces, and drilled
   holes are not treated as internal corner findings.
6. The existing `highlight` behavior applies to CNC `EdgeN` and `FaceN`
   findings without clearing the engineer's selection or mutating the model.
   Geometry and collision findings retain the shared DFM response schema.
7. This contract does not model cutter reach, available depth, tool or holder
   collision, fixturing, setups, undercuts, or arbitrary tool orientations.
   Such checks require a separate setup/CAM-aware contract.

## Alternatives Considered

- **Flag every small cylindrical face:** Rejected because it misclassifies
  drilled holes and full circular topology as cutter-corner failures.
- **Treat every convexity change as an internal corner:** Rejected because
  normal outer edges and convex fillets are not constrained by round-tool
  internal clearance.
- **Require callers to select every candidate edge:** Rejected because native
  topology and solid occupancy provide deterministic classification while
  preserving the exact `EdgeN`/`FaceN` result.
- **Implement full toolpath or CAM accessibility now:** Rejected because that
  requires setup orientation, tool/holder geometry, stock allowance, and
  fixture inputs beyond the current DFM RPC contract.

## Consequences

- **Positive:** CNC pocket-corner risk becomes explainable, highlightable,
  revision-safe, and testable against exact native topology.
- **Negative / Trade-offs:** The first increment is intentionally limited to
  Z-axis internal corners and cannot establish general machinability.
- **Mitigations:** The skill and response vocabulary explicitly constrain the
  claim to internal-corner radius; later CAM-oriented work requires a new ADR.

## Verification & Acceptance Checks

- Unit tests reject invalid CNC thresholds, forward the strict MCP parameter,
  distinguish partial concave cylinders from convex/full-circle geometry, and
  verify deterministic schema exposure.
- A headless FreeCAD test creates a native PartDesign stock and square pocket,
  reports four concave vertical `EdgeN` findings, ignores the convex stock,
  and preserves shape, object count, and `state_revision`.
- Existing exact-selection behavior applies to both CNC `EdgeN` and `FaceN`
  findings without opening an Undo transaction.
- Ruff, unit, native headless, local GUI, and ADR append-only checks remain
  green. No GitHub Actions are added.
