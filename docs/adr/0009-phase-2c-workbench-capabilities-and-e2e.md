# ADR-0009: Phase 2C Workbench Capabilities and Collaborative E2E Contract

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0003](0003-native-parametric-hygiene-and-varset.md), [ADR-0006](0006-local-json-rpc-bridge-protocol.md), [ADR-0007](0007-native-modeling-rpc-and-object-contracts.md), [ADR-0008](0008-advanced-native-modeling-and-controlled-python.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `skills`, `tests`

## Context

Phase 2 requires native Assembly and SheetMetal coverage, but those capabilities
are not uniformly present in every FreeCAD installation. Assembly is bundled
with the tested FreeCAD 1.1 builds, while SheetMetal is an optional external
workbench and is not installed in the repository's test runtimes. Assembly joints
also invoke a native solver whose automatic use during connector creation can
block a long-running QTimer transaction.

The E2E-1 benchmark additionally requires a selected generated face to drive a
parametric hole operation while preserving a human-edited `VarSet`. The
controlled Python escape hatch must not become the implementation mechanism for
a recurring standard modeling operation.

## Decision

1. Add a read-only `get_workbench_capabilities` RPC. It reports Assembly and
   SheetMetal as `available`, `unavailable`, or `unverified`, including the
   inspected module names and installation guidance. Capability reporting never
   creates objects or changes the document revision.
2. Add native `create_assembly` and `add_assembly_joint` writes. The supported
   joint names are `Fixed`, `Revolute`, `Cylindrical`, and `Slider`. Assemblies
   contain a native `Assembly::AssemblyObject`, `Assembly::JointGroup`, and
   `App::Link` component references and `App::FeaturePython` joint objects
   initialized by FreeCAD's installed `JointObject.Joint`.
3. Joint creation does not invoke an automatic solver pass. Connector references
   are native component/sub-element links; solver invocation remains an explicit
   later operation so a malformed or expensive constraint cannot deadlock the
   transaction and block the Qt event loop.
4. SheetMetal base-wall, bend, and unfold tools validate their capability first.
   An absent or unverified workbench returns `WORKBENCH_UNAVAILABLE` with an
   actionable message. W.A.L.T.E.R. does not emulate SheetMetal with B-Rep or
   `PartDesign` substitutes, and no external dependency is installed implicitly.
5. Add `add_countersunk_hole_pattern` as a typed native operation. It creates
   fully constrained circle sketches, two native `PartDesign::Pocket` features
   for through-hole and countersink cuts, and optional VarSet expression
   bindings. It accepts either a DatumPlane/Origin support or a generated face
   with the existing explicit `allow_generated_face` TNP opt-in and warning.
6. Every new mutation retains `expected_revision`, modal-dialog protection,
   QTimer dispatch, one `WALTER:` transaction, recompute validation, single-solid
   postchecks, and one-step native Undo. MCP remains a thin schema layer.
7. E2E-1 is the Sprint 2C acceptance gate: preserve a human VarSet edit, resolve
   selected-face provenance, create a native four-hole countersunk pattern from
   the selected face mapping, and verify fully constrained sketches, a valid
   single solid, and one-step Undo/Redo.

## Alternatives Considered

- **Unconditional Assembly/SheetMetal wrappers:** Rejected because optional
  modules differ across FreeCAD installations and missing APIs would surface as
  opaque import or attribute failures.
- **Automatic Assembly solve during RPC creation:** Rejected because it can
  monopolize the Qt event loop and outlive the bridge timeout.
- **Raw Python for countersunk holes:** Rejected because E2E-1 would repeat
  ad-hoc logic and bypass the native typed operation boundary.
- **Part.show or substitute B-Rep SheetMetal:** Rejected because it violates the
  live native DAG, Undo, and editability invariants.

## Consequences

- **Positive:** Phase 2 gains explicit workbench awareness, native joint
  objects, and a reusable E2E-1 modeling primitive without weakening live
  co-editing safety.
- **Negative / Trade-offs:** SheetMetal writes remain unavailable in the current
  environment until verified workbench APIs are present. Assembly joints are
  created without an automatic solve and may require a later explicit solver
  operation after connectors are complete.
- **Mitigations:** Capability errors are structured and actionable, native
  object creation stays observable in the live DAG, and headless/live tests
  verify the available path without inventing unsupported behavior.

## Verification & Acceptance Checks

- Unit tests verify capability schemas, capability-gated failure behavior,
  strict Assembly/countersunk inputs, and MCP tool registration.
- Headless tests verify native countersunk Pocket features, DoF-zero sketches,
  expression bindings, BOP validity, one-solid behavior, and rollback.
- A live GUI smoke test verifies human VarSet preservation, selected-face
  provenance, explicit TNP opt-in, four-hole countersunk creation, and
  one-step Undo/Redo.
- Local Ruff, unit, available FreeCAD headless, live GUI, append-only ADR, and
  forbidden-legacy scans must all pass. No GitHub Actions are introduced.
