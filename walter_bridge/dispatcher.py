"""QTimer queue and atomic FreeCAD execution for all bridge methods."""

from __future__ import annotations

from concurrent.futures import Future
from dataclasses import dataclass
from queue import Empty, Queue
from threading import get_ident
from typing import Any

from walter_bridge import __version__
from walter_bridge.analysis import audit_geometry
from walter_bridge.dfm import audit_dfm
from walter_bridge.drawing import create_techdraw_page
from walter_bridge.execution import execute_python
from walter_bridge.exporter import export_manufacturing
from walter_bridge.fem import (
    _restore_visual_state,
    _snapshot_visual_state,
    get_fem_capabilities,
    run_fem_analysis,
)
from walter_bridge.inspector import get_selection, inspect_document, resolve_document
from walter_bridge.modeling import execute_modeling
from walter_bridge.observer import RevisionObserver, capture_console
from walter_bridge.protocol import WalterRpcError
from walter_bridge.snapshot import export_semantic_snapshot
from walter_bridge.viewport import capture_viewport
from walter_bridge.workbenches import (
    WORKBENCH_WRITE_METHODS,
    execute_workbench,
    get_workbench_capabilities,
)
from walter_tools.loader import ToolLoader, UsageToken

_TIMER_INTERVAL_MS = 25
_READ_METHODS = {
    "walter.hello",
    "inspect_document",
    "get_selection",
    "capture_viewport",
    "audit_geometry",
    "audit_dfm",
    "export_manufacturing",
    "export_semantic_snapshot",
    "get_workbench_capabilities",
    "get_fem_capabilities",
    "search_reusable_tools",
}
_MODELING_WRITE_METHODS = {
    "create_body",
    "create_varset",
    "set_parameter",
    "create_sketch",
    "add_sketch_geometry_and_constraints",
    "add_datum_plane",
    "add_pad",
    "add_pocket",
    "add_revolution",
    "add_pattern",
    "add_dressup",
    "add_countersunk_hole_pattern",
}
_WRITE_METHODS = {
    "create_box",
    "resize_box",
    "execute_freecad_python",
    "run_fem_analysis",
    "create_techdraw_page",
    "run_reusable_tool",
} | _MODELING_WRITE_METHODS | set(WORKBENCH_WRITE_METHODS)


