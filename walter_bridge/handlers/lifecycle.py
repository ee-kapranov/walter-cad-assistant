"""Document lifecycle RPC handler and non-blocking Save File dialog flow."""

from __future__ import annotations

from typing import Any

from walter_bridge.documents import (
    activate_document,
    create_document,
    open_document,
)
from walter_bridge.handlers import _LIFECYCLE_METHODS
from walter_bridge.inspector import is_edit_mode_active
from walter_bridge.observer import capture_console
from walter_bridge.protocol import WalterRpcError


def _disp_mod() -> Any:
    import walter_bridge.dispatcher as disp_mod

    return disp_mod


def execute_lifecycle(
    dispatcher: Any,
    method: str,
    params: dict[str, Any],
) -> dict[str, Any]:
    if method not in _LIFECYCLE_METHODS:
        raise AssertionError(f"Unhandled lifecycle method {method}")
    active_document = dispatcher.app.ActiveDocument
    if active_document is not None and is_edit_mode_active(
        dispatcher.app,
        active_document,
        dispatcher.gui,
    ):
        raise WalterRpcError(
            "BUSY_IN_EDIT_MODE",
            "FreeCAD has an active Task Panel or Sketch edit mode",
            data={
                "state_revision": dispatcher.revisions.revision(active_document),
            },
        )
    use_file_dialog = params.get("use_file_dialog", False)
    if method == "create_document" and use_file_dialog:
        return {
            "status": "error",
            "error_code": "GUI_DIALOG_UNAVAILABLE",
            "created": False,
        }
    with capture_console(dispatcher.app) as console:
        if method == "create_document":
            result = create_document(
                dispatcher.app,
                params,
                dispatcher.revisions.revision,
            )
        elif method == "open_document":
            result = open_document(
                dispatcher.app,
                params,
                dispatcher.revisions.revision,
                revisions=dispatcher.revisions,
            )
        else:
            result = activate_document(
                dispatcher.app,
                params,
                dispatcher.revisions.revision,
                revisions=dispatcher.revisions,
            )
        result["console"] = console.entries
    if dispatcher.gui is not None:
        dispatcher.gui.updateGui()
    return result


def begin_create_document_dialog(dispatcher: Any, call: Any) -> bool:
    if not bool(getattr(dispatcher.app, "GuiUp", False)) or dispatcher.gui is None:
        return False
    from PySide import QtWidgets

    dialog = QtWidgets.QFileDialog()
    dialog.setAcceptMode(QtWidgets.QFileDialog.AcceptSave)
    dialog.setFileMode(QtWidgets.QFileDialog.AnyFile)
    dialog.setNameFilter("FreeCAD Document (*.FCStd)")
    dialog.setDefaultSuffix("FCStd")
    default_name = call.params.get("name")
    if isinstance(default_name, str) and default_name.strip():
        dialog.selectFile(f"{default_name.strip()}.FCStd")
    token = id(call)
    dialog.fileSelected.connect(
        lambda file_path: complete_create_document_dialog(dispatcher, 
            token,
            file_path,
        )
    )
    dialog.rejected.connect(
        lambda: cancel_create_document_dialog(dispatcher, token)
    )
    pending = _disp_mod().PendingCreateDialog(
        call=call,
        dialog=dialog,
        deadline_ms=dispatcher._now_ms() + _disp_mod()._CREATE_DOCUMENT_DIALOG_TIMEOUT_MS,
    )
    dispatcher._pending_create_dialogs[token] = pending
    dispatcher.agent_status.set("proposing", "Waiting for FreeCAD document path")
    dialog.open()
    return True


def complete_create_document_dialog(dispatcher: Any, token: int, file_path: Any) -> None:
    pending = dispatcher._pending_create_dialogs.get(token)
    if pending is None:
        return
    finish_create_dialog(dispatcher, pending.call, pending.dialog)
    params = dict(pending.call.params)
    params["use_file_dialog"] = False
    params["file_path"] = file_path
    try:
        result = dispatcher.execute("create_document", params)
        pending.call.future.set_result(result)
        if pending.call.request_id is not None:
            dispatcher._journal_update(
                pending.call.request_id,
                status="committed",
                state_revision=result.get("state_revision"),
            )
    except BaseException as exc:
        pending.call.future.set_exception(exc)
        if pending.call.request_id is not None:
            dispatcher._journal_update(
                pending.call.request_id,
                status="aborted",
                error_code=getattr(exc, "error_code", "INTERNAL_ERROR"),
            )
    finally:
        dispatcher._clear_active_request(pending.call)


def cancel_create_document_dialog(dispatcher: Any, token: int) -> None:
    pending = dispatcher._pending_create_dialogs.get(token)
    if pending is None:
        return
    finish_create_dialog(dispatcher, pending.call, pending.dialog)
    result = {
        "status": "cancelled_by_user",
        "created": False,
    }
    pending.call.future.set_result(result)
    if pending.call.request_id is not None:
        dispatcher._journal_update(
            pending.call.request_id,
            status="committed",
            outcome="cancelled_by_user",
            state_revision=0,
        )
    dispatcher._clear_active_request(pending.call)
    dispatcher.agent_status.idle()


def poll_create_document_dialogs(dispatcher: Any) -> int:
    completed = 0
    now = dispatcher._now_ms()
    for _token, pending in list(dispatcher._pending_create_dialogs.items()):
        if now < pending.deadline_ms:
            continue
        finish_create_dialog(dispatcher, pending.call, pending.dialog)
        pending.call.future.set_exception(
            WalterRpcError(
                "TIMEOUT_EXCEEDED",
                "Timed out waiting for the FreeCAD Save File dialog",
                data={"timeout_ms": _disp_mod()._CREATE_DOCUMENT_DIALOG_TIMEOUT_MS},
            )
        )
        if pending.call.request_id is not None:
            dispatcher._journal_update(
                pending.call.request_id,
                status="aborted",
                error_code="TIMEOUT_EXCEEDED",
            )
        dispatcher._clear_active_request(pending.call)
        dispatcher.agent_status.idle()
        completed += 1
    return completed


def finish_create_dialog(dispatcher: Any, call: Any, dialog: Any) -> None:
    dispatcher._pending_create_dialogs.pop(id(call), None)
    close = getattr(dialog, "close", None)
    if callable(close):
        close()
    delete_later = getattr(dialog, "deleteLater", None)
    if callable(delete_later):
        delete_later()


def gui_document(dispatcher: Any, doc_name: str | None) -> Any | None:
    direct = getattr(dispatcher.gui, "ActiveDocument", None)
    if direct is not None:
        return direct
    if dispatcher.gui is None or not doc_name:
        return None
    get_document = getattr(dispatcher.gui, "getDocument", None)
    if not callable(get_document):
        return None
    try:
        return get_document(doc_name)
    except Exception:
        return None

