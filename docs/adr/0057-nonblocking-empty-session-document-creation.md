# ADR-0057: Non-Blocking Empty-Session Document Creation

- **Status:** Accepted
- **Date:** 2026-12-17
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs`

## Context

The live bridge previously represented an empty FreeCAD session as an opaque
`NO_ACTIVE_DOCUMENT` failure. This prevented the AI from distinguishing a
startup condition from a missing requested document and offering the engineer
a safe path to create a new native model. A synchronous Save File dialog would
also block the Qt QTimer dispatcher and freeze the FreeCAD GUI.

## Decision

- `inspect_document` returns a stable read-only empty-session payload containing
  `has_active_document: false`, `document_name: null`, `file_path: null`, and
  `state_revision: 0` when no document is active.
- Add the `create_document` lifecycle RPC and MCP tool with optional `name`,
  `file_path`, and `use_file_dialog` inputs. A selected or explicit path gains a
  `.FCStd` suffix when necessary, is resolved locally, and must have an existing
  parent directory.
- In GUI mode, instantiate a standard `QFileDialog` on FreeCAD's Qt main thread,
  configure Save/AnyFile mode and the `.FCStd` filter/default suffix, and open it
  with `dialog.open()`. The dispatcher retains the queued call as an active
  request and resolves its `Future` only from `fileSelected`, `rejected`, or a
  dedicated 180-second timeout. The QTimer loop never waits for the dialog.
- Cancellation returns `status: cancelled_by_user` with `created: false` and
  performs no document mutation. Timeout closes and deletes the dialog and
  completes the RPC with `TIMEOUT_EXCEEDED`.
- When the GUI is unavailable, `use_file_dialog=true` returns the structured
  `GUI_DIALOG_UNAVAILABLE` result. The AI then asks for an explicit path rather
  than attempting external file handling.
- A confirmed path creates and activates the native document, opens one
  `WALTER: Create and save document` transaction, recomputes, saves the FCStd,
  verifies the reported path, and commits. Creation failures abort and remove
  the incomplete document.
- `create_document` joins `local`, while `record_engineering_lesson` remains in
  `core`. This preserves the compact local profile at exactly 16 tools.

## Alternatives Considered

- **Synchronous `getSaveFileName()`:** Rejected because it blocks the QTimer
  dispatcher, network request completion, and live FreeCAD interaction.
- **Client-side file chooser or direct path generation:** Rejected because file
  lifecycle work would leave the native FreeCAD/bridge transaction and audit
  boundary.
- **Growing the `local` profile above 16 tools:** Rejected because compact
  prompt-time operation remains an explicit architectural budget.
- **Treating no active document as an error only:** Rejected because the AI
  cannot safely distinguish and recover from the normal empty-session state.

## Consequences

- **Positive:** Engineers receive a standard non-blocking Save File dialog and
  W.A.L.T.E.R. can bootstrap a saved native model without a restart.
- **Positive:** Empty inspection, cancellation, GUI unavailability, timeout,
  and successful creation all have deterministic structured outcomes.
- **Negative / Trade-offs:** One bridge request can remain active for up to 180
  seconds, requiring separate client and dispatch timeouts.
- **Negative / Trade-offs:** Local users who need lesson recording must select
  the `core` profile; lesson search remains available in `local`.
- **Mitigations:** The dialog is retained and cleaned up on the Qt main thread,
  deferred requests retain journal visibility, and request failures cannot
  silently retry a potentially completed document creation.

## Verification & Acceptance Checks

- `uv run pytest tests/unit/test_dispatcher.py tests/unit/test_client_server.py tests/unit/test_engineering_knowledge.py tests/unit/test_skill_isolation.py`
- `freecadcmd -c "import pytest, sys; sys.exit(pytest.main(['tests/headless/test_native_bridge.py']))"`
- `uv run ruff check`
- `uv run python scripts/check_adr_append_only.py`
- `./scripts/verify_local.sh`
