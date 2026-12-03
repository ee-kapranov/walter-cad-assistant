# ADR-0007: Native Modeling RPC and Object Contracts

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0003](0003-native-parametric-hygiene-and-varset.md), [ADR-0006](0006-local-json-rpc-bridge-protocol.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `skills`, `tests`

## Context

Sprint 1 established thread-safe transport and atomic revisions, but only exposes native additive and resize operations for `PartDesign::AdditiveBox`. Phase 2 requires a modeling vocabulary that creates durable parametric feature trees while keeping `walter_mcp` a thin schema-validating proxy. The new calls must be compatible with ADR-0006 framing, use ADR-0003 native object and TNP rules, and provide enough structured geometry data for deterministic headless and live-GUI verification.

## Decision

1. Extend the existing protocol with additive methods `create_body`, `create_varset`, `set_parameter`, `create_sketch`, `add_sketch_geometry_and_constraints`, `add_datum_plane`, `add_pad`, and `add_pocket`. Existing Phase 1 methods and protocol version 1 remain compatible.
2. Every new write accepts `expected_revision` and optional `doc_name`, executes on the existing QTimer-dispatched GUI thread, and uses the same atomic transaction, revision, modal-edit, recompute, and structured-error path as Phase 1 writes.
3. All mutation addresses use immutable FreeCAD internal `Name` values. Responses expose both `Name` and `Label`; a missing or type-incompatible object is `INVALID_REQUEST` with the expected and actual type IDs when available.
4. `create_varset` and `set_parameter` use `App::VarSet` by default. Parameters declare a supported FreeCAD property type (`length`, `angle`, `float`, `integer`, `boolean`, or `string`), a value, and optional expression. Existing legacy `Spreadsheet::Sheet` parameters may be read, but Sprint 2A does not introduce new spreadsheets.
5. `create_sketch` accepts one TNP-safe support name: an Origin plane (`XY_Plane`, `XZ_Plane`, or `YZ_Plane`) or an existing `PartDesign::DatumPlane`. It rejects other generated face attachments unless a future ADR explicitly adds an override contract.
6. `add_sketch_geometry_and_constraints` accepts an ordered geometry list (`line`, `circle`, or `point`) and a constraints list. Supported constraints are `coincident`, `horizontal`, `vertical`, `distance_x`, `distance_y`, `length`, `radius`, `diameter`, `angle`, and `fix`; a dimensional or angle constraint may bind to a VarSet expression and may have a stable semantic name.
7. Sketch diagnostics return `solver_ok`, `fully_constrained`, `conflicting_constraints`, `redundant_constraints`, `partially_redundant_constraints`, and the constraint indices created by the call. A normal successful result requires `fully_constrained == true` with no solver conflicts; invalid or under-constrained input aborts the transaction.
8. `add_pad` and `add_pocket` create native PartDesign features from a named sketch, permit parameter expressions for length, and reject a body whose post-recompute `Shape.Solids` count is not exactly one. Dress-up ordering and Assembly/SheetMetal wrappers remain outside Sprint 2A.
9. Modeling logic stays in `walter_bridge/modeling.py`. The MCP layer only validates/normalizes strict tool inputs, forwards RPC calls, and exposes returned structured results.

## Alternatives Considered

- **Single unrestricted Python escape-hatch call:** Rejected because it cannot enforce native object, schema, sketch-solver, or TNP guarantees consistently.
- **B-Rep creation followed by feature-tree wrapping:** Rejected because it would create dumb solids and violate ADR-0003.
- **Allowing arbitrary generated-face sketch attachments:** Rejected because it reintroduces topological naming fragility; an explicit future decision is required before adding that capability.

## Consequences

- **Positive:** Sprint 2 modeling calls are discoverable, schema-checked, testable without GUI scripting, and preserve native parametric behavior.
- **Negative / Trade-offs:** The initial geometry and constraint language is intentionally narrower than FreeCAD's full Sketcher API and requires explicit extension for advanced sketch types.
- **Mitigations:** Keep geometry commands discriminated and versionable, reject unsupported input explicitly, and reserve controlled Python and tool-promotion mechanisms for later phases.

## Verification & Acceptance Checks

- Unit protocol and schema tests reject unsupported geometry, constraint, property, support, and object types.
- Headless FreeCAD tests create a fully constrained VarSet-driven sketch, native Pad/Pocket, and validate BOPCheck, DoF, expressions, object identity, rollback, and revision progression.
- The VarSet stress sweep varies key parameters by 30 percent across 10 deterministic states with zero recompute errors, valid one-solid bodies, and no sketch conflicts.
- `E2E-1: Collaborative Bracket Co-Design` verifies human co-edit preservation, native selection provenance, one-step Undo/Redo, and zero-restart live updates.
