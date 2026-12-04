# ADR-0020: Native SheetMetal Workflow and Unfold Contract

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0002](0002-in-process-qtimer-bridge-and-thin-mcp.md), [ADR-0003](0003-native-parametric-hygiene-and-varset.md), [ADR-0013](0013-verified-manufacturing-export-rpc.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `docs`

## Context

The Phase 2 workbench contract exposes SheetMetal base-wall, bend, and unfold
RPC methods, but the bridge currently rejects them unconditionally. The
FreeCAD SheetMetal workbench is an optional, versioned extension whose Python
API and generated feature properties are not part of FreeCAD's core.

W.A.L.T.E.R. must not turn an installed module into an unsafe assumption that
the operation is compatible. Capability reporting must distinguish a missing
workbench from an installed workbench whose supported native API could not be
verified. Implemented operations must still preserve the live DAG, native
feature ownership, atomic Undo, optimistic locking, and modal-edit protection.

## Decision

1. SheetMetal capability is reported as `available`, `unavailable`, or
   `unverified`. A workbench is `available` only when its modules import
   successfully and the concrete base-wall, bend, and unfold entry points
   required by the active adapter are present. Found modules with incomplete
   or unsupported APIs report `unverified`; no modules report `unavailable`.
2. SheetMetal mutations dispatch through the existing main-thread bridge and
   transaction wrapper. No GUI command may be invoked from a background thread,
   and no operation may bypass expected-revision or edit-mode checks.
3. Base-wall creation and bend creation produce native SheetMetal feature
   objects in the requested `PartDesign::Body`. Sketch, Body, source object,
   and bend `EdgeN` references are resolved only by internal FreeCAD `Name`.
4. The adapter delegates native object creation to installed SheetMetal Python
   APIs. It does not synthesize sheet-metal geometry with raw B-Rep operations
   or attach a thin solid as a substitute.
5. Numeric inputs are validated and assigned on the native feature. The
   optional expression fields in the existing RPC contract bind thickness,
   bend radius, and bend angle to `App::VarSet` expressions before recompute.
   Missing target properties or invalid expressions fail the complete
   transaction.
6. Unfold returns a native FreeCAD unfold object. The resulting flat shape is
   the source for a later `export_manufacturing` call; export remains a
   separate read-only, round-trip-verified publication operation.
7. The adapter recognizes only explicit, named SheetMetal API entry points. If
   an installed workbench exposes a different versioned API, capability remains
   `unverified` and all write methods return `WORKBENCH_UNAVAILABLE` with the
   discovered modules and missing entry points. The bridge never silently
   falls back to guessing or raw GUI automation.
8. Failures preserve the pre-call revision, Body tip, object set, and native
   Undo stack. Newly created objects are removed by the existing dispatcher
   rollback path and structured diagnostics include the capability snapshot.

## Alternatives Considered

- **Use `Gui.runCommand` for SheetMetal commands:** Rejected because command
  discovery is selection- and panel-state-dependent, is difficult to audit,
  and does not expose deterministic native object/property ownership.
- **Build bent-sheet geometry with Part booleans:** Rejected because that
  creates a dumb-solid substitute rather than an editable SheetMetal feature
  tree.
- **Treat any importable SheetMetal module as supported:** Rejected because
  FreeCAD extension APIs change across releases; module presence alone cannot
  guarantee native operation compatibility.
- **Require an active sketch selection for every call:** Rejected because the
  MCP contract already accepts deterministic Body, sketch, object, and edge
  names, which is safer for scripted collaborative editing.

## Consequences

- **Positive:** Native SheetMetal work becomes available without weakening
  threading, transaction, revision, or parameter-expression invariants.
- **Negative / Trade-offs:** New or changed SheetMetal Python APIs remain
  unavailable until an adapter supports their concrete entry points.
- **Mitigations:** Capability results expose exactly which modules and entry
  points were found, and adapter behavior is covered independently through
  fakes plus a live smoke test when the extension is installed.

## Verification & Acceptance Checks

- Unit tests cover available, missing, and unverified capability states and
  verify that unsupported operations do not mutate the document or revision.
- Headless adapter tests create native feature doubles through the documented
  entry-point contract and verify validated inputs, expression binding,
  deterministic object addressing, and rollback.
- An installed-FreeCAD GUI smoke test creates a base wall, bend, and unfold;
  verifies one valid solid, expression updates, one-step Undo/Redo, and 1:1
  round-trip-verified DXF publication.
- Existing unit, native headless, E2E-local, Ruff, ADR append-only, and local
  hook checks remain green. No GitHub Actions are added.
