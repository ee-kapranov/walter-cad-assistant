# ADR-0011: Volume-Thresholded Interference Classification

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0004](0004-verified-roundtrip-exports-and-native-fem.md), [ADR-0010](0010-read-only-geometry-audit-rpc.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`

## Context

Exact coincident faces and floating-point BOP noise can produce tiny positive
common volumes even when assembly parts are intended to touch. Reporting every
positive result as interference would make Phase 3 collision audits unusable
for nominally mated models.

The engineering plan specifies a configurable interference threshold, with
`0.05 mm³` as the nominal default, and requires a clearance case, an exact flush
contact, and a meaningful overlap to classify consistently.

## Decision

1. `audit_geometry` computes every unordered pair from the supplied object
   set exactly once using the native `Shape.common(other)` operation.
2. Each pair includes the two stable object names, raw `common_volume`, the
   applied `interference_threshold`, and a classification:
   - `clear` when `common_volume == 0`
   - `contact_or_noise` when `0 < common_volume <= threshold`
   - `collision` when `common_volume > threshold`
3. The aggregate pair flag `interference` is true only for `collision`.
4. The default threshold is `0.05 mm³`. A finite, non-negative caller override
   is accepted; negative, boolean, infinite, and non-numeric values are
   rejected as `INVALID_REQUEST`.
5. Duplicate internal object names in one request are rejected. Audits never
   create self-pairs.
6. Raw volume is always preserved so AI and engineer clients can inspect the
   numerical evidence independently of the selected policy threshold.

## Alternatives Considered

- **Any positive volume means collision:** Rejected because exact contact and
  BOP floating-point noise produce false positives.
- **Distance-only collision detection:** Rejected because penetrating volume is
  directly available from native OpenCASCADE shapes and matches the plan's
  acceptance matrix.
- **A fixed threshold with no override:** Rejected because tolerances differ
  across manufacturing and assembly scales.

## Consequences

- **Positive:** Flush assemblies remain quiet while substantive overlaps
  produce deterministic, auditable collision results.
- **Negative / Trade-offs:** A shallow collision below the configured volume
  can be intentionally classified as `contact_or_noise`.
- **Mitigations:** Every result exposes the raw volume and effective threshold,
  allowing the caller to select a stricter policy when needed.

## Verification & Acceptance Checks

- `0.2 mm` clearance classifies `clear`.
- Exact flush contact does not set the aggregate interference flag.
- `0.5 mm` overlap in the reference 10 mm cubes classifies `collision`.
- Threshold override tests prove that the same raw volume can change
  classification without changing geometry.
- Unit and headless tests reject invalid or duplicate threshold/object inputs.
