# ADR-0033: Safe Model-Tree Cleanup RPC

- **Status:** Accepted
- **Date:** 2026-12-05
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0008](0008-advanced-native-modeling-and-controlled-python.md), [ADR-0031](0031-controlled-python-liveness-budget.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `skills`, `docs`

## Context

Modeling and audit workflows can leave imported meshes, temporary comparison
geometry, dimensions, and DatumPlanes in the live document. The controlled
Python escape hatch correctly blocks direct `removeObject` and `ViewObject`
access because arbitrary deletion or GUI mutation would bypass typed input
validation and make cleanup behavior inconsistent.

The engineer still needs an observable, undoable, live-tree cleanup operation
that does not weaken the restricted Python policy.

## Decision

1. Add a mutating `cleanup_model_tree` RPC with `expected_revision`, optional
   `doc_name`, and two strict arrays addressed by stable object `Name`:
   `hide_object_names` and `delete_object_names`.
2. At least one array must be non-empty. Names must be unique, no object may be
   both hidden and deleted, and every requested object must exist before any
   change begins.
3. Visibility changes require an in-process FreeCAD GUI `ViewObject`. The
   operation hides requested objects and deletes requested objects through the
   normal bridge dispatcher, using modal-edit protection, revision locking,
   one `WALTER:` transaction, recompute validation, and `Gui.updateGui()`.
4. Results report `Name`, `Label`, type, and pre-cleanup visibility for each
   hidden or deleted object. A failed preflight or recompute aborts the entire
   operation.
5. Controlled Python continues to reject `removeObject` and `ViewObject`.
   Tree cleanup must use the typed RPC rather than relaxing the sandbox.

## Alternatives Considered

- **Allow controlled Python deletion and visibility changes:** Rejected because
  it broadens arbitrary execution and duplicates lifecycle policy in user code.
- **Require manual cleanup in FreeCAD:** Rejected because the AI cannot complete
  the model transaction and leaves the documented sandbox limitation as an
  expected workflow failure.
- **Auto-delete heuristic temporary objects:** Rejected because labels and
  object types do not reliably identify which user geometry is disposable.

## Consequences

- **Positive:** AI modeling sessions can leave a clean, inspectable live model
  without bypassing transaction, revision, audit, or GUI-thread guarantees.
- **Negative / Trade-offs:** Callers must explicitly list objects by internal
  `Name`; the system does not infer ownership from labels or types.
- **Mitigations:** `inspect_document` provides the names, and validation rejects
  missing, duplicate, or conflicting requests before mutation.

## Verification & Acceptance Checks

- Unit tests verify successful hide/delete cleanup, all-or-nothing preflight,
  strict MCP input schemas, and continued controlled-Python rejection.
- `pytest tests/unit/test_dispatcher.py tests/unit/test_client_server.py` passes.
