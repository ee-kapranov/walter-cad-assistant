# ADR-0078: Cross-Document Links and References

- **Status:** Accepted
- **Date:** 2026-12-30
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0007](0007-native-modeling-rpc-and-object-contracts.md), [ADR-0042](0042-universal-native-object-property-rpc.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `docs`

## Context

Multi-file FreeCAD assemblies link standalone part documents (`PartDesign::Body`)
into an assembly document using native `App::Link` objects backed by
`App::PropertyXLink`. Previously, `add_assembly_component` and
`set_object_property` resolved object names strictly within the target document,
blocking W.A.L.T.E.R. from creating or repointing external assembly links without
manual GUI intervention or arbitrary Python payloads.

Additionally, cross-document `OutList`/`InList` entries, `query_document` /
semantic snapshot link serialization, and delta `inspect_document` fingerprinting
could collide on identical object names across documents (for example, `Body`
in both an assembly and an external part) or miss `LinkedObject` repointing
when local and external geometry were identical.

## Decision

1. **Unified cross-document reference resolution:** Add shared helpers in
   `walter_bridge.inspector_metrics` (re-exported via `walter_bridge.inspector`):
   - `qualified_object_name(obj, owner_document)` returns
     `DocName#ObjectName` when `obj` belongs to a different document than
     `owner_document`, and unqualified `ObjectName` for same-document objects.
   - `resolve_object_reference(document, object_name, *, app=None, source_doc_name=None, expected_types=None)`
     resolves an object in the target document or any other open document via
     either explicit `source_doc_name` or `DocName#ObjectName` notation.
     Conflicting `source_doc_name` and `#` prefixes, malformed `#` syntax,
     unopened documents (`NO_ACTIVE_DOCUMENT`), and missing objects
     (`INVALID_REQUEST`) fail explicitly before mutation.
   - `validate_cross_document_link(owner_document, source_document)` enforces
     FreeCAD's `App::PropertyXLink` precondition that both the target and source
     documents have been saved to disk (`FileName` non-empty) prior to creating
     a cross-document link.
2. **Bridge & MCP write contracts:**
   - `add_assembly_component` accepts optional `source_doc_name` and
     `DocName#ObjectName` in `component_name`, validates saved-document
     preconditions before creating the `App::Link`, wraps assignment errors in
     structured `INVALID_REQUEST` responses with `reason`, and returns
     `source_doc_name` and `external_link`.
   - `set_object_property` in `reference` mode accepts optional
     `source_doc_name` on each `ObjectPropertyReference` and
     `DocName#ObjectName` in `object_name`. Cross-document targets are allowed
     only on `PropertyXLink*` properties (non-XLink properties such as
     `App::PropertyLinkSub` reject upfront with `INVALID_REQUEST`), single
     sub-elements are supported on scalar `PropertyXLink`, and `before`/`after`
     link values are formatted with `qualified_object_name`.
   - Both mutations continue to run on the Qt main thread inside atomic
     `WALTER:` transactions with full native Undo/Redo and edit-mode guards.
3. **Accurate inspection, snapshot, and delta tracking:**
   - `object_summary`, `relationship_names` (deduplicated by
     `(doc_name, obj_name)`), `semantic_object`, and snapshot
     `_reference_names` qualify cross-document references as
     `DocName#ObjectName` while preserving unqualified same-document names.
   - `_object_fingerprint` includes a qualified representation of
     `LinkedObject` so delta `inspect_document` flags repointing even when
     geometry, volume, and bounding boxes match.

## Alternatives Considered

- **Separate `add_external_assembly_component` RPC tool:** Rejected because it
  duplicates `add_assembly_component` and splits native assembly linking across
  overlapping tools.
- **Permit arbitrary `execute_freecad_python` payloads for linking:** Rejected
  because cross-document linking is a core typed CAD operation that requires
  validation, auditability, and atomic rollback.
- **Auto-save unsaved documents inside the link RPC:** Rejected because silently
  writing files to disk violates explicit save control and could overwrite
  in-progress engineer work.

## Consequences

- **Positive:** W.A.L.T.E.R. can create and repoint cross-document `App::Link`
  assembly components cleanly through existing typed MCP tools, with accurate
  DAG inspection, delta tracking, and native undo.
- **Positive:** Unsaved-document and non-XLink misuse produce structured
  `INVALID_REQUEST` errors before mutating the document.
- **Negative / Trade-offs:** Cross-document `Parents`/`Children` and snapshot
  link strings now carry a `DocName#` prefix, which callers inspecting external
  references should expect.
- **Mitigations:** Same-document object names remain unqualified, keeping
  existing single-document contracts byte-identical.

## Verification & Acceptance Checks

- `tests/unit/test_client_server.py`: MCP schema and forwarding tests for
  `source_doc_name` and `DocName#ObjectName` on `add_assembly_component` and
  `set_object_property`.
- `tests/unit/test_workbenches.py`: Unit tests for `resolve_object_reference`,
  `validate_cross_document_link`, `qualified_object_name`,
  `relationship_names`, `_object_fingerprint`, cross-doc
  `add_assembly_component`, and non-XLink rejection in `set_object_property`.
- `tests/headless/test_native_modeling.py`: FreeCAD headless tests for
  repointing `App::Link.LinkedObject` (local → external), `query_document`,
  delta `inspect_document`, `audit_geometry`, `cleanup_model_tree`, native
  `undo()`, unsaved-document rollback, and non-XLink rollback.
- `tests/headless/test_workbenches.py`: FreeCAD headless tests for cross-doc
  `add_assembly_component`, unsaved-doc rejection without orphan links, and
  native `Fixed` joint solving with a cross-document component link.
- `uv run pytest tests/unit/ -q --tb=line` and `./scripts/verify_local.sh --summary`.
