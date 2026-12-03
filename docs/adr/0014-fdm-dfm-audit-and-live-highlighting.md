# ADR-0014: FDM DFM Audit and Live Highlighting RPC

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0004](0004-verified-roundtrip-exports-and-native-fem.md), [ADR-0006](0006-local-json-rpc-bridge-protocol.md), [ADR-0010](0010-read-only-geometry-audit-rpc.md), [ADR-0011](0011-volume-thresholded-interference-classification.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `skills`, `tests`

## Context

Phase 3 geometry audits identify invalid shapes and assembly intersections, but
do not classify process-specific manufacturability defects or connect those
defects to visible FreeCAD sub-elements. Engineers also need DFM findings to
remain associated with stable internal object names rather than mutable labels
or screenshots.

The first DFM increment must stay native and conservative. General wall
thickness and support-angle analysis for arbitrary curved B-Rep topology is
outside the scope of a reliable small milestone. A bounded planar-face FDM
implementation can provide useful enclosure checks while exposing its scope in
the response.

## Decision

1. Add a read-only `audit_dfm` bridge method and matching strict MCP tool. The
   required `object_names` resolve only by internal FreeCAD `Name`. The accepted
   initial `process` value is `fdm`.
2. FDM accepts a positive `min_wall_thickness` in millimeters (default `0.8`)
   and `max_overhang_angle` in degrees between `0` and `90` (default `45`).
   The existing `interference_threshold` remains configurable and defaults to
   `0.05 mm³`.
3. The audit reuses `audit_geometry` measurements on private world-space shape
   copies. It never opens a transaction, accepts `expected_revision`, calls
   `recompute()`, or changes document state, camera, visibility, or Undo
   history.
4. The initial minimum-wall check considers only pairs of disjoint planar
   faces with opposing normals. A pair violates the rule when the native
   OpenCASCADE `distToShape` result is below `min_wall_thickness`; the
   `FaceN` pair and millimeter measurement are returned.
5. The initial overhang check considers only planar faces. Downward-facing
   planes are measured as `asin(-normal.z)` relative to a vertical wall:
   a vertical wall is `0°` and a horizontal underside is `90°`. A finding is
   emitted when the measured angle exceeds `max_overhang_angle`.
6. Pairwise collisions from `audit_geometry` become `ASSEMBLY_INTERFERENCE`
   violations containing both stable object names and the measured common
   volume. Invalid or unsupported input is surfaced as `INVALID_REQUEST`;
   unsupported topology is reported as a scope limitation, not as a passing
   geometric claim.
7. `highlight=false` is the headless default. With `highlight=true`, the
   dispatcher requires a FreeCAD GUI and adds the reported native
   `FaceN`/`EdgeN` selections through `Gui.Selection.addSelection`. It must not
   clear the engineer's selection. This changes GUI selection only: it does
   not open a document transaction, advance `state_revision`, or modify the
   camera, object visibility, display mode, DAG, or Undo stack.
8. Results include `doc_name`, observed `state_revision`, process, evaluated
   rule values, the nested geometry audit, ordered `violations`, a
   `scope_limitations` array, a `valid` aggregate, and exact `highlighted`
   selections.

## Alternatives Considered

- **Treat DFM as a managed write:** Rejected because analysis must remain
  available during Task Panel edit mode and must not consume native Undo
  history. GUI highlighting is documented as the sole optional side effect.
- **Claim arbitrary B-Rep wall-thickness support immediately:** Rejected because
  curved, beveled, tapered, and complex multi-body topology require a separate
  medial-axis or local-sectioning strategy and could produce unsafe false
  negatives.
- **Clear and replace the engineer's selection for highlighting:** Rejected
  because adding exact findings preserves existing live selection provenance
  and remains less disruptive to co-editing.

## Consequences

- **Positive:** Engineers receive actionable native sub-element findings that
  can be repaired while W.A.L.T.E.R. remains connected to the live model.
- **Negative / Trade-offs:** The initial rule engine is intentionally limited
  to planar FDM geometry; it does not cover curved walls or process-specific
  material behavior.
- **Mitigations:** Responses expose scope limitations and measured values.
  Additional native geometry strategies require separate extensions or ADRs.

## Verification & Acceptance Checks

- Unit tests validate strict FDM parameters, deterministic findings, collision
  propagation, and GUI-free operation.
- FreeCAD headless tests audit a native thin box, detect its sub-millimeter
  opposing-face distance, detect its underside overhang, and preserve the
  document revision and shape.
- Live GUI smoke coverage verifies exact `FaceN` highlighting while revision,
  camera, visibility, object count, and Undo stack remain unchanged.
- Ruff, unit, native headless, live GUI, and append-only ADR checks must pass.
