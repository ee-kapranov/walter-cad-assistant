# ADR-0029: CNC Stock Containment and Allowance Contract

- **Status:** Accepted
- **Date:** 2026-12-05
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0024](0024-cnc-fixture-swept-envelope-contract.md), [ADR-0028](0028-tapered-cnc-envelope-contract.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs`

## Context

The CNC DFM contract checks geometry, tool access, and explicit tool envelopes,
but it cannot verify that a finished native workpiece is fully contained in an
explicit raw-stock solid with a requested allowance. Treating stock as a normal
fixture would report the intended solid overlap as assembly interference.

## Decision

1. A CNC `audit_dfm` request may provide `stock_object_name` and
   `stock_allowance` together. The allowance is a finite non-negative distance
   in millimetres, and the stock and finished/fixture names must be disjoint.
2. The named stock is resolved by internal `Name`, copied in world space, and
   audited as an independent valid native solid. Its intentional overlap with
   finished workpieces is not entered into assembly interference pairs.
3. For each target shape, a private B-Rep `target.cut(stock).Volume` operation
   verifies full containment. A volume above the request's existing
   interference threshold produces `STOCK_CONTAINS_PART`.
4. Axis-aligned world bounding boxes produce six directed margins (`-x`, `+x`,
   `-y`, `+y`, `-z`, `+z`). The smallest margin below `stock_allowance`
   produces `MIN_STOCK_ALLOWANCE` with the complete margin map and limiting
   side.
5. Stock findings are read-only. They report object names and stock geometry
   separately from the workpiece geometry audit, preserve live shape,
   selection, revision, camera, visibility, and Undo state, and never infer
   CAM paths, curved-surface accessibility, undercuts, or setup count.

## Alternatives Considered

- **Treat stock as a fixture:** Rejected because intended workpiece containment
  is indistinguishable from fixture interference in the existing pair model.
- **Use a general 3D shape offset:** Rejected because OpenCASCADE offset
  failures on concave or blended topology would make the baseline contract
  less deterministic than an explicit bounded box allowance.
- **Infer stock from CAM objects:** Rejected because workbench/controller setup
  semantics are external to the stable native DFM request contract.

## Consequences

- **Positive:** Native stock geometry receives deterministic containment and
  bounded allowance checks without contaminating normal collision results.
- **Negative / Trade-offs:** The allowance margins are axis-aligned and
  conservative for curved or rotated stock; this is not complete local
  surface-clearance analysis.
- **Mitigations:** Findings expose all six margins and exact containment volume,
  and the skill explicitly limits claims to the supported envelope model.

## Verification & Acceptance Checks

- Unit tests verify validation, disjoint names, containment findings, limiting
  axis, complete margin metadata, and MCP schema bounds/forwarding.
- A native headless FreeCAD test compares an exactly compliant stock envelope
  with an insufficient allowance, verifies outside-volume detection, and
  preserves shape hashes, object count, revision, and Undo state.
- Ruff, unit tests, headless FreeCAD tests, append-only ADR enforcement, GUI
  smoke harnesses, and local E2E verification remain green without GitHub Actions.
