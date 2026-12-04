# ADR-0016: Native TechDraw and Semantic Snapshot Contract

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0001](0001-live-freecad-dag-source-of-truth.md), [ADR-0002](0002-in-process-qtimer-bridge-and-thin-mcp.md), [ADR-0006](0006-local-json-rpc-bridge-protocol.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `skills`, `docs`

## Context

Phase 3 already provides geometry audit, verified manufacturing exports, DFM
highlighting, and native FEM. The remaining documentation outputs need to stay
connected to the live FreeCAD DAG: human-readable model diffs require a
deterministic semantic snapshot, and engineering drawings must be native
TechDraw objects that remain editable in FreeCAD. Neither operation may replace
the live document with an external generation script.

## Decision

1. Add a read-only `export_semantic_snapshot` RPC and MCP tool. It serializes
   stable document identity, the ordered feature DAG, expressions, VarSet and
   legacy Spreadsheet parameter metadata, shape bounds/metrics, and Sketcher
   constraints into UTF-8 JSON with sorted object keys and a trailing newline.
2. Snapshot output defaults for a saved document to
   `<document-stem>.fcstd.snapshot.json` beside the source `.FCStd` file. An
   unsaved document requires an explicit `output_path`; the parent directory
   must already exist and the suffix must be `.fcstd.snapshot.json`.
3. Snapshot publication is atomic: content is written to a temporary file and
   moved into place only after serialization and hashing. The operation is
   read-only with respect to the FreeCAD document, returns the observed
   `state_revision`, and is retry-safe.
4. Volatile GUI state, save timestamps, temporary object names, file contents,
   and wall-clock values are excluded from snapshots. Repeated snapshots of the
   same semantic document state are byte-for-byte identical.
5. Add one managed write method, `create_techdraw_page`, requiring
   `expected_revision`. It creates a native `TechDraw::DrawPage`, SVG template,
   `TechDraw::DrawProjGroup`, Front/Top/Right projections, and native
   `TechDraw::DrawViewDimension` objects for overall projected width, height,
   and depth.
6. Overall dimension endpoints are derived from live world-space geometry
   projected through each native TechDraw view. Dimensions therefore remain
   linked native drawing objects rather than fixed annotation text.
7. The TechDraw operation creates all objects in one `WALTER:` transaction.
   A failed recompute or object setup aborts the transaction, and one FreeCAD
   Undo removes the complete page. The engineer's existing model geometry,
   camera, revision-locking behavior, and source object visibility are
   preserved.
8. TechDraw object and template errors return `WORKBENCH_UNAVAILABLE` or
   `INVALID_REQUEST` with actionable diagnostics. Neither capability infers
   availability from active GUI state; page creation must also work in headless
   FreeCAD for automated verification.

## Alternatives Considered

- **Geometry regeneration for snapshots:** Rejected because semantic diffs must
  describe the live DAG and expressions, not a second model source of truth.
- **External PDF/SVG drawing generation:** Rejected because it would produce
  disconnected artifacts and lose FreeCAD's native dimensions and page editing.
- **Arbitrary annotation text for dimensions:** Rejected because it can drift
  from model geometry and does not meet native-first engineering requirements.
- **Always writing snapshots next to the source automatically:** Rejected for
  unsaved documents because no stable source path exists.

## Consequences

- **Positive:** Model changes become reviewable as deterministic semantic
  diffs, and generated drawings stay editable and linked inside the native
  FreeCAD document.
- **Negative / Trade-offs:** Projection groups, template loading, and dimension
  recomputation make drawing generation dependent on the installed FreeCAD
  TechDraw workbench and its version-specific projection behavior.
- **Mitigations:** Use native projection APIs verified for FreeCAD 1.1, validate
  source geometry and generated TechDraw objects before commit, and cover the
  contract with headless plus live GUI harnesses.

## Verification & Acceptance Checks

- Two snapshot exports of unchanged in-memory geometry produce identical bytes
  and SHA-256 hashes without changing `state_revision`.
- A controlled VarSet or feature change updates only the expected semantic
  fields; saved and unsaved output-path behavior is tested.
- Headless TechDraw creation produces a page, template, three projection views,
  and three native overall dimensions from a valid solid.
- A live GUI harness proves model geometry, camera, visibility, and existing
  source state remain intact and a single Undo removes the complete drawing.
- Unit schema/client forwarding tests, headless FreeCAD tests, live GUI tests,
  Ruff, append-only ADR checks, and the local pre-commit hook pass.
