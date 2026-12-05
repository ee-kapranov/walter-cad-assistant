# ADR-0026: Oriented CNC Access Contract

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0025](0025-lateral-cnc-swept-path-contract.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `skills`, `docs`

## Context

ADR-0023 through ADR-0025 model CNC access only along global +Z. Multi-axis
setups require a conservative way to screen an explicitly declared cutter
orientation without inferring a CAM setup, rotating the live document, or
changing the native floor classification.

## Decision

1. `audit_dfm(process: "cnc")` accepts optional `tool_axis` as a finite non-zero
   XYZ direction with a strictly positive global-Z component. The bridge
   normalizes the direction before all measurements and returns the normalized
   direction in findings and explicit rules.
2. Upward-facing internal-floor reach and obstruction sampling follow the
   declared axis. Required reach is the axial distance from the floor to the
   horizontal object/fixture access plane, not a raw vertical depth.
3. Stationary cutter and holder fixture sweeps are cylinders translated and
   oriented along the normalized axis. `tool_stickout` and holder/cutter
   intervals remain axial distances in millimeters.
4. Existing explicit `lateral_toolpath_points` remain a global +Z contract. A
   non-Z `tool_axis` with a lateral path is rejected rather than approximated.
5. Private Part shapes are used only for read-only collision checks. No
   document object, transaction, selection, camera, visibility, shape, or
   `state_revision` may change.

## Alternatives Considered

- **Approximate tilted lateral sweeps with sampled cylinders:** Rejected
  because finite sampling can miss a narrow collision.
- **Construct an oblique swept prism for every lateral segment:** Deferred
  until a separate exact swept-solid contract covers validation and topology.
- **Infer orientation from CAM setup or face normal:** Rejected because those
  objects and setup semantics are not yet represented by a stable contract.

## Consequences

- **Positive:** Center-line accessibility and fixture clearance can represent
  explicit 3+1 or 5-axis approach directions with exact native B-Rep tests.
- **Negative / Trade-offs:** Internal corner classification remains global-Z
  and oriented lateral paths are not yet supported.
- **Mitigations:** The MCP schema exposes the axis explicitly, normalization is
  deterministic, and unsupported lateral combinations fail as invalid requests.

## Verification & Acceptance Checks

- Unit tests reject zero, non-finite, downward, and lateral-non-Z inputs and
  verify normalization plus oriented reach and envelope collisions.
- A native headless test detects a stationary fixture collision along a tilted
  axis while preserving object count, shape hashes, and `state_revision`.
- Unit, Ruff, native headless, append-only ADR, GUI smoke, and local E2E
  verification remain green without GitHub Actions.

## Append-Only Log

- 2026-12-05: Decision 4 is superseded by
  [ADR-0027](0027-oriented-lateral-cnc-sweep-contract.md). Oriented lateral
  paths are now permitted under the separate exact swept-solid contract.
