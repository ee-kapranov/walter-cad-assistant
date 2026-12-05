# ADR-0031: Controlled Python Liveness Budget

- **Status:** Accepted
- **Date:** 2026-12-05
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0008](0008-advanced-native-modeling-and-controlled-python.md)
- **Affected Modules:** `walter_bridge`, `tests`

## Context

The controlled Python escape hatch rejects Python loops and comprehensions, but
its document proxy could still iterate an arbitrary native sequence through a
built-in such as `list`. A malformed or non-terminating native iterator can
therefore consume the FreeCAD Qt main thread indefinitely. Direct calls to a
native solver have the same liveness risk because the solver may fail to return
for malformed constraints.

## Decision

1. Controlled Python cannot invoke a `solve` method through the document
   proxy. Solver entry points remain in typed W.A.L.T.E.R. modeling and
   workbench flows where inputs, diagnostics, and lifecycle are explicit.
2. Every iteration over a proxied FreeCAD or Python sequence is capped at
   10,000 yielded items. Exceeding the cap aborts the transaction with a
   structured `INVALID_REQUEST` policy error and the applied limit.
3. The cap applies before values are wrapped or returned, so an unbounded or
   unexpectedly large native iterator cannot stream without bound into the
   result container or JSON encoder.
4. Controlled Python may construct a Sketcher constraint only through the
   `make_constraint` helper bound to an existing sketch in the active document.
   It does not expose Python `type()` or arbitrary class construction.

## Alternatives Considered

- **Client-side socket timeout only:** Rejected because the FreeCAD main thread
  remains blocked after the client disconnects.
- **Dispatching controlled Python to a worker thread:** Rejected because
  FreeCAD documents, Qt, and Coin3D are not thread-safe.
- **Allowing direct solver calls with a client deadline:** Rejected because a
  deadline only covers queue wait and network response, not preemption of
  native execution already on the Qt thread.

## Consequences

- **Positive:** Malformed proxy iterators fail predictably, and direct solver
  entry points cannot freeze controlled Python execution.
- **Negative / Trade-offs:** Escape-hatch code cannot expose sequences larger
  than the cap or manually run native solvers.
- **Mitigations:** Typed inspection returns bounded structured data, and typed
  modeling operations remain responsible for invoking and diagnosing native
  solvers.

## Verification & Acceptance Checks

- Unit tests reject a direct `solve` attribute before invocation.
- Unit tests use an endless iterator and verify the proxy iteration cap raises
  a structured policy failure.
- Unit tests verify the constraint factory is bound to an existing Sketcher
  object and cannot expose arbitrary Python classes.
- `pytest tests/unit/test_execution.py` passes.
