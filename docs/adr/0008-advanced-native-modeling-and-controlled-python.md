# ADR-0008: Advanced Native Modeling and Controlled Python RPC

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0003](0003-native-parametric-hygiene-and-varset.md), [ADR-0006](0006-local-json-rpc-bridge-protocol.md), [ADR-0007](0007-native-modeling-rpc-and-object-contracts.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `skills`, `tests`

## Context

Sprint 2A established Bodies, VarSets, fully constrained sketches, DatumPlanes,
Pads, and Pockets. The Phase 2 plan also requires native revolution, pattern,
dress-up, and controlled Python operations. Those additions extend the local RPC
surface and introduce two risks: features added behind existing dress-ups, and
an unrestricted Python escape hatch that can evade transaction and diagnostic
guarantees. E2E-1 additionally needs an explicit, inspectable mapping from a
selected generated face to a parameterized DatumPlane.

## Decision

1. Extend protocol version 1 additively with `add_revolution`, `add_pattern`,
   `add_dressup`, and `execute_freecad_python`. Every call requires
   `expected_revision`, optional `doc_name`, QTimer dispatch, modal-edit
   protection, one `WALTER:` transaction, recompute validation, and one
   single-solid postcheck for structural features.
2. `add_revolution` accepts a named fully constrained sketch, a native sketch
   axis (`H_Axis`, `V_Axis`, or `N_Axis`), an angle, and an optional expression.
   `add_pattern` accepts a named prior feature, `linear` or `polar` mode,
   occurrences, an Origin axis, and either length or angle. `add_dressup`
   accepts `fillet` or `chamfer`, a named base feature, explicit `EdgeN`
   references, and positive size values.
3. Structural additions move `Body.Tip` to the new feature. Dress-ups are
   always placed after the structural tip at call time. Any later structural
   feature that detects existing dress-ups rejects the operation unless the
   explicit plan for reordering is implemented and verified.
4. Generated-face attachment remains forbidden by default. A caller may set
   `allow_generated_face: true` together with a valid `support_sub_element`
   (`FaceN`) when a DatumPlane or sketch must follow a selected face. The
   response carries a `TNP_WARNING`, the referenced object and sub-element,
   and the reminder that changing upstream topology may break the link.
5. `execute_freecad_python` requires non-empty `code` and `reason`. Code executes
   in the existing FreeCAD transaction with only a document-scoped proxy and
   result container (`document`, `result`) plus a limited built-in set. The
   proxy refuses access to linked objects from other documents and rejects
   transaction control, persistence, GUI commands, and destructive operations
   at runtime. Imports, definitions, loops, comprehensions, attributes beginning
   with `_`, and known process, filesystem, and network operations are rejected
   before execution. Errors abort the transaction; code cannot bypass recompute,
   revision, or modal-edit checks.
6. The escape hatch is telemetry, not a primary modeling mechanism. Reusable
   native operations must remain typed MCP calls; a successful escape-hatch
   result records the provided reason for later Phase 4 promotion analysis.

## Alternatives Considered

- **Unrestricted `exec`:** Rejected because arbitrary imports, filesystem use,
  and long-running loops can violate the local security and Qt responsiveness
  boundaries.
- **Generated-face attachments without warning:** Rejected because it hides
  topological naming risk from the engineer and contradicts the native modeling
  policy.
- **B-Rep wrappers around advanced features:** Rejected because they create
  opaque primary geometry and lose native Undo, parameters, and expressions.

## Consequences

- **Positive:** Phase 2 gains the remaining PartDesign vocabulary and a bounded
  escape route without weakening live co-editing guarantees.
- **Negative / Trade-offs:** Advanced sketch/property coverage remains narrower
  than scripting directly inside FreeCAD, and generated-face references remain
  inherently less robust than DatumPlane parameters.
- **Mitigations:** Strict schemas, explicit TNP diagnostics, native API probes,
  headless BOP checks, and live-GUI E2E verification contain those risks.

## Verification & Acceptance Checks

- Unit tests verify strict MCP schemas, AST rejection, required reason/code, and
  atomic abort behavior.
- Headless FreeCAD tests create native Revolution, LinearPattern, Fillet, and
  Chamfer features, verify one valid solid, and sweep parameter expressions.
- Headless rollback tests verify an invalid fillet and rejected Python operation
  leave state and geometry unchanged.
- The live Sprint 2 GUI harness verifies a human VarSet edit, explicit selected
  face mapping, native downstream hole, `state_revision` conflict handling, and
  one-step Undo/Redo.
