"""QTimer queue and atomic FreeCAD execution for all bridge methods."""

from __future__ import annotations

import time
from collections import OrderedDict, deque
from concurrent.futures import Future
from dataclasses import dataclass
from queue import Empty, Queue
from threading import Lock, get_ident
from typing import Any
from uuid import uuid4

from knowledge.index import ensure_project_memory_scaffold
from walter_bridge.drawing import create_techdraw_page
from walter_bridge.exporter import export_manufacturing
from walter_bridge.fem import _restore_visual_state, run_fem_analysis
from walter_bridge.handlers import (
    _CAM_WRITE_METHODS,
    _EXTERNAL_SIDE_EFFECT_METHODS,
    _JOURNALED_METHODS,
    _LIFECYCLE_METHODS,
    _MODELING_WRITE_METHODS,
    _READ_METHODS,
    _SESSION_MUTATING_METHODS,
    _WRITE_METHODS,
    SESSION_MODES,
    WRITE_ACTION_LABELS,
    enforce_session_mode,
    is_mutating_method,
)
from walter_bridge.handlers.external import execute_external
from walter_bridge.handlers.fem_jobs import (
    complete_background_fem,
    contains_fem_replacement,
    merge_fem_artifact,
    poll_background_calls,
    replace_fem_links,
    start_background_fem,
)
from walter_bridge.handlers.lifecycle import (
    begin_create_document_dialog,
    cancel_create_document_dialog,
    complete_create_document_dialog,
    execute_lifecycle,
    finish_create_dialog,
    gui_document,
    poll_create_document_dialogs,
)
from walter_bridge.handlers.read import execute_read
from walter_bridge.handlers.write import (
    _status_strings,
    capture_rollback_state,
    create_box,
    mutate_document,
    resize_box,
    restore_rollback_state,
)
from walter_bridge.inspector import (
    build_revision_snapshot,
    compact_shape_summary,
    is_edit_mode_active,
    resolve_document,
)
from walter_bridge.observer import RevisionObserver, capture_console
from walter_bridge.protocol import WalterRpcError
from walter_bridge.snapshot import export_semantic_snapshot
from walter_bridge.status import AgentStatus
from walter_bridge.worker import BackgroundWorker, resolve_freecadcmd
from walter_tools.loader import ToolLoader, UsageToken

_TIMER_INTERVAL_MS = 25
_CREATE_DOCUMENT_DIALOG_TIMEOUT_MS = 180_000

__all__ = [
    "BridgeDispatcher",
    "PendingCreateDialog",
    "QueuedCall",
    "SESSION_MODES",
    "_CAM_WRITE_METHODS",
    "_EXTERNAL_SIDE_EFFECT_METHODS",
    "_JOURNALED_METHODS",
    "_LIFECYCLE_METHODS",
    "_MODELING_WRITE_METHODS",
    "_READ_METHODS",
    "_SESSION_MUTATING_METHODS",
    "_WRITE_METHODS",
    "create_techdraw_page",
    "enforce_session_mode",
    "export_manufacturing",
    "export_semantic_snapshot",
    "is_mutating_method",
    "resolve_freecadcmd",
    "run_fem_analysis",
]


@dataclass(slots=True)
class QueuedCall:
    method: str
    params: dict[str, Any]
    future: Future[dict[str, Any]]
    request_id: str | None = None
    deadline_ms: int | None = None
    agent_role: str | None = None
    agent_name: str | None = None


@dataclass(slots=True)
class PendingCreateDialog:
    call: QueuedCall
    dialog: Any
    deadline_ms: int



