# ADR-0013: Verified Manufacturing Export RPC

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0004](0004-verified-roundtrip-exports-and-native-fem.md), [ADR-0006](0006-local-json-rpc-bridge-protocol.md), [ADR-0010](0010-read-only-geometry-audit-rpc.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`

## Context

Manufacturing exports are file-producing operations, but they must not consume a
FreeCAD transaction, advance the document revision, change the native Undo
stack, or disturb the engineer's viewport. Native STEP, mesh, and DXF exporters
also use different APIs and can silently produce scale or projection errors.

The live source document may be unsaved, object labels may be renamed, and
FreeCAD feature shapes can omit enclosing Body placement. Exported geometry
therefore must be copied from stable internal object names and measured in
world space without mutating those source objects.

## Decision

1. Add a read-only `export_manufacturing` bridge method and matching thin MCP
   tool. It requires `format`, a non-empty unique `object_names` list, and an
   explicit `output_path`; no `expected_revision` is accepted.
2. Supported formats are `step`, `3mf`, `stl`, and `dxf`. Output directories
   must already exist. Existing files are rejected unless `overwrite=true`.
3. Source objects resolve only by internal `Name`. Each export uses private
   shape copies placed with the object's native `getGlobalPlacement()`.
4. STEP uses FreeCAD's native `Part.export`. STL and 3MF use native
   `Mesh.export` with an explicit, caller-visible mesh deviation.
5. DXF requires exactly one source object and one `face_sub_element` such as
   `Face6`. The selected face must be planar. The bridge creates the projection
   in a temporary hidden document with the exact face normal and `1:1` scale;
   the active viewport camera is never consulted.
6. Each format is first written to a temporary file beside the requested
   destination. The bridge re-imports that file into a temporary hidden
   document and verifies native validity, manifold status where available,
   world-space dimensions, volume, and DXF circular diameters.
7. Verification uses a dimensional tolerance of `0.01 mm` by default. Mesh
   volume is additionally allowed the configured relative mesh-volume
   tolerance because tessellation is an approximation. The result exposes all
   measured deltas and tolerances.
8. The destination is installed with an atomic replace only after verification
   succeeds. Temporary files and hidden documents are cleaned in `finally`.
9. Structured `INVALID_REQUEST` errors cover rejected arguments and missing
   geometry. `EXPORT_FAILED` covers native writer/filesystem failures and
   `VERIFICATION_FAILED` covers round-trip integrity or dimensional failures.
   No failed export is returned as successful or left at the destination.
10. The result includes `doc_name`, observed `state_revision`, stable source
    names, absolute path, format, byte size, SHA-256 digest, source and
    round-trip measurements, and `verified=true`.

## Alternatives Considered

- **Write directly to the final path and verify afterward:** Rejected because
  a failed verification would leave an untrusted manufacturing artifact.
- **Use the active camera for DXF projection:** Rejected because engineer camera
  state must remain untouched and cannot provide an exact 1:1 face normal.
- **Export directly from live feature objects:** Rejected because child feature
  shapes can omit enclosing Body placement and because exporter behavior can
  depend on visibility or display state.
- **Treat export as an undoable document mutation:** Rejected because export
  does not modify the DAG and must remain available while a Task Panel is open.

## Consequences

- **Positive:** Manufacturing artifacts are atomically published only after
  native round-trip checks, with deterministic diagnostics and no DAG changes.
- **Negative / Trade-offs:** Export latency and temporary disk usage increase;
  mesh verification must account for tessellation-induced volume error.
- **Mitigations:** Exports use private copies, temporary files, explicit object
  sets, bounded caller-controlled mesh deviation, and deterministic cleanup.

## Verification & Acceptance Checks

- Unit tests validate strict object/path/format inputs, MCP schema, read-only
  dispatch, and refusal to overwrite unless explicitly allowed.
- Headless FreeCAD tests export a native box to STEP, STL, and 3MF and verify
  bounds, volume, manifold integrity, revision preservation, and source-shape
  preservation.
- Headless FreeCAD tests export a native planar face containing a `10.00 mm`
  circular hole and verify re-imported diameter error below `0.005 mm`.
- Live GUI smoke coverage verifies one export through the loopback RPC path
  leaves document revision, camera, and Undo state unchanged.
