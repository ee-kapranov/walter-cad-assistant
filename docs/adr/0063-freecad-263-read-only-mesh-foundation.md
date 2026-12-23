# ADR-0063: FreeCAD 26.3 Compatibility and Read-Only Mesh Foundation

- **Status:** Accepted
- **Date:** 2026-12-23
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge`, `walter_tools`, `tests`, `docs`

## Context

FreeCAD 26.3.0 removes `App::VarSet.getExpression`, while preserving
`ExpressionEngine`, and the runtime's Coin/Qt capture stack can fail when a
single `saveImage` signature or a host-invisible Flatpak path is assumed.
Sketch constraint failures also need structured solver diagnostics before the
dispatcher aborts the atomic transaction. Pairwise collision checks that compare
sequential `PartDesign` history can report self-collisions instead of comparing
the Body Tip with other bodies.

W.A.L.T.E.R. also needs bounded native mesh inspection without adding MCP
methods or requiring external mesh libraries. FreeCAD 26.3 exposes native mesh
sections, solid/manifold checks, geometry metrics, and ray intersections.

## Decision

1. Property expressions are read from `ExpressionEngine` first, with a guarded
   legacy `getExpression` fallback for FreeCAD 1.1.x compatibility.
2. Viewport capture probes supported `saveImage` forms, validates PNG output,
   and falls back through Coin3D `renderToImage` and a guarded `QWidget.grab`.
   Failures include the phase, attempted methods, exception, path, and Flatpak
   remediation where applicable.
3. Sketch geometry and constraint failures retain solver status, DoF,
   conflict/redundancy indices, and the FreeCAD exception before transaction
   rollback. Sketch and DatumPlane responses include world-space local-X,
   local-Y, and normal vectors.
4. Geometry audits canonicalize every selected `PartDesign` feature to its
   owning Body Tip. Repeated same-Body selections produce
   `SAME_BODY_HISTORY_SKIPPED` warnings and do not become collision pairs.
5. `Mesh::Feature` inspection is available through existing document and
   semantic-snapshot reads. It returns compact topology metrics, placement, and
   a deterministic geometry hash; it never returns raw point dumps.
6. Native reusable tools `mesh_section_inspector` and
   `mesh_to_brep_deviation` use `Mesh.crossSections()` and
   `Mesh.nearestFacetOnRay()` respectively. Both are read-only in operation and
   are exposed only through the existing `run_reusable_tool` MCP method.
7. The `local` MCP toolset remains exactly 16 entries. No MCP tools, external
   mesh services, `open3d`, `trimesh`, legacy CAD generators, or GitHub Actions
   are introduced.

## Alternatives Considered

- **Use `getExpression` with exception fallback:** Rejected because the missing
  method is expected in 26.3 and should not drive the normal read path.
- **Convert meshes to BRep for all queries:** Rejected because conversion is
  lossy, expensive, and unnecessary for read-only mesh inspection.
- **Add dedicated mesh MCP methods:** Rejected because the existing semantic
  query and reusable-tool surfaces preserve the zero-growth MCP contract.
- **Nearest vertex distance:** Rejected because it does not measure surface
  deviation; native ray intersection is more representative of tessellation
  error.

## Consequences

- **Positive:** Stable inspection across FreeCAD 1.1.x and 26.3.0, actionable
  viewport/sketch failures, and bounded mesh analysis without protocol growth.
- **Positive:** Collision reports compare final physical solids rather than
  intentional PartDesign feature history.
- **Negative / Trade-Offs:** Ray-based deviation is a directional surface sample
  and remains dependent on the selected sample density.
- **Mitigations:** Epsilon-offset bidirectional rays, bounded sample counts,
  explicit missed-sample reporting, and a synthetic angled/holed visor test
  keep the measurements deterministic and reviewable.

## Verification & Acceptance Checks

- `uv run pytest` focused unit suites cover expression compatibility,
  viewport diagnostics, sketch failure serialization, and same-Body filtering.
- FreeCAD 26.3 headless tests cover YZ-plane basis vectors, `Mesh::Feature`
  summaries, cross-sections, circular-hole detection, and mesh/BRep deviation.
- `./scripts/verify_local.sh` runs the repository-wide unit, lint, ADR, headless,
  and available GUI checks.
- A unit assertion verifies the `local` MCP toolset remains exactly 16.
