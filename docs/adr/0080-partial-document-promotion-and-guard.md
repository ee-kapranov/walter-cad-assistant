# ADR-0080: Partial Document Detection, In-Place Promotion, and Write Guard

- **Status:** Accepted
- **Date:** 2026-12-30
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0078](0078-cross-document-links-and-references.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs`

## Context

When FreeCAD opens a multi-file assembly (`.FCStd`), externally linked part
documents are loaded as partially loaded documents (`doc.Partial == True`,
`PartialDoc`). A `PartialDoc` omits unreferenced objects such as standalone
`App::VarSet` containers, suppresses its GUI `ActiveView`, and blocks recomputes.

Previously:

1. `open_document` short-circuited on any already-open document matching
   `file_path` without checking `doc.Partial`, returning `already_open: true`
   and leaving the document uneditable.
2. `activate_document` did not promote a `PartialDoc`.
3. `walter.hello`, `inspect_document`, and `query_document` did not report
   `PartialDoc` state, so agents had to infer partial loading from missing
   objects.
4. Mutating RPCs ran against a `PartialDoc` and failed obscurely with
   `RECOMPUTE_FAILED` instead of rejecting upfront (and `save_document_as`
   risked persisting an incomplete object tree).

Verified directly against FreeCAD 26.3 (headless and GUI), calling
`App.openDocument(str(file_path))` (or `doc.restore()` as fallback) on an
already-open `PartialDoc` promotes it **in place** — preserving suffixed
internal document names (e.g., `ControlCap1`), preserving parent assembly
`App::Link` references and external expressions, restoring omitted objects,
attaching the GUI `ActiveView`, and re-enabling recomputes.

## Decision

1. **In-place `PartialDoc` promotion in `walter_bridge.documents`:**
   - Add `is_partial_document(document)` and `_promote_partial_document(app, document, file_path=..., revisions=...)`.
   - Call `app.openDocument(str(target_path))` (falling back to `document.restore()` if still partial or missing) strictly when `doc.Partial` is `True`. Verify the post-condition (`is_partial_document(promoted)` is `False`) or raise `DOCUMENT_IO_FAILED`.
   - Fully loaded documents (`Partial == False`) are **never** closed or reloaded.
   - `open_document` promotes an already-open matching `PartialDoc` in place and returns `already_open: true`, `promoted_from_partial: true`, and `is_partial: false` while preserving `promoted.Name`.
   - `activate_document` accepts `load_partial: bool = True`, promotes a `PartialDoc` in place by default, and respects `load_partial=False` when a caller explicitly wants non-loading activation.
2. **Revision and snapshot invalidation:**
   - Add `RevisionObserver.note_document_reloaded(document)` to advance `state_revision` and evict cached pre-promotion snapshots and dirty sets for that document so delta `inspect_document` never diffs against an incomplete partial baseline.
3. **Fail-fast write guard (`PARTIAL_DOCUMENT`):**
   - Add `"PARTIAL_DOCUMENT"` to `walter_bridge.protocol.ErrorCode`.
   - Reject writes (including `save_document_as`) upfront in `BridgeDispatcher._execute_write` before `revisions.check`, `openTransaction`, or any mutation when `document.Partial` is `True`, returning `doc_name`, `file_path`, `state_revision`, and `recommended_rpc: "open_document"`.
4. **Visibility across read APIs and workflow guidance:**
   - Expose `partial_documents` in `walter.hello` / `BridgeHelloResponse`.
   - Expose `is_partial` in `inspect_document` (full and delta) and `query_document` (`document.is_partial`).
   - Emit a `PARTIAL_DOCUMENT` entry in `tree_hygiene_warnings` when `document.Partial` is `True`.
   - Update `skills/walter-live-workflow/SKILL.md` so agents promote `PartialDoc`s via `open_document` or `activate_document` before editing.

## Alternatives Considered

- **Add a separate `close_document` / `reload_document` tool:** Rejected because closing a linked part breaks assembly links and reloading a non-partial document risks discarding unsaved human edits.
- **Auto-promote inside `_execute_write`:** Rejected because silent reloading inside a write transaction violates explicit lifecycle control, alters document revision before checking `expected_revision`, and breaks atomic undo expectations.

## Consequences

- **Positive:** Agents can detect and promote FreeCAD `PartialDoc`s cleanly through existing MCP lifecycle tools without manual GUI intervention, while preserving assembly links, suffixed names, and full-document safety.
- **Negative / Trade-offs:** Callers forwarding `activate_document` payloads now include `load_partial` (default `true`).
- **Mitigations:** `open_document` and `activate_document` preserve existing `doc_name`/`file_path` semantics and never reload non-partial documents.

## Verification & Acceptance Checks

- `tests/unit/test_dispatcher.py`: unit tests for `open_document` promotion, non-reload guarantee for full docs, `activate_document` with `load_partial=True`/`False` and validation, `PARTIAL_DOCUMENT` write guard, revision/snapshot eviction, and read-API fields.
- `tests/unit/test_client_server.py`: `BridgeHelloResponse.partial_documents` and `activate_document` `load_partial` schema/forwarding tests.
- `tests/headless/test_native_bridge.py`: real FreeCAD multi-file test (`Params` + `ControlCap` with unreferenced `App::VarSet` + `Asm` `App::Link`, including suffixed `ControlCap1`) verifying detection, write guard, promotion via `open_document` and `activate_document`, restored `VarSet`, mutation + recompute, and preserved assembly links.
- `uv run pytest tests/unit/ -q --tb=line` and `./scripts/verify_local.sh --summary`.