@dataclass(slots=True)
class QueuedCall:
    method: str
    params: dict[str, Any]
    future: Future[dict[str, Any]]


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
    ) -> None:
        self.app = app
        self.gui = gui
        self.revisions = RevisionObserver()
        self.tool_loader = tool_loader or ToolLoader()
        self._queue: Queue[QueuedCall] = Queue()
        self._timer: Any | None = None
        self._main_thread_id: int | None = None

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
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        self._main_thread_id = None
        self.revisions.detach(self.app)

    def submit(self, method: str, params: dict[str, Any]) -> Future[dict[str, Any]]:
        future: Future[dict[str, Any]] = Future()
        self._queue.put(QueuedCall(method, params, future))
        return future

    def drain(self, limit: int = 256) -> int:
        """Drain queued calls. Connected only to QTimer in production."""
        if self._main_thread_id is not None and get_ident() != self._main_thread_id:
            raise RuntimeError("QTimer dispatcher was invoked outside FreeCAD's main thread")
        processed = 0
        for _ in range(limit):
            try:
                call = self._queue.get_nowait()
            except Empty:
                break
            try:
                call.future.set_result(self.execute(call.method, call.params))
            except BaseException as exc:
                call.future.set_exception(exc)
            finally:
                self._queue.task_done()
                processed += 1
        return processed

    def execute(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        """Execute a validated call on the Qt main thread."""
        if method in _WRITE_METHODS:
            return self._execute_write(method, params)
        if method == "walter.hello":
            document = self.app.ActiveDocument
            return {
                "protocol_version": "1",
                "bridge_version": __version__,
                "freecad_version": list(self.app.Version()),
                "process_id": __import__("os").getpid(),
                "supported_methods": sorted(_READ_METHODS | _WRITE_METHODS),
                "active_documents": sorted(self.app.listDocuments()),
                "active_document": document.Name if document is not None else None,
                "state_revision": self.revisions.revision(document) if document else 0,
            }
        if method == "get_workbench_capabilities":
            return get_workbench_capabilities()
        if method == "get_fem_capabilities":
            return get_fem_capabilities()
        if method == "search_reusable_tools":
            return self.tool_loader.search(
                query=params.get("query", ""),
                category=params.get("category"),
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
        if method == "inspect_document":
            return inspect_document(
                self.app,
                self.revisions.revision(document),
                doc_name=params.get("doc_name"),
                depth=params.get("depth", 2),
                object_filter=params.get("filter"),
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
            )
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Unsupported bridge method {method!r}",
            jsonrpc_code=-32601,
        )

    def _require_gui(self) -> Any:
        if self.gui is None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "This method requires a running FreeCAD GUI",
            )
        return self.gui

    def _execute_write(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        document = resolve_document(self.app, params.get("doc_name"))
        if self.gui is not None:
            active_gui_document = self.gui.ActiveDocument
            if active_gui_document is not None:
                editor = active_gui_document.getInEdit()
                if editor is not None:
                    raise WalterRpcError(
                        "BUSY_IN_EDIT_MODE",
                        "FreeCAD has an active Task Panel or Sketch edit mode",
                        data={"state_revision": self.revisions.revision(document)},
                    )
        self.revisions.check(document, params.get("expected_revision"))
        action = {
            "create_box": "Create native box",
            "resize_box": "Resize native box",
            "create_body": "Create native body",
            "create_varset": "Create parameter set",
            "set_parameter": "Set parameter",
            "create_sketch": "Create native sketch",
            "add_sketch_geometry_and_constraints": "Constrain native sketch",
            "add_datum_plane": "Create native datum plane",
            "add_pad": "Create native pad",
            "add_pocket": "Create native pocket",
            "add_revolution": "Create native revolution",
            "add_pattern": "Create native pattern",
            "add_dressup": "Create native dress-up",
            "add_countersunk_hole_pattern": "Create native countersunk hole pattern",
            "create_assembly": "Create native assembly",
            "add_assembly_component": "Add native assembly component link",
            "add_assembly_joint": "Create native assembly joint",
            "add_sheetmetal_base_wall": "Create native SheetMetal base wall",
            "add_sheetmetal_bend": "Create native SheetMetal bend",
            "unfold_sheetmetal": "Unfold native SheetMetal model",
            "execute_freecad_python": "Execute controlled Python",
            "run_fem_analysis": "Run native FEM analysis",
            "create_techdraw_page": "Create native TechDraw page",
            "run_reusable_tool": "Run reusable FreeCAD tool",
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
            _snapshot_visual_state(self.gui, document)
            if method == "run_fem_analysis"
            else None
        )
        usage_token: UsageToken | None = None
        with self.revisions.managed_write(document), capture_console(self.app) as console:
            document.openTransaction(f"WALTER: {action}")
            try:
                result = self._mutate(method, params, document)
                usage_token = result.pop("_walter_usage_token", None)
                document.recompute()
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
                _restore_visual_state(self.gui, document, fem_visual_state)
                if usage_token is not None:
                    self.tool_loader.rollback_usage(usage_token)
                raise
        if self.gui is not None:
            self.gui.updateGui()
        _restore_visual_state(self.gui, document, fem_visual_state)
        return {
            **result,
            "doc_name": document.Name,
            "state_revision": self.revisions.revision(document),
        }

    def _mutate(self, method: str, params: dict[str, Any], document: Any) -> dict[str, Any]:
        if method in _MODELING_WRITE_METHODS:
            return execute_modeling(method, params, document)
        if method in WORKBENCH_WRITE_METHODS:
            return execute_workbench(method, params, document)
        if method == "execute_freecad_python":
            return execute_python(
                document=document,
                params=params,
            )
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
