# ADR-0012: World-Space Geometry Audit Measurements

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0010](0010-read-only-geometry-audit-rpc.md), [ADR-0011](0011-volume-thresholded-interference-classification.md)
- **Affected Modules:** `walter_bridge`, `tests`

## Context

FreeCAD `PartDesign::Body` placement is not consistently reflected in the
`Shape` coordinates exposed by its child features. A child additive feature
can report a local bounding box and a zero local `Shape.Placement`, while its
`getGlobalPlacement()` includes the containing Body transform. Raw pairwise
`common()` operations on child `Shape` values therefore produce false assembly
collisions when Body placements differ.

The audit contract is intended for assembly and DFM decisions, so object
measurements must represent the positions visible in the FreeCAD document
rather than incidental local feature coordinates.

## Decision

1. Geometry audits operate on private shape copies placed at each object's
   native `getGlobalPlacement()`.
2. All reported bounds, centers of mass, BOP diagnostics, and pairwise
   `common()` volumes use those world-space copies.
3. If a supported FreeCAD object exposes no `getGlobalPlacement()`, its existing
   shape placement remains authoritative.
4. Original shapes and object `Placement` properties are never modified.
5. A shape is copied and placed before measurement; the audit never writes the
   transformed shape back into the document.

## Alternatives Considered

- **Use child feature `Shape` directly:** Rejected because enclosing Body
  translations and rotations are omitted.
- **Require callers to audit Body objects only:** Rejected because selected
  sub-assemblies and specific generated features are useful audit targets and
  the API already resolves stable internal names.
- **Mutate and restore `Shape.Placement`:** Rejected because any exception path
  could disturb the live DAG and the requirement is read-only.

## Consequences

- **Positive:** Audit measurements agree with visible FreeCAD assembly
  placement, and pairwise intersections remain valid for selected native
  features inside moved Bodies.
- **Negative / Trade-offs:** Each object may allocate one shape copy per audit.
- **Mitigations:** Object sets remain explicit and bounded by the caller, and
  copies are discarded immediately after use.

## Verification & Acceptance Checks

- A translated second Body reports clear geometry at `0.2 mm` separation and
  collision at `0.5 mm` overlap.
- World-space bounding boxes and centers match the Body translation.
- Repeated audits leave original shape placement, geometry, and state revision
  unchanged.
