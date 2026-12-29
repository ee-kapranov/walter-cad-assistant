"""QTimer queue and atomic FreeCAD execution for all bridge methods."""

from __future__ import annotations

import shutil
import tempfile
import time
from collections import OrderedDict, deque
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Queue
from threading import Lock, get_ident
from typing import Any
from uuid import uuid4

from knowledge.index import ensure_project_memory_scaffold
from walter_bridge import __version__
from walter_bridge.analysis import audit_geometry
from walter_bridge.cam import (
    add_cam_operation,
    add_cam_toolbit,
    create_cam_job,
    export_gcode,
    get_cam_capabilities,
    inspect_cam_job,
)
from walter_bridge.cleanup import cleanup_model_tree
from walter_bridge.dfm import audit_dfm
from walter_bridge.documents import (
    activate_document,
    create_document,
    open_document,
    save_document_as,
)
from walter_bridge.drawing import create_techdraw_page, export_techdraw_pdf
from walter_bridge.execution import execute_python
from walter_bridge.exporter import export_manufacturing
from walter_bridge.fem import (
    _capture_heatmap,
    _restore_visual_state,
    _snapshot_visual_state,
    get_fem_capabilities,
    is_fem_artifact_object,
    run_fem_analysis,
)
from walter_bridge.inspector import (
    build_revision_snapshot,
    get_selection,
    inspect_document,
    is_edit_mode_active,
    query_document,
    query_sub_elements,
    resolve_document,
    sanitize_model_string,
)
from walter_bridge.modeling import execute_modeling
from walter_bridge.observer import RevisionObserver, capture_console
from walter_bridge.protocol import PROTOCOL_VERSION, WalterRpcError
from walter_bridge.reference import attach_reference_image
from walter_bridge.robotics import export_robotics_model
from walter_bridge.slicer import slice_for_3d_printing
from walter_bridge.snapshot import export_semantic_snapshot
from walter_bridge.status import AgentStatus
from walter_bridge.viewport import capture_viewport
from walter_bridge.workbenches import (
    WORKBENCH_WRITE_METHODS,
    execute_workbench,
    get_workbench_capabilities,
)
from walter_bridge.worker import BackgroundWorker, resolve_freecadcmd
from walter_tools.loader import ToolLoader, UsageToken

_TIMER_INTERVAL_MS = 25
_CREATE_DOCUMENT_DIALOG_TIMEOUT_MS = 180_000
_READ_METHODS = {
    "walter.hello",
    "walter.get_request_status",
    "inspect_document",
    "query_document",
    "query_sub_elements",
    "get_selection",
    "capture_viewport",
    "audit_geometry",
    "audit_dfm",
    "get_workbench_capabilities",
    "get_fem_capabilities",
    "get_cam_capabilities",
    "inspect_cam_job",
    "search_reusable_tools",
    "set_agent_status",
    "get_agent_status",
    "get_background_job_status",
    "cancel_background_job",
}
_CAM_WRITE_METHODS = {
    "create_cam_job",
    "add_cam_toolbit",
    "add_cam_operation",
}
_MODELING_WRITE_METHODS = {
    "create_body",
    "attach_reference_image",
    "create_varset",
    "set_parameter",
    "set_object_property",
    "create_sketch",
    "add_sketch_geometry_and_constraints",
    "add_datum_plane",
    "add_pad",
    "add_pocket",
    "add_revolution",
    "add_loft",
    "add_pattern",
    "add_dressup",
    "add_countersunk_hole_pattern",
}
_WRITE_METHODS = (
    {
        "create_box",
        "resize_box",
        "cleanup_model_tree",
        "execute_freecad_python",
        "run_fem_analysis",
        "create_techdraw_page",
        "run_reusable_tool",
        "save_document_as",
    }
    | _MODELING_WRITE_METHODS
    | set(WORKBENCH_WRITE_METHODS)
    | _CAM_WRITE_METHODS
)
_LIFECYCLE_METHODS = {"create_document", "open_document", "activate_document"}
_EXTERNAL_SIDE_EFFECT_METHODS = {
    "export_manufacturing",
    "export_semantic_snapshot",
    "capture_viewport_asset",
    "export_techdraw_pdf",
    "slice_for_3d_printing",
    "export_gcode",
    "export_robotics_model",
}
_JOURNALED_METHODS = _WRITE_METHODS | _LIFECYCLE_METHODS | _EXTERNAL_SIDE_EFFECT_METHODS
_SESSION_MUTATING_METHODS = _JOURNALED_METHODS | {
    "set_agent_status",
    "cancel_background_job",
}
SESSION_MODES = frozenset({"read_only", "write"})


def is_mutating_method(method: str) -> bool:
    """Return whether a bridge method can mutate the live document or environment."""
    return method in _SESSION_MUTATING_METHODS


