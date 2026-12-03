# ADR-0015: Native FEM RPC and Solver Lifecycle

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0004](0004-verified-roundtrip-exports-and-native-fem.md), [ADR-0006](0006-local-json-rpc-bridge-protocol.md), [ADR-0010](0010-read-only-geometry-audit-rpc.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `skills`

## Context

ADR-0004 selected FreeCAD's native FEM workbench, Gmsh, and CalculiX for live
engineering analysis, but the protocol, solver lifecycle, result contract,
timeouts, and cleanup behavior remain unspecified. A bridge-level implementation
must preserve the live DAG and native Undo while controlling external meshing
and solving processes that can otherwise block the Qt main thread indefinitely.

## Decision

1. Add a read-only `get_fem_capabilities` RPC and strict MCP tool. It reports the
   availability and import paths of the native FEM modules plus the discovered
   `gmsh` and `ccx` binaries. It never requires an active document.
2. Add one managed write method, `run_fem_analysis`, requiring
   `expected_revision`. It creates native `Fem::FemAnalysis`,
   `Fem::FemSolverObjectPython`, material, Gmsh mesh, fixed constraints, force or
   pressure loads, and native FEM result objects in one `WALTER:` transaction.
   A single FreeCAD Undo reverts the complete analysis setup and imported
   results.
3. The accepted analysis types are `static` and `frequency`. Static analysis
   returns maximum displacement and von Mises stress, plus safety factor when a
   yield strength is supplied. Frequency analysis returns ordered modal
   frequencies and mode result identities.
4. Before any FEM object is created, the call audits the selected native shape
   with `audit_geometry`. Invalid, non-closed, multi-invalid, or BOP-failing
   geometry is rejected without starting a solver.
5. Gmsh is driven through FreeCAD's `GmshTools`, with a bounded
   `QProcess.waitForFinished()` deadline. CalculiX input generation and result
   import use FreeCAD's native `FemToolsCcx`; the final `ccx` subprocess is
   executed with an explicit timeout. Neither process is detached.
6. Missing workbench modules or solver binaries return
   `WORKBENCH_UNAVAILABLE` or `SOLVER_UNAVAILABLE`. Meshing failures return
   `MESH_FAILED`, solver/pre-result failures return `SOLVER_FAILED`, and enforced
   deadlines return `TIMEOUT_EXCEEDED` with stage diagnostics.
7. Temporary Gmsh and CalculiX working directories are removed in `finally`
   whether analysis succeeds or fails. Native in-memory mesh and result data
   remain in the committed document only after a successful solve.
8. Optional heatmap capture is available only for static GUI sessions. The
   bridge applies native FEM mesh node colors, captures the image through the
   existing viewport camera-preserving path, resets node colors, and restores
   every pre-existing object's visibility. The MCP layer streams the resulting
   PNG as image content. User camera pose controls (position, orientation,
   mapping, focal distance, aspect ratio, and projection height) are restored;
   Coin3D may recalculate near/far clipping planes for the newly added FEM
   result scene.
9. The MCP client accepts a per-call timeout capped at 60 seconds. FEM requests
   remain non-retryable because a network timeout has an unknown mutation
   outcome.

## Alternatives Considered

- **Unbounded FreeCAD FEM task-panel helpers:** Rejected because the existing
  helpers can wait indefinitely and may open GUI dialogs.
- **Headless STEP export plus external solver scripts:** Rejected because it
  detaches analysis from the live native DAG, loses face references, and breaks
  native Undo.
- **Read-only ephemeral FEM:** Rejected because creating native analysis and
  result objects is observable work that must be revision-locked and undoable,
  not hidden outside the transaction model.

## Consequences

- **Positive:** Structural static and modal analysis runs against live native
  geometry with bounded external processes, structured metrics, heatmap output,
  and one-step rollback.
- **Negative / Trade-offs:** Meshing and solving remain synchronous QTimer work;
  the GUI cannot accept another bridge mutation while the bounded solve runs.
- **Mitigations:** Strict preflight, overall stage deadlines, explicit client
  timeout propagation, no retry after uncertain writes, and deterministic
  temporary-directory cleanup constrain blocking and failure impact.

## Verification & Acceptance Checks

- Unit tests verify strict schemas, capability diagnostics, stage errors,
  client timeout propagation, and dispatcher transaction registration.
- A FreeCAD headless static cantilever benchmark (`100 x 10 x 10 mm`, `100 N`,
  steel) verifies displacement and bending stress within 5% of analytical
  Euler-Bernoulli values and leaves all native FEM objects undoable.
- A headless frequency solve verifies ordered positive modal frequencies and
  native result objects.
- A live GUI FEM harness verifies static heatmap streaming, exact camera-pose
  and pre-existing visibility restoration, and one-step Undo.
- Ruff, unit, headless FreeCAD, live GUI, append-only ADR, and forbidden-legacy
  checks pass using local hooks only.
