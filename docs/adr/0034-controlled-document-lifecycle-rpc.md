# ADR-0034: Controlled Document Lifecycle RPC

- **Status:** Accepted
- **Date:** 2026-12-05
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0001](0001-live-freecad-dag-source-of-truth.md), [ADR-0002](0002-in-process-qtimer-bridge-and-thin-mcp.md), [ADR-0006](0006-local-json-rpc-bridge-protocol.md), [ADR-0032](0032-local-mcp-audit-trail.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `docs`

## Context

The controlled Python escape hatch intentionally forbids `saveAs`, `saveCopy`,
`openDocument`, imports, and access to `App` or `FreeCAD`. This prevents an AI
client from bypassing the bridge transaction and audit boundaries, but it also
leaves no supported way to save the live document under another path or open an
existing `.FCStd` in the live FreeCAD process. Direct shell or Python copies are
not acceptable alternatives because they are outside MCP observability and can
diverge from the active in-memory document.

Document creation/loading also differs from ordinary DAG mutation:
`open_document` has no target transaction document until FreeCAD finishes
opening the file, and FreeCAD does not represent opening a document as an Undo
transaction. A typed lifecycle contract must therefore be distinct from both
read-only RPC methods and ordinary object mutation.

## Decision

1. `save_document_as` is a strict MCP tool backed by a FreeCAD bridge method.
   It requires `output_path` and the current `expected_revision`; optional
   `overwrite` defaults to `false`, and `doc_name` selects an explicit open
   document. The call runs on the Qt main thread in the standard
   `openTransaction` / `recompute` / `commitTransaction` envelope.
2. `save_document_as` accepts only `.FCStd` paths whose parent directory already
   exists. A resolved existing target is rejected unless `overwrite=true`.
   FreeCAD `document.saveAs` is invoked only by bridge code; clients and
   controlled Python never receive filesystem or FreeCAD module access.
3. Successful Save As results include the new path, previous path, overwrite
   flag, document name, and post-commit `state_revision`. A failed path
   validation uses `INVALID_REQUEST`; a failed FreeCAD persistence or
   post-save path check uses `DOCUMENT_IO_FAILED`.
4. `open_document` is a strict MCP lifecycle tool accepting one `.FCStd`
   `file_path`. The bridge verifies a regular existing file, refuses execution
   while a Sketch or Task Panel is active, opens it in-process on the Qt main
   thread, and makes it active. Reopening the exact canonical path of an
   already open document is idempotent and only activates that document.
5. Opening is classified as a mutating lifecycle RPC for request IDs,
   deadlines, reconnect safety, bridge journaling, and MCP audit visibility.
   It is not wrapped by a FreeCAD transaction because the opened document does
   not exist until the open itself has completed and FreeCAD cannot undo
   document loading. The returned `state_revision` becomes the lock value for
   subsequent DAG writes.
6. `open_document` does not require an `expected_revision` from another
   document because it does not edit an existing DAG. It never closes, replaces,
   reloads, or mutates any currently open document. The caller can subsequently
   address the returned `doc_name` explicitly.
7. Direct `.FCStd` file reads, archive parsing, shell copies, and Python
   `saveAs`/`saveCopy`/`openDocument` access remain forbidden outside these typed
   tools and remain audit-invisible if an external client ignores that rule.

## Alternatives Considered

- **Permit save/open in `execute_freecad_python`:** Rejected because arbitrary
  paths and `App` access would bypass the per-operation path, edit-mode, retry,
  and audit contracts.
- **Create Save As by copying an FCStd externally:** Rejected because it would
  not use the authoritative live DAG and could copy stale on-disk state rather
  than unsaved in-memory changes.
- **Close and reopen documents for Save As:** Rejected because it introduces
  restarts, discards viewport/selection context, and risks unsaved work.
- **Treat opening as an ordinary write transaction:** Rejected because no
  transaction can exist before the target document is loaded, and FreeCAD does
  not model document opening as reversible DAG mutation.

## Consequences

- **Positive:** AI workflows can preserve unsaved live changes under a new
  name and open an existing model without leaving the FreeCAD process. The
  complete action is visible in MCP and bridge audit trails.
- **Negative / Trade-offs:** Save As persistence is a filesystem side effect
  and cannot be reversed by one FreeCAD Undo after the transaction commits.
  Opened files become additional live documents rather than replacing the
  current one.
- **Mitigations:** Targets require explicit overwrite approval, Save As still
  uses optimistic locking and transaction recompute checks, opening is
  idempotent by canonical path, and no automatic close/reload behavior is
  introduced.

## Verification & Acceptance Checks

- Unit tests verify Save As overwrite refusal, live `FileName` update, one
  native transaction, optimistic revision advancement, idempotent path
  classification, active-document opening, and edit-mode refusal.
- Headless FreeCAD tests save the current native document to a `.FCStd`, close
  a separate source, and reopen it through the bridge without restarting.
- MCP schema tests enforce strict arguments and verify forwarding to
  `save_document_as` and `open_document`.
- Existing pure Python, headless FreeCAD, Ruff, ADR append-only, and local
  pre-commit checks remain green.

## Append-Only Log

### 2026-12-05 — Open/Activate Agent Contract

- Clarified that `open_document` must be called instead of instructing the
  engineer to perform File → Open while the bridge is healthy.
- Relative `.FCStd` filenames resolve against the directory of the active
  document's file, allowing a sibling such as `Mount - improved.FCStd` to be
  addressed without external shell or filesystem discovery.
- Added `activate_document(doc_name)` for an already-open document. It changes
  the active live document without reload, close, or changes to other open DAGs.
- Both methods share lifecycle request IDs, deadlines, edit-mode protection,
  bridge journaling, and MCP audit visibility.
