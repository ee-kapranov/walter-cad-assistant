# ADR-0024: CNC Fixture Swept-Envelope Contract

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0023](0023-cnc-z-axis-tool-reach-contract.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `skills`, `docs`

## Context

ADR-0023 deliberately stops at global +Z center-line reach and obstruction
screening. A setup can still be unsafe when a cutter or holder clears the
workpiece but sweeps through fixture geometry. A bounded contract can screen
these collisions when the engineer identifies fixture objects and the tool
envelope dimensions without claiming full CAM or arbitrary-axis simulation.

## Decision

1. `audit_dfm(process: "cnc")` optionally accepts a non-empty
   `fixture_object_names` list together with `tool_diameter`,
   `holder_diameter`, and `tool_stickout`, all in millimeters. Fixtures must
   be disjoint from machining target names.
2. Fixture screening remains read-only. It validates targets and fixtures with
   private world-space native shape copies and never changes the live DAG,
   `state_revision`, selection, or Undo history.
3. For each upward-facing internal floor identified by ADR-0023, the cutter
   sweep is a global +Z cylinder from the floor to the cutter stickout limit.
   The holder sweep continues from that limit to the maximum Z of the target
   or fixture set using the holder diameter.
4. A common solid volume above the existing `interference_threshold` produces
   `TOOL_CUTTER_COLLISION` or `TOOL_HOLDER_COLLISION`. Results identify the
   exact target floor `FaceN`, fixture internal name, matching fixture face
   names, envelope dimensions, collision volume, and global +Z tool axis.
5. Existing fixture highlighting selects the target floor through the common
   DFM highlighting path. It does not clear or otherwise replace the
   engineer's selection.
6. A request that supplies fixture names without all three envelope dimensions
   is invalid. Envelope dimensions are not accepted for non-CNC processes and
   cannot be inferred from FreeCAD object metadata.

## Alternatives Considered

- **Center-line-only fixture rays:** Rejected because holder radius and cutter
  diameter are the failure modes this increment is intended to expose.
- **Require a complete CAM toolpath:** Rejected as out of scope for a DFM
  preflight; it would require controller, setup, and NC-path contracts.
- **Fuse cutter and holder into one envelope:** Rejected because separate
  findings identify whether the cutting segment or holder caused the clash.
- **Analyze arbitrary tool orientations:** Deferred because this contract is
  intentionally limited to the existing global +Z setup model.

## Consequences

- **Positive:** Common Z-axis cutter/holder versus fixture collisions become
  explainable, volume-thresholded, and exact-sub-element findings.
- **Negative / Trade-offs:** Cylinders are evaluated at each candidate
  floor center, so lateral toolpath intent, tapered tools, stock allowance,
  undercuts, multi-setup access, and non-vertical machining remain unmodeled.
- **Mitigations:** The MCP schema makes envelope dimensions explicit, scope
  limitations remain conservative, and unsupported CAM concepts require a
  new ADR rather than silent expansion.

## Verification & Acceptance Checks

- Unit tests reject incomplete, non-positive, and overlapping fixture inputs;
  verify strict MCP forwarding/schema; classify cutter and holder collisions;
  and preserve state plus exact highlighting.
- A native headless test creates an open square pocket with a fixture outside
  the cutter radius but inside the holder radius and verifies that only the
  holder collision is reported while shape hashes, object count, and
  `state_revision` remain unchanged.
- Ruff, unit, native headless, append-only ADR, local GUI smoke, and E2E checks
  remain green without GitHub Actions.