def enforce_session_mode(
    method: str,
    session_mode: str = "write",
) -> None:
    """Reject a write before it can enter the main-thread execution queue."""
    if session_mode not in SESSION_MODES:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "walter.hello session_mode must be 'read_only' or 'write'",
            data={"session_mode": session_mode},
        )
    if session_mode == "read_only" and is_mutating_method(method):
        raise WalterRpcError(
            "READ_ONLY_SESSION_FORBIDDEN",
            f"{method} is forbidden for a read-only bridge session",
            data={"method": method, "session_mode": session_mode},
        )


@dataclass(slots=True)
class QueuedCall:
    method: str
    params: dict[str, Any]
    future: Future[dict[str, Any]]
    request_id: str | None = None
    deadline_ms: int | None = None


@dataclass(slots=True)
class PendingCreateDialog:
    call: QueuedCall
    dialog: Any
    deadline_ms: int


def _number(params: dict[str, Any], name: str, default: float) -> float:
    value = params.get(name, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be a positive number")
    return float(value)


def _status_strings(obj: Any) -> list[str]:
    status = obj.getStatusString() if hasattr(obj, "getStatusString") else ""
    if isinstance(status, str):
        return [status] if status else []
    return [str(item) for item in status]


def _object_name(params: dict[str, Any], name: str, default: str) -> str:
    value = params.get(name, default)
    if not isinstance(value, str) or not value.strip():
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be a non-empty string")
    return value.strip()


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
                result = self.execute(call.method, call.params)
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

    def execute(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        """Execute a validated call on the Qt main thread."""
        inferred_state = self._inferred_status(method)
        active_job_id = self.agent_status.snapshot()["active_job_id"]
        preserve_status = False
        if inferred_state is not None and not isinstance(active_job_id, str):
            self.agent_status.set(
                inferred_state,
                self._stage_label(method, params),
            )
        try:
            return self._execute(method, params)
        except BaseException as exc:
            if getattr(exc, "error_code", None) == "BUSY_IN_EDIT_MODE":
                preserve_status = True
                self.agent_status.set(
                    "paused_edit_mode",
                    "Waiting for FreeCAD edit mode to close",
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

    def _execute(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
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
                    **({"summary": summary} if summary is not None else {}),
                }
            )
            return result
        if method == "walter.hello":
            document = self.app.ActiveDocument
            return {
                "protocol_version": PROTOCOL_VERSION,
                "bridge_instance_id": self._bridge_instance_id,
                "bridge_version": __version__,
                "freecad_version": list(self.app.Version()),
                "process_id": __import__("os").getpid(),
                "supported_methods": sorted(
                    _READ_METHODS
                    | _WRITE_METHODS
                    | _LIFECYCLE_METHODS
                    | _EXTERNAL_SIDE_EFFECT_METHODS
                ),
                "active_documents": sorted(self.app.listDocuments()),
                "active_document": document.Name if document is not None else None,
                "state_revision": self.revisions.revision(document) if document else 0,
                "agent_status": self.agent_status.snapshot(),
            }
        if method == "walter.get_request_status":
            return self.get_request_status(params.get("request_id"))
        if method == "set_agent_status":
            return self._set_agent_status(params)
        if method == "get_agent_status":
            return self.agent_status.snapshot()
        if method == "get_background_job_status":
            return self.get_background_job_status(params.get("job_id"))
        if method == "cancel_background_job":
            return self.cancel_background_job(params.get("job_id"))
        if method == "get_workbench_capabilities":
            return get_workbench_capabilities()
        if method == "get_fem_capabilities":
            return get_fem_capabilities()
        if method == "get_cam_capabilities":
            return get_cam_capabilities()
        if method == "inspect_cam_job":
            document = resolve_document(self.app, params.get("doc_name"))
            return inspect_cam_job(document, params)
        if method == "search_reusable_tools":
            return self.tool_loader.search(
                query=params.get("query", ""),
                category=params.get("category"),
            )
        if method == "inspect_document":
            document = (
                resolve_document(self.app, params.get("doc_name"))
                if params.get("doc_name") is not None
                else self.app.ActiveDocument
            )
            state_revision = (
                self.revisions.revision(document) if document is not None else 0
            )
            return inspect_document(
                self.app,
                state_revision,
                doc_name=params.get("doc_name"),
                depth=params.get("depth", 2),
                object_filter=params.get("filter"),
                offset=params.get("offset", 0),
                limit=params.get("limit", 200),
                since_revision=params.get("since_revision"),
                revision_observer=self.revisions,
            )
        document = resolve_document(self.app, params.get("doc_name"))
        if method == "audit_geometry":
            return audit_geometry(
                document,
                self.revisions.revision(document),
                params,
            )
        if method == "audit_dfm":
            return audit_dfm(
                self.gui,
                document,
                self.revisions.revision(document),
                params,
            )
        if method == "query_document":
            return query_document(
                self.app,
                self.revisions.revision(document),
                doc_name=params.get("doc_name"),
                object_names=params.get("object_names"),
                type_ids=params.get("type_ids"),
                type_id_contains=params.get("type_id_contains"),
                name_contains=params.get("name_contains"),
                name_patterns=params.get("name_patterns"),
                fields=params.get("fields"),
                property_names=params.get("property_names"),
                shape_fields=params.get("shape_fields"),
                compact=params.get("compact", True),
                offset=params.get("offset", 0),
                limit=params.get("limit", 50),
            )
        if method == "query_sub_elements":
            return query_sub_elements(
                self.app,
                self.revisions.revision(document),
                doc_name=params.get("doc_name"),
                object_name=params.get("object_name"),
                sub_element_types=params.get("sub_element_types"),
                geometry_types=params.get("geometry_types"),
                min_area=params.get("min_area"),
                max_area=params.get("max_area"),
                min_length=params.get("min_length"),
                max_length=params.get("max_length"),
                x_range=params.get("x_range"),
                y_range=params.get("y_range"),
                z_range=params.get("z_range"),
                normal_direction=params.get("normal_direction"),
                min_normal_alignment=params.get("min_normal_alignment"),
                sort_by=params.get("sort_by"),
                compact=params.get("compact", True),
                offset=params.get("offset", 0),
                limit=params.get("limit", 100),
            )
        if method == "get_selection":
            self._require_gui()
            return get_selection(self.gui, doc_name=params.get("doc_name"))
        if method == "capture_viewport":
            self._require_gui()
            return capture_viewport(
                self.gui,
                doc_name=params.get("doc_name"),
                views=params.get("views"),
                display_mode=params.get("display_mode", "rendered"),
                clip_plane=params.get("clip_plane"),
                resolution=params.get("resolution"),
                frame_object_name=params.get("frame_object_name"),
            )
        if method == "capture_viewport_asset":
            self._require_gui()
            return capture_viewport(
                self.gui,
                doc_name=params.get("doc_name"),
                views=params.get("views"),
                display_mode=params.get("display_mode", "rendered"),
                clip_plane=params.get("clip_plane"),
                resolution=params.get("resolution"),
                output_dir=params.get("output_dir"),
                overwrite=params.get("overwrite", False),
                frame_object_name=params.get("frame_object_name"),
            )
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Unsupported bridge method {method!r}",
            jsonrpc_code=-32601,
        )

    @staticmethod
    def _inferred_status(method: str) -> str | None:
        if method in {"inspect_document", "query_document", "query_sub_elements", "get_selection"}:
            return "inspecting"
        if method in {"audit_geometry", "audit_dfm"}:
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

    def _set_agent_status(self, params: dict[str, Any]) -> dict[str, Any]:
        state = params.get("state")
        label = params.get("stage_label", "")
        ttl = params.get("ttl_seconds", 60)
        if not isinstance(state, str) or not isinstance(label, str):
            raise WalterRpcError(
                "INVALID_REQUEST",
                "state and stage_label must be strings",
            )
        try:
            return self.agent_status.set(state, label, ttl_seconds=ttl)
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
        document = resolve_document(self.app, call.params.get("doc_name"))
        if is_edit_mode_active(self.app, document, self.gui):
            self.agent_status.set(
                "paused_edit_mode",
                "Waiting for FreeCAD edit mode to close",
            )
            raise WalterRpcError(
                "BUSY_IN_EDIT_MODE",
                "FreeCAD has an active Task Panel or Sketch edit mode",
            )
        self.revisions.check(document, call.params.get("expected_revision"))
        timeout = float(call.params.get("timeout_seconds", 45.0))
        workspace = Path(tempfile.mkdtemp(prefix="walter-fem-job-"))
        snapshot = workspace / f"{document.Name}.FCStd"
        try:
            document.saveCopy(str(snapshot))
            params = dict(call.params)
            params.pop("request_id", None)
            params.pop("deadline_ms", None)
            params["capture_heatmap"] = False
            self.agent_status.set("solving", "Preparing isolated FEM solve")
            job = self.worker.start_python_job(
                executable=resolve_freecadcmd(self.app),
                module="walter_bridge.fem",
                request={
                    "document_path": str(snapshot),
                    "source_file_path": (
                        sanitize_model_string(getattr(document, "FileName", "") or "")
                        or None
                    ),
                    "state_revision": self.revisions.revision(document),
                    "params": params,
                },
                timeout_seconds=timeout + 2.0,
                workspace=workspace,
                retain_workspace_on_success=True,
            )
        except Exception:
            shutil.rmtree(workspace, ignore_errors=True)
            raise
        self.agent_status.set(
            "solving",
            "Running isolated Gmsh/CalculiX analysis",
            ttl_seconds=timeout + 30.0,
            active_job_id=job.job_id,
        )
        return job

    def _poll_background_calls(self) -> int:
        completed = 0
        for job_id, call in list(self._background_calls.items()):
            job_status = self.worker.status(job_id)
            if job_status is None or job_status["status"] == "running":
                continue
            self._background_calls.pop(job_id, None)
            if job_status["status"] == "completed":
                try:
                    result = self._complete_background_fem(
                        call,
                        dict(job_status.get("result") or {}),
                    )
                    call.future.set_result(
                        {
                            **result,
                            "job_id": job_id,
                            "job_status": "completed",
                        }
                    )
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
                    release = getattr(self.worker, "release", None)
                    if callable(release):
                        release(job_id)
            else:
                job_result = job_status.get("result")
                result_error_code = (
                    job_result.get("error_code")
                    if isinstance(job_result, dict)
                    else None
                )
                error_code = {
                    "timed_out": "TIMEOUT_EXCEEDED",
                    "cancelled": "CANCELLED",
                    "failed": "SOLVER_FAILED",
                }.get(job_status["status"], "SOLVER_FAILED")
                if (
                    job_status["status"] == "failed"
                    and isinstance(result_error_code, str)
                    and result_error_code
                ):
                    error_code = result_error_code
                call.future.set_exception(
                    WalterRpcError(
                        error_code,
                        job_status.get("error")
                        or f"FEM background job {job_status['status']}",
                        data=job_status,
                    )
                )
                if call.request_id is not None:
                    self._journal_update(
                        call.request_id,
                        status="aborted",
                        error_code=error_code,
                    )
            self._clear_active_request(call)
            if self.agent_status.snapshot()["active_job_id"] == job_id:
                self.agent_status.idle()
            completed += 1
        return completed

    def _complete_background_fem(
        self,
        call: QueuedCall,
        result: dict[str, Any],
    ) -> dict[str, Any]:
        document = resolve_document(self.app, call.params.get("doc_name"))
        artifact_value = result.pop("solved_document_path", None)
        fem_object_names = result.pop("fem_object_names", None)
        if self.gui is None:
            if call.params.get("capture_heatmap") is True:
                result["heatmap"] = {
                    "captured": False,
                    "skipped": True,
                    "reason": "heatmap capture requires a running FreeCAD GUI",
                }
            return {
                **result,
                "file_path": (
                    sanitize_model_string(getattr(document, "FileName", "") or "")
                    or None
                ),
                "state_revision": self.revisions.revision(document),
            }
        if is_edit_mode_active(self.app, document, self.gui):
            raise WalterRpcError(
                "BUSY_IN_EDIT_MODE",
                "FreeCAD has an active Task Panel or Sketch edit mode",
                data={"state_revision": self.revisions.revision(document)},
            )
        self.revisions.check(document, call.params.get("expected_revision"))
        if not isinstance(artifact_value, str):
            raise WalterRpcError(
                "SOLVER_FAILED",
                "FEM background job did not persist a solved document artifact",
            )
        artifact = Path(artifact_value).resolve(strict=True)
        visual_state = _snapshot_visual_state(self.gui, document)
        with self.revisions.managed_write(document):
            document.openTransaction("WALTER: Run native FEM analysis")
            try:
                self._merge_fem_artifact(
                    document,
                    artifact,
                    fem_object_names=fem_object_names,
                )
                document.recompute()
                if self.gui is not None and call.params.get("capture_heatmap") is True:
                    mesh_name = str((result.get("mesh") or {}).get("Name") or "")
                    result_name = ""
                    result_objects = result.get("result_objects") or []
                    if result_objects:
                        result_name = str(result_objects[0].get("Name") or "")
                    mesh = document.getObject(mesh_name)
                    fem_result = document.getObject(result_name)
                    if mesh is None or fem_result is None:
                        raise WalterRpcError(
                            "SOLVER_FAILED",
                            "Solved FEM artifact is missing its native mesh or result",
                            data={
                                "mesh_name": mesh_name,
                                "result_name": result_name,
                            },
                        )
                    result["heatmap"] = _capture_heatmap(
                        self.gui,
                        document,
                        fem_result,
                        mesh,
                    )
                document.commitTransaction()
            except BaseException:
                document.abortTransaction()
                raise
            finally:
                _restore_visual_state(self.gui, document, visual_state)
        if self.gui is not None:
            self.gui.updateGui()
        return {
            **result,
            "file_path": (
                sanitize_model_string(getattr(document, "FileName", "") or "")
                or None
            ),
            "state_revision": self.revisions.revision(document),
        }

    @staticmethod
    def _merge_fem_artifact(
        document: Any,
        artifact: Path,
        *,
        fem_object_names: Any = None,
    ) -> None:
        if (
            not isinstance(fem_object_names, list)
            or not fem_object_names
            or any(
                not isinstance(name, str) or not name.strip()
                for name in fem_object_names
            )
            or len(set(fem_object_names)) != len(fem_object_names)
        ):
            raise WalterRpcError(
                "SOLVER_FAILED",
                "FEM background job did not provide a valid analysis object manifest",
            )
        manifest = {name.strip() for name in fem_object_names}
        conflicts = [
            name
            for name in sorted(manifest)
            if document.getObject(name) is not None
            and not is_fem_artifact_object(document.getObject(name))
        ]
        if conflicts:
            raise WalterRpcError(
                "SOLVER_FAILED",
                "FEM object names collide with non-FEM document objects",
                data={"object_names": conflicts},
            )
        for name in sorted(manifest, reverse=True):
            existing = document.getObject(name)
            if existing is not None:
                document.removeObject(name)
        existing_objects = list(document.Objects)
        merge_project = getattr(document, "mergeProject", None)
        if not callable(merge_project):
            raise WalterRpcError(
                "SOLVER_FAILED",
                "FreeCAD document does not expose mergeProject for FEM result import",
            )
        merge_project(str(artifact))
        imported = [
            obj
            for obj in document.Objects
            if all(obj is not existing for existing in existing_objects)
        ]
        invalid_imports = sorted(
            obj.Name
            for obj in imported
            if obj.Name in manifest and not is_fem_artifact_object(obj)
        )
        if invalid_imports:
            raise WalterRpcError(
                "SOLVER_FAILED",
                "Solved FEM artifact contains non-FEM analysis objects",
                data={"object_names": invalid_imports},
            )
        replacements: dict[Any, Any] = {}
        for original in existing_objects:
            matches = [
                candidate
                for candidate in imported
                if candidate.TypeId == original.TypeId
                and candidate.Label == original.Label
                and candidate.Name.startswith(original.Name)
            ]
            if matches:
                replacements[matches[0]] = original

        for imported_object in imported:
            if imported_object.Name not in manifest:
                continue
            for property_name in imported_object.PropertiesList:
                try:
                    property_type = imported_object.getTypeIdOfProperty(property_name)
                    if "Link" not in property_type:
                        continue
                    current = getattr(imported_object, property_name)
                    if not BridgeDispatcher._contains_fem_replacement(
                        current,
                        replacements,
                    ):
                        continue
                    setattr(
                        imported_object,
                        property_name,
                        BridgeDispatcher._replace_fem_links(current, replacements),
                    )
                except (AttributeError, RuntimeError, TypeError, ValueError) as exc:
                    raise WalterRpcError(
                        "SOLVER_FAILED",
                        "Could not remap solved FEM artifact dependencies",
                        data={
                            "object_name": imported_object.Name,
                            "property_name": property_name,
                            "diagnostics": str(exc),
                        },
                    ) from exc
        retained = [obj for obj in imported if obj.Name in manifest]
        missing = sorted(manifest - {obj.Name for obj in retained})
        if missing:
            raise WalterRpcError(
                "SOLVER_FAILED",
                "Solved FEM artifact did not contain its declared analysis objects",
                data={"object_names": missing},
            )
        for duplicate in reversed(imported):
            if (
                duplicate.Name not in manifest
                and document.getObject(duplicate.Name) is not None
            ):
                document.removeObject(duplicate.Name)

    @staticmethod
    def _replace_fem_links(value: Any, replacements: dict[Any, Any]) -> Any:
        try:
            replacement = replacements.get(value)
        except TypeError:
            replacement = None
        if replacement is not None:
            return replacement
        if isinstance(value, tuple):
            return tuple(
                BridgeDispatcher._replace_fem_links(item, replacements)
                for item in value
            )
        if isinstance(value, list):
            return [
                BridgeDispatcher._replace_fem_links(item, replacements)
                for item in value
            ]
        return value

    @staticmethod
    def _contains_fem_replacement(
        value: Any,
        replacements: dict[Any, Any],
    ) -> bool:
        try:
            if replacements.get(value) is not None:
                return True
        except TypeError:
            pass
        if isinstance(value, (tuple, list)):
            return any(
                BridgeDispatcher._contains_fem_replacement(item, replacements)
                for item in value
            )
        return False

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
            self._active_requests[id(call)] = {
                "method": call.method,
                "status": status,
                "queued_at": (
                    self._active_requests.get(id(call), {}).get("queued_at") or time.monotonic()
                ),
            }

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
        self.revisions.check(document, params.get("expected_revision"))
        action = {
            "attach_reference_image": "Attach calibrated reference image",
            "create_box": "Create native box",
            "resize_box": "Resize native box",
            "cleanup_model_tree": "Clean up model tree",
            "create_body": "Create native body",
            "create_varset": "Create parameter set",
            "set_parameter": "Set parameter",
            "set_object_property": "Set object property",
            "create_sketch": "Create native sketch",
            "add_sketch_geometry_and_constraints": "Constrain native sketch",
            "add_datum_plane": "Create native datum plane",
            "add_pad": "Create native pad",
            "add_pocket": "Create native pocket",
            "add_revolution": "Create native revolution",
            "add_loft": "Create native loft",
            "add_pattern": "Create native pattern",
            "add_dressup": "Create native dress-up",
            "add_countersunk_hole_pattern": "Create native countersunk hole pattern",
            "create_assembly": "Create native assembly",
            "add_assembly_component": "Add native assembly component link",
            "add_assembly_joint": "Create native assembly joint",
            "add_sheetmetal_base_wall": "Create native SheetMetal base wall",
            "add_sheetmetal_bend": "Create native SheetMetal bend",
            "unfold_sheetmetal": "Unfold native SheetMetal model",
            "add_fastener": "Add native Fasteners hardware",
            "add_fastener_to_holes": "Add Fasteners hardware to hole pattern",
            "create_cam_job": "Create native CAM job",
            "add_cam_toolbit": "Add native CAM toolbit",
            "add_cam_operation": "Add native CAM operation",
            "execute_freecad_python": "Execute controlled Python",
            "run_fem_analysis": "Run native FEM analysis",
            "create_techdraw_page": "Create native TechDraw page",
            "run_reusable_tool": "Run reusable FreeCAD tool",
            "save_document_as": "Save FreeCAD document as",
        }[method]
        object_names_before = {obj.Name for obj in document.Objects}
        body_tips_before = {
            obj.Name: getattr(obj, "Tip", None)
            for obj in document.Objects
            if obj.TypeId == "PartDesign::Body"
        }
        dressup_bases_before = {
            obj.Name: (obj.Base[0], list(obj.Base[1]))
            for obj in document.Objects
            if obj.TypeId
            in {
                "PartDesign::Fillet",
                "PartDesign::Chamfer",
                "PartDesign::Draft",
            }
            and isinstance(obj.Base, tuple)
            and len(obj.Base) == 2
            and obj.Base[0] is not None
        }
        fem_visual_state = (
            _snapshot_visual_state(self.gui, document) if method == "run_fem_analysis" else None
        )
        cleanup_visibility_before = (
            {
                obj.Name: bool(obj.ViewObject.Visibility)
                for obj in document.Objects
                if getattr(obj, "ViewObject", None) is not None
            }
            if method == "cleanup_model_tree"
            else None
        )
        property_expression_before: tuple[Any, str, str | None] | None = None
        if (
            method == "set_object_property"
            and params.get("mode") in {"expression", "clear_expression"}
            and isinstance(params.get("object_name"), str)
            and isinstance(params.get("property_name"), str)
        ):
            property_object = document.getObject(params["object_name"])
            if property_object is not None:
                current_expression = next(
                    (
                        str(item[1])
                        for item in getattr(property_object, "ExpressionEngine", [])
                        if isinstance(item, (list, tuple))
                        and len(item) >= 2
                        and str(item[0]) == params["property_name"]
                    ),
                    None,
                )
                property_expression_before = (
                    property_object,
                    params["property_name"],
                    current_expression,
                )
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
                if property_expression_before is not None:
                    expression_object, property_name, expression = property_expression_before
                    live_expression_object = document.getObject(expression_object.Name)
                    if live_expression_object is not None:
                        expression_object = live_expression_object
                        expression_object.setExpression(property_name, expression)
                for obj_name in [
                    obj.Name
                    for obj in reversed(list(document.Objects))
                    if obj.Name not in object_names_before
                ]:
                    if document.getObject(obj_name) is not None:
                        document.removeObject(obj_name)
                for obj_name, (base, sub_elements) in dressup_bases_before.items():
                    dressup = document.getObject(obj_name)
                    if dressup is not None and document.getObject(base.Name) is base:
                        dressup.Base = (base, sub_elements)
                for body_name, tip in body_tips_before.items():
                    body = document.getObject(body_name)
                    if body is not None and tip is not None:
                        body.Tip = tip
                document.recompute()
                if cleanup_visibility_before is not None:
                    for obj in document.Objects:
                        object_view = getattr(obj, "ViewObject", None)
                        if obj.Name in cleanup_visibility_before and object_view is not None:
                            object_view.Visibility = cleanup_visibility_before[obj.Name]
                _restore_visual_state(self.gui, document, fem_visual_state)
                if usage_token is not None:
                    self.tool_loader.rollback_usage(usage_token)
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
        return {
            **result,
            "doc_name": document.Name,
            "state_revision": post_revision,
        }

    def _execute_lifecycle(
        self,
        method: str,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        if method not in _LIFECYCLE_METHODS:
            raise AssertionError(f"Unhandled lifecycle method {method}")
        active_document = self.app.ActiveDocument
        if active_document is not None and is_edit_mode_active(
            self.app,
            active_document,
            self.gui,
        ):
            raise WalterRpcError(
                "BUSY_IN_EDIT_MODE",
                "FreeCAD has an active Task Panel or Sketch edit mode",
                data={
                    "state_revision": self.revisions.revision(active_document),
                },
            )
        use_file_dialog = params.get("use_file_dialog", False)
        if method == "create_document" and use_file_dialog:
            return {
                "status": "error",
                "error_code": "GUI_DIALOG_UNAVAILABLE",
                "created": False,
            }
        with capture_console(self.app) as console:
            if method == "create_document":
                result = create_document(
                    self.app,
                    params,
                    self.revisions.revision,
                )
            elif method == "open_document":
                result = open_document(self.app, params, self.revisions.revision)
            else:
                result = activate_document(self.app, params, self.revisions.revision)
            result["console"] = console.entries
        if self.gui is not None:
            self.gui.updateGui()
        return result

    def _begin_create_document_dialog(self, call: QueuedCall) -> bool:
        if not bool(getattr(self.app, "GuiUp", False)) or self.gui is None:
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
            lambda file_path: self._complete_create_document_dialog(
                token,
                file_path,
            )
        )
        dialog.rejected.connect(
            lambda: self._cancel_create_document_dialog(token)
        )
        pending = PendingCreateDialog(
            call=call,
            dialog=dialog,
            deadline_ms=self._now_ms() + _CREATE_DOCUMENT_DIALOG_TIMEOUT_MS,
        )
        self._pending_create_dialogs[token] = pending
        self.agent_status.set("proposing", "Waiting for FreeCAD document path")
        dialog.open()
        return True

    def _complete_create_document_dialog(self, token: int, file_path: Any) -> None:
        pending = self._pending_create_dialogs.get(token)
        if pending is None:
            return
        self._finish_create_dialog(pending.call, pending.dialog)
        params = dict(pending.call.params)
        params["use_file_dialog"] = False
        params["file_path"] = file_path
        try:
            result = self.execute("create_document", params)
            pending.call.future.set_result(result)
            if pending.call.request_id is not None:
                self._journal_update(
                    pending.call.request_id,
                    status="committed",
                    state_revision=result.get("state_revision"),
                )
        except BaseException as exc:
            pending.call.future.set_exception(exc)
            if pending.call.request_id is not None:
                self._journal_update(
                    pending.call.request_id,
                    status="aborted",
                    error_code=getattr(exc, "error_code", "INTERNAL_ERROR"),
                )
        finally:
            self._clear_active_request(pending.call)

    def _cancel_create_document_dialog(self, token: int) -> None:
        pending = self._pending_create_dialogs.get(token)
        if pending is None:
            return
        self._finish_create_dialog(pending.call, pending.dialog)
        result = {
            "status": "cancelled_by_user",
            "created": False,
        }
        pending.call.future.set_result(result)
        if pending.call.request_id is not None:
            self._journal_update(
                pending.call.request_id,
                status="committed",
                outcome="cancelled_by_user",
                state_revision=0,
            )
        self._clear_active_request(pending.call)
        self.agent_status.idle()

    def _poll_create_document_dialogs(self) -> int:
        completed = 0
        now = self._now_ms()
        for _token, pending in list(self._pending_create_dialogs.items()):
            if now < pending.deadline_ms:
                continue
            self._finish_create_dialog(pending.call, pending.dialog)
            pending.call.future.set_exception(
                WalterRpcError(
                    "TIMEOUT_EXCEEDED",
                    "Timed out waiting for the FreeCAD Save File dialog",
                    data={"timeout_ms": _CREATE_DOCUMENT_DIALOG_TIMEOUT_MS},
                )
            )
            if pending.call.request_id is not None:
                self._journal_update(
                    pending.call.request_id,
                    status="aborted",
                    error_code="TIMEOUT_EXCEEDED",
                )
            self._clear_active_request(pending.call)
            self.agent_status.idle()
            completed += 1
        return completed

    def _finish_create_dialog(self, call: QueuedCall, dialog: Any) -> None:
        self._pending_create_dialogs.pop(id(call), None)
        close = getattr(dialog, "close", None)
        if callable(close):
            close()
        delete_later = getattr(dialog, "deleteLater", None)
        if callable(delete_later):
            delete_later()

    def _gui_document(self, doc_name: str | None) -> Any | None:
        direct = getattr(self.gui, "ActiveDocument", None)
        if direct is not None:
            return direct
        if self.gui is None or not doc_name:
            return None
        get_document = getattr(self.gui, "getDocument", None)
        if not callable(get_document):
            return None
        try:
            return get_document(doc_name)
        except Exception:
            return None

    def _execute_external(
        self,
        method: str,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        document = resolve_document(self.app, params.get("doc_name"))
        if method == "export_gcode":
            return export_gcode(document, params)
        if method == "export_robotics_model":
            return export_robotics_model(
                document,
                self.revisions.revision(document),
                params,
            )
        if method == "slice_for_3d_printing":
            return slice_for_3d_printing(
                self.app,
                document,
                self.revisions.revision(document),
                params,
            )
        if method == "export_techdraw_pdf":
            return export_techdraw_pdf(
                self.app,
                document,
                self.revisions.revision(document),
                params,
                gui=self.gui,
            )
        if method == "export_manufacturing":
            return export_manufacturing(
                self.app,
                document,
                self.revisions.revision(document),
                params,
            )
        if method == "export_semantic_snapshot":
            return export_semantic_snapshot(
                document,
                self.revisions.revision(document),
                params,
            )
        if method == "capture_viewport_asset":
            self._require_gui()
            return capture_viewport(
                self.gui,
                doc_name=params.get("doc_name"),
                views=params.get("views"),
                display_mode=params.get("display_mode", "rendered"),
                clip_plane=params.get("clip_plane"),
                resolution=params.get("resolution"),
                output_dir=params.get("output_dir"),
                overwrite=params.get("overwrite", False),
                frame_object_name=params.get("frame_object_name"),
            )
        raise AssertionError(f"Unhandled external side-effect method {method}")

    def _mutate(self, method: str, params: dict[str, Any], document: Any) -> dict[str, Any]:
        if method in _MODELING_WRITE_METHODS:
            if method == "attach_reference_image":
                return attach_reference_image(document, self.app, params)
            return execute_modeling(method, params, document)
        if method == "create_cam_job":
            return create_cam_job(document, params)
        if method == "add_cam_toolbit":
            return add_cam_toolbit(document, params)
        if method == "add_cam_operation":
            return add_cam_operation(document, params)
        if method in WORKBENCH_WRITE_METHODS:
            return execute_workbench(method, params, document)
        if method == "execute_freecad_python":
            return execute_python(
                document=document,
                params=params,
            )
        if method == "cleanup_model_tree":
            return cleanup_model_tree(document, params)
        if method == "save_document_as":
            return save_document_as(document, params)
        if method == "run_fem_analysis":
            return run_fem_analysis(
                self.app,
                document,
                self.revisions.revision(document),
                params,
                gui=self.gui,
            )
        if method == "create_techdraw_page":
            return create_techdraw_page(
                self.app,
                document,
                params,
            )
        if method == "run_reusable_tool":
            tool_id = _object_name(params, "tool_id", "")
            tool_params = params.get("params")
            if not isinstance(tool_params, dict):
                raise WalterRpcError("INVALID_REQUEST", "params must be an object")
            freecad_version = ".".join(str(part) for part in self.app.Version()[:3])
            result, usage_token = self.tool_loader.run(
                document=document,
                tool_id=tool_id,
                params=tool_params,
                freecad_version=freecad_version,
            )
            return {**result, "_walter_usage_token": usage_token}
        if method == "create_box":
            return self._create_box(params, document)
        if method == "resize_box":
            return self._resize_box(params, document)
        raise AssertionError(f"Unhandled write method {method}")

    @staticmethod
    def _create_box(params: dict[str, Any], document: Any) -> dict[str, Any]:
        body_name = _object_name(params, "body_name", "Body")
        box_name = _object_name(params, "object_name", "Box")
        length = _number(params, "length", 10.0)
        width = _number(params, "width", 10.0)
        height = _number(params, "height", 10.0)
        body = document.getObject(body_name)
        if body is None:
            body = document.addObject("PartDesign::Body", body_name)
        if body.TypeId != "PartDesign::Body":
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Object {body_name!r} is not a PartDesign Body",
                data={"object_type": body.TypeId},
            )
        if document.getObject(box_name) is not None:
            raise WalterRpcError("INVALID_REQUEST", f"Object {box_name!r} already exists")
        box = body.newObject("PartDesign::AdditiveBox", box_name)
        box.Label = str(params.get("label", "WALTER Box"))
        box.Length = length
        box.Width = width
        box.Height = height
        body.Tip = box
        return {
            "body": {"Name": body.Name, "Label": body.Label, "TypeId": body.TypeId},
            "object": {"Name": box.Name, "Label": box.Label, "TypeId": box.TypeId},
        }

    @staticmethod
    def _resize_box(params: dict[str, Any], document: Any) -> dict[str, Any]:
        object_name = _object_name(params, "object_name", "")
        box = document.getObject(object_name)
        if box is None:
            raise WalterRpcError("INVALID_REQUEST", f"Object {object_name!r} was not found")
        if box.TypeId != "PartDesign::AdditiveBox":
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Object {object_name!r} is not a PartDesign AdditiveBox",
                data={"object_type": box.TypeId},
            )
        current_length = getattr(box.Length, "Value", box.Length)
        current_width = getattr(box.Width, "Value", box.Width)
        current_height = getattr(box.Height, "Value", box.Height)
        box.Length = _number(params, "length", float(current_length))
        box.Width = _number(params, "width", float(current_width))
        box.Height = _number(params, "height", float(current_height))
        result_length = getattr(box.Length, "Value", box.Length)
        result_width = getattr(box.Width, "Value", box.Width)
        result_height = getattr(box.Height, "Value", box.Height)
        return {
            "object": {
                "Name": box.Name,
                "Label": box.Label,
                "TypeId": box.TypeId,
                "length": float(result_length),
                "width": float(result_width),
                "height": float(result_height),
            }
        }
