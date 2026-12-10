# ADR-0042: Universal Native Object Property RPC

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0002](0002-in-process-qtimer-bridge-and-thin-mcp.md), [ADR-0006](0006-local-json-rpc-bridge-protocol.md), [ADR-0007](0007-native-modeling-rpc-and-object-contracts.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `docs`

## Context

The typed W.A.L.T.E.R. API could create expression-driven features and update
`App::VarSet` values, but it could not edit expressions or other existing
properties on already-created native FreeCAD objects. This forced engineers to
recreate or replace features when changing a `PartDesign::Pad` length
expression, a profile sketch link, or another native property. Such recreation
can break stable object identity and downstream Assembly links.

## Decision

1. `set_object_property` is the universal typed write operation for one
   existing property on one existing object in the active or explicitly named
   open document.
2. The request addresses both the object and property by exact internal `Name`
   strings and accepts `expected_revision`. It uses the existing Qt main-thread
   dispatcher transaction, edit-mode guard, console capture, recompute checks,
   state revision, and native undo behavior.
3. Exactly one update mode is required:
   - `value` assigns a JSON-compatible scalar, collection, quantity string,
     vector, placement, or other value accepted by the property's FreeCAD type.
   - `expression` installs an expression on a normal or expression-addressable
     property such as `Length` or `Constraints[0]`.
   - `clear_expression` removes an existing property expression.
   - `reference` replaces a `PropertyLink`/`PropertyLinkSub` value or list with
     exact same-document object references and optional sub-elements.
4. The bridge rejects unknown ordinary properties, read-only properties,
   incompatible modes or payload fields, invalid expressions, invalid target
   references, and assignments that cause recompute errors. A failed update
   aborts the entire FreeCAD transaction and preserves pre-existing object
   identity and links.
5. The operation never deletes and recreates an object. It therefore preserves
   stable `Name` identity so Assembly links, downstream dependencies, and the
   rest of the live DAG continue to address the same native objects.
6. `set_object_property` is journaled and classified as a potentially
   destructive MCP operation. Generic values are not executed as Python and
   are converted only through an explicit property-type boundary.

## Alternatives Considered

- **Add feature-specific setters:** Rejected because the missing capability
  applies to every FreeCAD object type and would create an unbounded family of
  overlapping MCP tools.
- **Replace existing features with new objects:** Rejected because this breaks
  object identity, Assembly references, and the live co-editing workflow.
- **Expose `execute_freecad_python`:** Rejected because arbitrary code is not a
  typed, auditable, least-privilege property-editing contract.
- **Allow arbitrary untyped payloads without mode separation:** Rejected because
  scalar values, expressions, expression clearing, and links have different
  FreeCAD semantics and must remain unambiguous.

## Consequences

- **Positive:** Existing native features can be retargeted or parameterized
  without object replacement, preserving stable Assembly and DAG links.
- **Positive:** A single strict MCP schema covers property edits across current
  and future FreeCAD object types.
- **Negative / Trade-offs:** FreeCAD property types and accepted assignment
  values differ between workbenches and FreeCAD versions; not every complex
  native value can be represented by JSON.
- **Mitigations:** Centralize conversions at the typed bridge boundary, reject
  unsupported assignments explicitly, and rely on the normal atomic
  transaction/recompute rollback path rather than silent coercion.

## Verification & Acceptance Checks

- MCP registration and schema tests expose exactly the four property modes and
  forward `value`, `expression`, `clear_expression`, and `reference` payloads.
- Headless native-modeling tests replace a Pad expression, clear it, assign a
  numeric value, and replace the Pad's profile link while preserving the
  original Pad and Body identity.
- A headless rollback test proves an invalid expression restores both the prior
  expression and value.
- `pytest tests/unit/`, focused `freecadcmd` native-modeling tests, Ruff,
  `scripts/check_adr_append_only.py`, and `scripts/verify_local.sh` remain
  green.
