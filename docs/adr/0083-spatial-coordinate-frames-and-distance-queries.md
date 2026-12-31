# ADR-0083: Spatial Coordinate Frames, Trimmed Normals, and Distance Queries

- **Status:** Accepted
- **Date:** 2026-12-31
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0012](0012-world-space-geometry-audits.md), [ADR-0039](0039-typed-read-only-project-queries.md), [ADR-0040](0040-bounded-topology-results-and-approval-metadata.md), [ADR-0076](0076-compact-defaults-and-delta-inspect.md), [ADR-0079](0079-batched-compact-queries-and-write-shape-summaries.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `docs`

## Context

Read-only spatial inspection tools in `walter_bridge` and `walter_mcp` left
several blind spots when working with rotated or nested `PartDesign::Body`,
`App::Part`, and `App::Link` hierarchies, trimmed faces, and face-to-face
clearance checks:

1. **`query_document`** could not report `body_local` vs `world` bounding boxes
   or read the plane basis (`origin_world`, `origin_body_local`,
   `local_x_world`, `local_y_world`, `normal_world`, `support`) of existing
   `Sketcher::SketchObject` and `PartDesign::Plane` objects.
2. **`query_sub_elements`** only operated in `"object_shape"` coordinates and
   evaluated face normals with `shape.normalAt(0.5, 0.5)`, which can fall
   outside the trimmed surface UV domain (for example, cylindrical hole walls
   whose V-range is `[-depth, 0]`) or inside a cutout on planar faces with
   holes.
3. **`get_selection`** did not expose `coordinate_space`, `owner_body`,
   `world_bounding_box`, `body_local_bounding_box`, or the exact minimum
   distance between two selected elements.
4. **`audit_geometry`** measured whole-solid intersection volumes but had no
   read-only `distToShape` query for targeted object or sub-element pairs.
5. **`App::Link`** objects in FreeCAD 26.3 do not expose `getGlobalPlacement()`,
   so world-space audits and queries must walk `getParentGeoFeatureGroup()`
   ancestors with a cycle guard.

## Decision

1. **Zero new core MCP tools:**
   - Extend existing read-only tools (`query_document`, `query_sub_elements`,
     `get_selection`, and `audit_geometry`) with backward-compatible optional
     parameters.
   - Core MCP tool count remains **76** and `--toolsets local` remains **16**.
   - Every operation remains strictly read-only (`state_revision` unchanged,
     no `doc.recompute()`, no document mutation).

2. **Unified `coordinate_space` contract:**
   - Supported values: `"object_shape"` (default for backward compatibility),
     `"body_local"`, and `"world"`.
   - `owner_body(obj)` resolves the owning `PartDesign::Body` via
     `TypeId == "PartDesign::Body"`, `getParentGeoFeatureGroup()`, `InList`,
     and owning-document `Group`/`OutList`.
   - `global_placement(obj)` uses `getGlobalPlacement()` when present and walks
     `getParentGeoFeatureGroup()` with cycle protection for objects such as
     `App::Link` that only expose `Placement`.
   - In `query_sub_elements`, `coordinate_space="body_local"` raises
     `INVALID_REQUEST` when the object has no owning `PartDesign::Body`.
   - In `query_document` (`fields=["spatial"]`) and `get_selection`,
     `coordinate_space="body_local"` falls back to `"object_shape"` with
     `"owner_body": null` for standalone objects outside a `Body`.
   - Compact default filter output omits `coordinate_space` when it equals
     `"object_shape"` so existing compact payloads stay unchanged.

3. **`query_document` `spatial` and `plane_basis` fields:**
   - Expand `fields` to 9 allowed values by adding `"spatial"` and
     `"plane_basis"`.
   - `spatial` returns `coordinate_space`, `owner_body`, `bounding_box`, and
     `world_bounding_box` (rounded to 4 decimals in compact mode, `-0.0`
     normalized to `0.0`).
   - `plane_basis` is populated only for `Sketcher::SketchObject` and
     `PartDesign::Plane` (omitted for other types) and returns `origin_world`,
     `origin_body_local`, `local_x_world`, `local_y_world`, `normal_world`, and
     `support`.
   - `query_document_batch` accepts `coordinate_space` per sub-query and rejects
     non-default top-level `coordinate_space` combined with `queries`.

4. **Interior trimmed-face normal evaluation (`face_normal`):**
   - For faces exposing a finite `ParameterRange` `(u0, u1, v0, v1)`, candidate
     parameters are tested in order with `isInside(valueAt(u, v), 1e-4, True)`:
     1. `Surface.parameter(CenterOfMass)` when inside the parameter range.
     2. UV midpoint `((u0 + u1) / 2, (v0 + v1) / 2)`.
     3. Deterministic interior grid fractions inside `[u0, u1] × [v0, v1]`.
   - Falls back to UV midpoint normal (and `normalAt(0.5, 0.5)` only for
     minimal mock faces without `ParameterRange`), always unit-normalized.

5. **Exact distance measurements (`measure_pairs` and `selection_distance`):**
   - `audit_geometry` accepts optional `measure_pairs` (1..32 pairs of
     `{"first": {"object_name", "sub_element"?}, "second": ...}`), evaluated
     in world space via `distToShape`. Returns `distance_measurements` (omitted
     when `measure_pairs` is not supplied) containing `first`, `second`,
     `distance_mm`, `point_first_world`, `point_second_world`, and for
     face–face pairs `normal_angle_deg` and `parallel` (`<= 0.01°` from `0°` or
     `180°`).
   - `get_selection` automatically includes `selection_distance` when exactly
     2 items are selected and both resolve to world shapes supporting
     `distToShape`.

## Consequences

- Agents can verify coordinate frames, sketch/datum orientations, trimmed face
  normals, and exact face-to-face clearances without screenshots or custom
  Python scripts.
- Existing callers using defaults receive identical payload shapes (minus
  `-0.0` normalization and accurate trimmed-face normals).
- `local` toolset count and schema footprint stay bounded.

## Append-Only Log

- 2026-12-31: Accepted and implemented in PR-1.1 (`feat/spatial-sensors-pr-1-1`).