class BridgeDispatcher:
    """Marshal calls from a network thread onto FreeCAD's Qt GUI thread."""

    def __init__(
        self,
        app: Any,
        gui: Any | None = None,
        *,
        tool_loader: ToolLoader | None = None,
        status: AgentStatus | None = None,
        worker: BackgroundWorker | None = None,
    ) -> None:
        self.app = app
        self.gui = gui
        self.revisions = RevisionObserver()
        self.tool_loader = tool_loader or ToolLoader()
        self.agent_status = status or AgentStatus()
        self.worker = worker or BackgroundWorker()
        self._queue: Queue[QueuedCall] = Queue()
        self._timer: Any | None = None
        self._main_thread_id: int | None = None
        self._recent_transactions: deque[dict[str, Any]] = deque(maxlen=50)
        self._bridge_instance_id = str(uuid4())
        self._request_journal: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._request_journal_lock = Lock()
        self._active_request_lock = Lock()
        self._active_requests: OrderedDict[int, dict[str, Any]] = OrderedDict()
        self._background_calls: dict[str, QueuedCall] = {}
        self._pending_create_dialogs: dict[int, PendingCreateDialog] = {}

    def start(self) -> None:
        self.revisions.attach(self.app)
        if self._timer is not None:
            return
        from PySide import QtCore

        self._timer = QtCore.QTimer()
        self._main_thread_id = get_ident()
        self._timer.setInterval(_TIMER_INTERVAL_MS)
        self._timer.timeout.connect(self.drain)
        self._timer.start()

    def stop(self) -> None:
        for pending in list(self._pending_create_dialogs.values()):
            self._finish_create_dialog(pending.call, pending.dialog)
            if not pending.call.future.done():
                pending.call.future.set_exception(
                    WalterRpcError(
                        "BRIDGE_STOPPED",
                        "FreeCAD bridge stopped while the Save File dialog was open",
                    )
                )
            self._clear_active_request(pending.call)
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        self._main_thread_id = None
        self.worker.cancel_all()
        self.revisions.detach(self.app)

    def submit(
        self,
        method: str,
        params: dict[str, Any],
        *,
        session_mode: str = "write",
        agent_role: str | None = None,
        agent_name: str | None = None,
    ) -> Future[dict[str, Any]]:
        enforce_session_mode(method, session_mode)
        future: Future[dict[str, Any]] = Future()
        request_id = None
        deadline_ms = None
        if method in _JOURNALED_METHODS:
            request_id = params.get("request_id")
            deadline_ms = params.get("deadline_ms")
            if not isinstance(request_id, str) or not request_id.strip():
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    "Journaled calls require a non-empty request_id",
                )
            if (
                isinstance(deadline_ms, bool)
                or not isinstance(deadline_ms, int)
                or deadline_ms <= 0
            ):
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    "Journaled calls require a positive integer deadline_ms",
                )
            self._journal_update(
                request_id,
                status="queued",
                method=method,
                deadline_ms=deadline_ms,
            )
        call = QueuedCall(
            method,
            params,
            future,
            request_id=request_id,
            deadline_ms=deadline_ms,
            agent_role=agent_role,
            agent_name=agent_name,
        )
        self._set_active_request(call, "queued")
        self._queue.put(call)
        return future

    def drain(self, limit: int = 256) -> int:
        """Drain queued calls. Connected only to QTimer in production."""
        if self._main_thread_id is not None and get_ident() != self._main_thread_id:
            raise RuntimeError("QTimer dispatcher was invoked outside FreeCAD's main thread")
        processed = 0
        processed += self._poll_background_calls()
        processed += self._poll_create_document_dialogs()
        for _ in range(limit):
            try:
                call = self._queue.get_nowait()
            except Empty:
                break
            if (
                call.request_id is not None
                and call.deadline_ms is not None
                and self._now_ms() > call.deadline_ms
            ):
                self._journal_update(
                    call.request_id,
                    status="expired",
                    error_code="EXPIRED_BEFORE_EXECUTION",
                )
                self._clear_active_request(call)
                call.future.set_exception(
                    WalterRpcError(
                        "TIMEOUT_EXCEEDED",
                        "Request expired before FreeCAD transaction execution",
                        data={
                            "error_code": "EXPIRED_BEFORE_EXECUTION",
                            "request_id": call.request_id,
                            "deadline_ms": call.deadline_ms,
                        },
                    )
                )
                self._queue.task_done()
                processed += 1
                continue
            if call.request_id is not None:
                self._journal_update(call.request_id, status="running")
            self._set_active_request(call, "running")
            if (
                call.method == "create_document"
                and call.params.get("use_file_dialog") is True
                and self._begin_create_document_dialog(call)
            ):
                self._queue.task_done()
                processed += 1
                continue
            if call.method == "run_fem_analysis" and self._timer is not None:
                job = None
                try:
                    job = self._start_background_fem(call)
                except BaseException as exc:
                    call.future.set_exception(exc)
                    if call.request_id is not None:
                        self._journal_update(
                            call.request_id,
                            status="aborted",
                            error_code=getattr(exc, "error_code", "INTERNAL_ERROR"),
                        )
                    self._clear_active_request(call)
                self._queue.task_done()
                processed += 1
                if job is not None:
                    self._background_calls[job.job_id] = call
                continue
            try:
                if call.agent_role is None and call.agent_name is None:
                    result = self.execute(call.method, call.params)
                else:
                    result = self.execute(
                        call.method,
                        call.params,
                        agent_role=call.agent_role,
                        agent_name=call.agent_name,
                    )
                call.future.set_result(result)
                if call.request_id is not None:
                    self._journal_update(
                        call.request_id,
                        status="committed",
                        state_revision=result.get("state_revision"),
                    )
            except BaseException as exc:
                call.future.set_exception(exc)
                if call.request_id is not None:
                    self._journal_update(
                        call.request_id,
                        status="aborted",
                        error_code=getattr(exc, "error_code", "INTERNAL_ERROR"),
                    )
            finally:
                self._clear_active_request(call)
                self._queue.task_done()
                processed += 1
        return processed

    def execute(
        self,
        method: str,
        params: dict[str, Any],
        *,
        agent_role: str | None = None,
        agent_name: str | None = None,
    ) -> dict[str, Any]:
        """Execute a validated call on the Qt main thread."""
        inferred_state = self._inferred_status(method)
        active_job_id = self.agent_status.snapshot()["active_job_id"]
        preserve_status = False
        if inferred_state is not None and not isinstance(active_job_id, str):
            self.agent_status.set(
                inferred_state,
                self._stage_label(method, params),
                agent_name=agent_name,
                agent_role=agent_role,
            )
        try:
            return self._execute(
                method,
                params,
                agent_role=agent_role,
                agent_name=agent_name,
            )
        except BaseException as exc:
            if getattr(exc, "error_code", None) == "BUSY_IN_EDIT_MODE":
                preserve_status = True
                self.agent_status.set(
                    "paused_edit_mode",
                    "Waiting for FreeCAD edit mode to close",
                    agent_name=agent_name,
                    agent_role=agent_role,
                )
            raise
        finally:
            if (
                method != "set_agent_status"
                and inferred_state is not None
                and inferred_state != "solving"
                and not isinstance(active_job_id, str)
                and not preserve_status
            ):
                self.agent_status.idle()

    def _execute(
        self,
        method: str,
        params: dict[str, Any],
        *,
        agent_role: str | None = None,
        agent_name: str | None = None,
    ) -> dict[str, Any]:
        agent_fields: dict[str, Any] = {}
        if agent_role is not None:
            agent_fields["agent_role"] = agent_role
        if agent_name is not None:
            agent_fields["agent_name"] = agent_name
        if method in _JOURNALED_METHODS:
            started = time.perf_counter()
            summary = None
            reason = params.get("reason")
            if method == "execute_freecad_python" and isinstance(reason, str):
                summary = reason.strip()[:160] or None
            try:
                result = (
                    self._execute_lifecycle(method, params)
                    if method in _LIFECYCLE_METHODS
                    else (
                        self._execute_external(method, params)
                        if method in _EXTERNAL_SIDE_EFFECT_METHODS
                        else self._execute_write(method, params)
                    )
                )
            except BaseException as exc:
                self._recent_transactions.append(
                    {
                        "method": method,
                        "status": "aborted",
                        "duration_ms": round((time.perf_counter() - started) * 1000, 3),
                        "error_code": getattr(exc, "error_code", "INTERNAL_ERROR"),
                        **agent_fields,
                        **({"summary": summary} if summary is not None else {}),
                    }
                )
                raise
            self._recent_transactions.append(
                {
                    "method": method,
                    "status": "committed",
                    "duration_ms": round((time.perf_counter() - started) * 1000, 3),
                    "state_revision": result.get("state_revision"),
                    **agent_fields,
                    **({"summary": summary} if summary is not None else {}),
                }
            )
            return result
        if method == "set_agent_status":
            return self._set_agent_status(
                params,
                agent_role=agent_role,
                agent_name=agent_name,
            )
        return execute_read(self, method, params)

    @staticmethod
    def _inferred_status(method: str) -> str | None:
        if method in {
            "inspect_document",
            "query_document",
            "query_sub_elements",
            "get_selection",
            "capture_viewport",
        }:
            return "inspecting"
        if method in {"audit_geometry", "brep_local_clearance", "audit_dfm"}:
            return "auditing"
        if method == "run_fem_analysis":
            return "solving"
        if method in _EXTERNAL_SIDE_EFFECT_METHODS:
            return "exporting"
        if method in _WRITE_METHODS or method in _LIFECYCLE_METHODS:
            return "modeling"
        return None

    @staticmethod
    def _stage_label(method: str, params: dict[str, Any]) -> str:
        object_name = params.get("object_name") or params.get("analysis_name")
        suffix = f" ({object_name})" if isinstance(object_name, str) else ""
        return f"{method.replace('_', ' ')}{suffix}"[:160]

    def _set_agent_status(
        self,
        params: dict[str, Any],
        *,
        agent_role: str | None = None,
        agent_name: str | None = None,
    ) -> dict[str, Any]:
        state = params.get("state")
        label = params.get("stage_label", "")
        ttl = params.get("ttl_seconds", 60)
        if not isinstance(state, str) or not isinstance(label, str):
            raise WalterRpcError(
                "INVALID_REQUEST",
                "state and stage_label must be strings",
            )
        try:
            return self.agent_status.set(
                state,
                label,
                ttl_seconds=ttl,
                agent_name=agent_name,
                agent_role=agent_role,
            )
        except (TypeError, ValueError) as exc:
            raise WalterRpcError("INVALID_REQUEST", str(exc)) from exc

    def get_background_job_status(self, job_id: Any) -> dict[str, Any]:
        if not isinstance(job_id, str) or not job_id:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "job_id must be a non-empty string",
            )
        result = self.worker.status(job_id)
        if result is None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Unknown background job {job_id!r}",
            )
        return result

    def cancel_background_job(self, job_id: Any) -> dict[str, Any]:
        try:
            return self.worker.cancel(self.get_background_job_status(job_id)["job_id"])
        except KeyError as exc:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Unknown background job {job_id!r}",
            ) from exc

    def _start_background_fem(self, call: QueuedCall) -> Any:
        return start_background_fem(self, call)

    def _poll_background_calls(self) -> int:
        return poll_background_calls(self)

    def _complete_background_fem(
        self,
        call: QueuedCall,
        result: dict[str, Any],
    ) -> dict[str, Any]:
        return complete_background_fem(self, call, result)

    @staticmethod
    def _merge_fem_artifact(
        document: Any,
        artifact: Any,
        *,
        fem_object_names: Any = None,
    ) -> None:
        merge_fem_artifact(
            document,
            artifact,
            fem_object_names=fem_object_names,
        )

    @staticmethod
    def _replace_fem_links(value: Any, replacements: dict[Any, Any]) -> Any:
        return replace_fem_links(value, replacements)

    @staticmethod
    def _contains_fem_replacement(value: Any, replacements: dict[Any, Any]) -> bool:
        return contains_fem_replacement(value, replacements)

    def _require_gui(self) -> Any:
        if self.gui is None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "This method requires a running FreeCAD GUI",
            )
        return self.gui

    @property
    def recent_transactions(self) -> list[dict[str, Any]]:
        return [dict(item) for item in self._recent_transactions]

    @property
    def active_requests(self) -> list[dict[str, Any]]:
        with self._active_request_lock:
            return [dict(item) for item in self._active_requests.values()]

    def _set_active_request(self, call: QueuedCall, status: str) -> None:
        with self._active_request_lock:
            entry: dict[str, Any] = {
                "method": call.method,
                "status": status,
                "queued_at": (
                    self._active_requests.get(id(call), {}).get("queued_at") or time.monotonic()
                ),
            }
            if call.agent_role is not None:
                entry["agent_role"] = call.agent_role
            if call.agent_name is not None:
                entry["agent_name"] = call.agent_name
            self._active_requests[id(call)] = entry

    def _clear_active_request(self, call: QueuedCall) -> None:
        with self._active_request_lock:
            self._active_requests.pop(id(call), None)

    @property
    def bridge_instance_id(self) -> str:
        return self._bridge_instance_id

    def get_request_status(self, request_id: Any) -> dict[str, Any]:
        if not isinstance(request_id, str) or not request_id:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "request_id must be a non-empty string",
            )
        with self._request_journal_lock:
            entry = self._request_journal.get(request_id)
            result = dict(entry) if entry is not None else {"status": "unknown"}
        return {
            "request_id": request_id,
            **result,
            "bridge_instance_id": self._bridge_instance_id,
        }

    def _journal_update(self, request_id: str, **values: Any) -> None:
        with self._request_journal_lock:
            current = self._request_journal.pop(request_id, {"request_id": request_id})
            current.update(values)
            self._request_journal[request_id] = current
            while len(self._request_journal) > 100:
                self._request_journal.popitem(last=False)

    @staticmethod
    def _now_ms() -> int:
        return int(time.time() * 1000)

    def _execute_write(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        document = resolve_document(self.app, params.get("doc_name"))
        if is_edit_mode_active(self.app, document, self.gui):
            raise WalterRpcError(
                "BUSY_IN_EDIT_MODE",
                "FreeCAD has an active Task Panel or Sketch edit mode",
                data={"state_revision": self.revisions.revision(document)},
            )
        if bool(getattr(document, "Partial", False)):
            raise WalterRpcError(
                "PARTIAL_DOCUMENT",
                (
                    f"Document {document.Name!r} is partially loaded (PartialDoc) "
                    "and cannot be edited or recomputed; call open_document or "
                    "activate_document to load it fully first"
                ),
                data={
                    "doc_name": document.Name,
                    "file_path": str(getattr(document, "FileName", "") or ""),
                    "state_revision": self.revisions.revision(document),
                    "recommended_rpc": "open_document",
                },
            )
        self.revisions.check(document, params.get("expected_revision"))
        action = WRITE_ACTION_LABELS[method]
        rollback = capture_rollback_state(self.gui, method, params, document)
        fem_visual_state = rollback["fem_visual_state"]
        pre_revision = self.revisions.revision(document)
        if self.revisions.get_snapshot(document.Name, pre_revision) is None:
            self.revisions.record_snapshot(
                document.Name,
                pre_revision,
                build_revision_snapshot(document),
            )
        usage_token: UsageToken | None = None
        with self.revisions.managed_write(document), capture_console(self.app) as console:
            document.openTransaction(f"WALTER: {action}")
            try:
                document_path = str(getattr(document, "FileName", "") or "")
                if document_path:
                    ensure_project_memory_scaffold(document_path)
                result = self._mutate(method, params, document)
                usage_token = result.pop("_walter_usage_token", None)
                document.recompute()
                invalid_link_messages = [
                    entry
                    for entry in console.entries
                    if "invalid edge link" in entry["message"].casefold()
                    or "missing element reference" in entry["message"].casefold()
                ]
                if invalid_link_messages:
                    raise WalterRpcError(
                        "RECOMPUTE_FAILED",
                        "FreeCAD emitted an invalid dress-up edge reference",
                        data={
                            "method": method,
                            "console": invalid_link_messages,
                        },
                    )
                failures = [
                    {
                        "Name": obj.Name,
                        "Label": obj.Label,
                        "TypeId": obj.TypeId,
                        "State": [str(state) for state in obj.State],
                        "Status": _status_strings(obj),
                    }
                    for obj in document.Objects
                    if any(str(state).lower() == "error" for state in obj.State)
                ]
                if failures:
                    raise WalterRpcError(
                        "RECOMPUTE_FAILED",
                        "FreeCAD recompute produced object errors",
                        data={
                            "failing_objects": failures,
                            "console": console.entries,
                        },
                    )
                document.commitTransaction()
            except BaseException:
                document.abortTransaction()
                restore_rollback_state(
                    self.gui,
                    self.tool_loader,
                    document,
                    rollback,
                    usage_token,
                )
                raise
        if self.gui is not None:
            self.gui.updateGui()
        _restore_visual_state(self.gui, document, fem_visual_state)
        post_revision = self.revisions.revision(document)
        self.revisions.record_snapshot(
            document.Name,
            post_revision,
            build_revision_snapshot(document),
        )
        response = {
            **result,
            "doc_name": document.Name,
            "state_revision": post_revision,
        }
        if isinstance(result, dict) and "shape_summary" not in result:
            summary: dict[str, Any] | None = None
            obj_entry = result.get("object")
            if isinstance(obj_entry, dict) and isinstance(obj_entry.get("Name"), str):
                summary = compact_shape_summary(document.getObject(obj_entry["Name"]))
            if summary is None:
                body_entry = result.get("body")
                if isinstance(body_entry, dict) and isinstance(body_entry.get("Name"), str):
                    summary = compact_shape_summary(document.getObject(body_entry["Name"]))
            if summary is not None:
                response["shape_summary"] = summary
        return response

    def _execute_lifecycle(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        return execute_lifecycle(self, method, params)

    def _begin_create_document_dialog(self, call: QueuedCall) -> bool:
        return begin_create_document_dialog(self, call)

    def _complete_create_document_dialog(
        self,
        pending: PendingCreateDialog,
        selected_path: str,
    ) -> None:
        complete_create_document_dialog(self, pending, selected_path)

    def _cancel_create_document_dialog(self, pending: PendingCreateDialog) -> None:
        cancel_create_document_dialog(self, pending)

    def _poll_create_document_dialogs(self) -> int:
        return poll_create_document_dialogs(self)

    def _finish_create_dialog(self, call: QueuedCall, dialog: Any) -> None:
        finish_create_dialog(self, call, dialog)

    def _gui_document(self, document: Any | None) -> Any | None:
        return gui_document(self, document)

    def _execute_external(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        return execute_external(self, method, params)

    def _mutate(self, method: str, params: dict[str, Any], document: Any) -> dict[str, Any]:
        return mutate_document(self, method, params, document)

    @staticmethod
    def _create_box(params: dict[str, Any], document: Any) -> dict[str, Any]:
        return create_box(params, document)

    @staticmethod
    def _resize_box(params: dict[str, Any], document: Any) -> dict[str, Any]:
        return resize_box(params, document)
