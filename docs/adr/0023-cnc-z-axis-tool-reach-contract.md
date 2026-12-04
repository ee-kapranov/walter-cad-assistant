# ADR-0023: CNC Z-Axis Tool-Reach Contract

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0022](0022-cnc-internal-corner-dfm-contract.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `skills`, `docs`

## Context

ADR-0022 intentionally limits CNC DFM to internal-corner radius. The remaining
Phase 3 CNC scope calls for conservative reach and accessibility checks, but
full tool, holder, fixture, setup, and CAM evaluation requires substantially
more input. A bounded geometry-only increment can still identify upward-facing
internal floors that are too deep for a declared tool reach or are blocked from
a global +Z approach.

## Decision

1. The existing `audit_dfm(process: "cnc")` contract accepts
   `max_tool_reach` in millimeters. It defaults to `50.0`, accepts zero to
   disable the depth cap, and rejects non-finite or negative values.
2. The audit remains read-only and evaluates private world-space native shape
   copies after the shared geometry preflight. It does not open a transaction,
   change the DAG, revise `state_revision`, or modify camera, visibility, or
   Undo history.
3. A candidate internal floor is a planar `FaceN` whose outward normal is
   parallel to global +Z and whose center lies below the shape's global maximum
   Z. Exterior top faces are therefore excluded.
4. Required reach is measured as the floor-center Z distance to the shape
   bounding-box maximum Z. A distance above a non-zero `max_tool_reach` is
   returned as `MAX_TOOL_REACH` on the exact floor `FaceN`.
5. Samples are probed from each candidate floor toward the shape maximum Z
   along global +Z. The first solid sample blocks top-down access and produces
   `TOOL_AXIS_OBSTRUCTION` on that exact `FaceN`, including the available
   distance before obstruction.
6. Standard through-openings are not candidates because they have no
   upward-facing floor. Existing exact-sub-element highlighting applies to both
   reach and obstruction findings without clearing the engineer's selection.
7. The rule is a conservative global-Z geometry screen, not a complete CAM or
   machinability model. It does not model holder envelopes, cutter diameter
   along the full swept path, fixtures, stock allowance, setup count,
   non-vertical tools, or arbitrary undercut geometry.

## Alternatives Considered

- **Only compare shape height:** Rejected because it cannot distinguish an
  external tall part from a pocket floor or identify a roof blocking access.
- **Analyze every upward-facing face:** Rejected because exterior top faces
  would be reported as zero-depth pockets; faces at the global top are
  excluded by construction.
- **Require selected tool geometry and a setup coordinate system:** Deferred
  because no current RPC carries those setup/CAM inputs, and geometry-only
  reach remains independently useful.
- **Perform swept-volume collision analysis:** Deferred to a future
  setup/CAM-aware contract because holder and cutter envelopes require
  explicit dimensions and toolpath intent.

## Consequences

- **Positive:** Deep and vertically obstructed CNC internal floors become
  explainable, highlightable, exact-sub-element findings with strict local
  verification.
- **Negative / Trade-offs:** The bounding-box maximum Z is a conservative
  reference plane, and center-line ray probes do not prove that the entire
  floor has a valid cutter path.
- **Mitigations:** Violations are named as a Z-axis screen, scope limitations
  remain explicit, and complete cutter/holder/setup analysis requires a new
  ADR rather than expanding this contract implicitly.

## Verification & Acceptance Checks

- Unit tests reject negative reach, expose the strict MCP schema, distinguish
  clear and blocked Z rays, and verify exact single-face highlighting.
- Native headless tests create an open PartDesign square pocket and report its
  required `FaceN` reach, then create an enclosed cavity and report the
  exact obstructed floor while preserving shape, objects, and `state_revision`.
- Existing CNC internal-corner checks, through-opening behavior, and
  geometry/collision findings remain covered by the same response.
- Ruff, unit, native headless, local GUI, E2E, and append-only ADR checks remain
  green. No GitHub Actions are added.
