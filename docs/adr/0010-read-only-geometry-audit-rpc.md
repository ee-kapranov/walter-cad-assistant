# ADR-0010: Read-Only Geometry Audit RPC Contract

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0002](0002-in-process-qtimer-bridge-and-thin-mcp.md), [ADR-0003](0003-native-parametric-hygiene-and-varset.md), [ADR-0006](0006-local-json-rpc-bridge-protocol.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`

## Context

Phase 3 requires a common geometry pre-flight before DFM checks, assembly
interference repair, verified exports, and FEM meshing. These consumers need
stable kernel diagnostics from the live document without modifying its DAG,
revision, transaction history, camera, or native Undo stack.

FreeCAD object labels are mutable, while internal `Name` values are stable
within an open document. OpenCASCADE BOP checks, shape validity, closure,
solid counts, bounds, volume, and center of mass must therefore be resolved
against explicit internal names and returned as structured JSON rather than
inferred from a visual snapshot.

## Decision

1. Add a read-only `audit_geometry` bridge method and matching thin MCP tool.
2. The caller supplies a non-empty `object_names` list of internal FreeCAD
   object names. Missing objects and objects without a usable non-empty
   `Shape` fail with `INVALID_REQUEST`; labels are never accepted as aliases.
3. The bridge resolves the active or explicitly named document and executes on
   the QTimer/main GUI thread like every other bridge operation. The audit
   neither opens a transaction nor checks `expected_revision`, because it is
   read-only and must remain callable while a human Task Panel is open.
4. Each object result includes internal and display identity, type, object
   state, OpenCASCADE `check(True)` diagnostics, `isValid`, `isClosed`, shape
   topology counts, volume, axis-aligned bounding box, and center of mass.
5. The top-level result includes `doc_name`, the state revision observed before
   the audit, the configured interference threshold, per-object results,
   unordered pair results, and aggregate `valid_geometry` and `interference`
   booleans. The operation must not call `recompute()`, `Gui.updateGui()`, or
   any document mutation method.
6. The audit preserves the raw measured values. Interpretation of pairwise
   contact versus collision is defined separately by
   [ADR-0011](0011-volume-thresholded-interference-classification.md).

## Alternatives Considered

- **Reuse `inspect_document()`:** Rejected because inspection must remain
  compact and does not own expensive OpenCASCADE kernel checks or pairwise
  intersections.
- **Treat audits as managed writes:** Rejected because a read-only operation
  must not consume an Undo transaction, block active edit mode, or advance the
  document revision.
- **Resolve objects by label:** Rejected because labels can be duplicated and
  renamed by the engineer, making mutations and engineering reports ambiguous.

## Consequences

- **Positive:** DFM, export, FEM, and assembly workflows share one deterministic
  source of geometry validity and measurement.
- **Negative / Trade-offs:** OpenCASCADE checks and pairwise BOP operations can
  be expensive on large assemblies and currently share the QTimer call budget.
- **Mitigations:** The caller selects the object set explicitly; later analysis
  tooling can batch or narrow requests without changing this contract.

## Verification & Acceptance Checks

- Unit tests verify read-only dispatch, strict object-name validation, and MCP
  schema registration.
- Headless FreeCAD tests verify measured boxes, BOP diagnostics, and unchanged
  state revision after repeated audits.
- Local Ruff, unit, FreeCAD headless, live GUI, and append-only ADR checks must
  pass.
