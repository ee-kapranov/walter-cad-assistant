# ADR-0087: Local B-Rep Clearance Verification and Visual-Triggers-Math QA Contract

- **Status:** Accepted
- **Date:** 2027-01-02
- **Deciders:** Engineer / W.A.L.T.E.R. / O.S.C.A.R.
- **Supersedes:** None
- **Extends:** [ADR-0010](0010-read-only-geometry-audit-rpc.md), [ADR-0011](0011-volume-thresholded-interference-classification.md), [ADR-0012](0012-world-space-geometry-audits.md), [ADR-0075](0075-universal-oscar-image-routing.md), [ADR-0083](0083-spatial-coordinate-frames-and-distance-queries.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs`

## Context

`oscar.analyze_model_renders` inspects 2D viewport PNGs and emits compact
coverage, blank-render, and diff-region diagnostics tagged with
`evidence_scope="2d_raster_advisory"` and `requires_brep_verification=true`.
Previously, W.A.L.T.E.R. had global whole-solid `audit_geometry` (with
optional `measure_pairs`) but no dedicated read-only local-region OpenCASCADE
B-Rep clearance check to isolate a suspected 3D ROI or section plane, and its
QA/skill instructions did not explicitly prohibit treating 2D render results as
3D geometric verdicts or dismissing them via global `BoundBox` equality.

Two parts can share identical global `BoundBox` extents or touch at a remote
flange while still colliding or having insufficient clearance inside a local
region of interest.

## Decision

1. **Add read-only `brep_local_clearance` RPC and MCP tool:**
   - Registered as a read-only auditing method in `walter_bridge` and exposed in
     `CORE` and `READ_ONLY` (covering `qa_readonly`, `builder`, and other role
     toolsets). Core MCP tool count increases from **76** to **77**; `--toolsets local`
     remains **16**.
   - Never mutates the document, never calls `doc.recompute()`, and leaves
     `state_revision` unchanged.
   - Auto-records verification entries with `source="auto:brep_local_clearance"`.

2. **Local 3D ROI and optional section-plane contract:**
   - Accepts `object_names` (2..16 internal FreeCAD `Name` values; PartDesign
     feature history within a single `Body` collapses to its `Tip` with
     `SAME_BODY_HISTORY_SKIPPED` warnings, matching `audit_geometry`).
   - Requires exactly one world-space ROI specification:
     - `region_box`: `[x_min, y_min, z_min, x_max, y_max, z_max]` with
       strictly increasing bounds per axis, OR
     - `center`: `[x, y, z]` paired with either `half_extents` (`[hx, hy, hz]`,
       each `> 0`) or scalar `radius` (`> 0`).
   - Clips each canonical world-space shape (`world_shape_copy`) to the ROI box
     via OpenCASCADE `common()`.
   - For each pair where both shapes intersect the ROI, computes:
     - `local_common_volume_mm3` via `common().Volume` (thresholded by
       `interference_threshold`, default `0.05 mm^3`),
     - `local_distance_mm` and world witness points via `distToShape`,
     - `fit_class` via `classify_clearance` (`contact_max_mm=0.05`,
       `tight_fit_max_mm=0.20`, `clearance_fit_max_mm=0.50`),
     - optional `meets_min_clearance` check when `min_required_clearance_mm` is
       provided,
     - optional `section_plane` (`point`, `normal`) cross-section distance and
       overlap check (`DEFAULT_SECTION_TOLERANCE_MM = 1e-4`).
   - Marks pairs where at least one shape does not enter the ROI as
     `status="outside_region"` (`fit_class="outside_region"`).
   - Tags every response with `verification_scope="brep_local_3d"`.

3. **Visual-Triggers-Math QA contract:**
   - `oscar.analyze_model_renders` (`evidence_scope="2d_raster_advisory"`,
     `requires_brep_verification=true`) is strictly advisory.
   - Any suspected 2D render region or diff MUST trigger an OpenCASCADE B-Rep
     check (`brep_local_clearance` on the suspected 3D region / section plane,
     and/or `audit_geometry` with `measure_pairs`).
   - 2D render output MUST NEVER serve as a 3D geometric verdict and MUST NEVER
     be dismissed via global `BoundBox` equality.

## Consequences

- `walter-qa` and other W.A.L.T.E.R. agents can mathematically verify localized
  interference, contact, or clearance inside any suspected 3D region without
  mutating the model or running ad-hoc Python.
- Global `BoundBox` equality can no longer mask localized B-Rep interference or
  gaps during QA review.

## Append-Only Log

- 2027-01-02: Accepted and implemented on `feat/brep-local-clearance-qa-contract`.
