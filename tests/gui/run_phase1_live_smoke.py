"""Live FreeCAD GUI smoke test for the Sprint 1 bridge."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT)]

import FreeCAD as App  # noqa: E402
import FreeCADGui as Gui  # noqa: E402
import Part  # noqa: E402, F401
import Sketcher  # noqa: E402, F401
from PySide import QtCore, QtWidgets  # noqa: E402

from walter_bridge.dispatcher import BridgeDispatcher  # noqa: E402
from walter_bridge.server import WalterBridgeServer  # noqa: E402
from walter_mcp.client import WalterClient, WalterClientError  # noqa: E402

if not hasattr(Gui, "updateGui"):
    def _update_gui() -> None:
        document = App.ActiveDocument
        if document is not None:
            document.recompute()
    Gui.updateGui = _update_gui

DOCUMENT_NAME = "WalterPhase1LiveSmoke"
ACTIVE_DISPATCHER = None


def wait_for_gui_document(document: Any, timeout: float = 5.0) -> Any:
    deadline = time.monotonic() + timeout
    application = QtCore.QCoreApplication.instance()
    while time.monotonic() < deadline:
        gui_document = Gui.getDocument(document.Name)
        if gui_document is not None and getattr(gui_document, "ActiveView", None) is not None:
            return gui_document
        if application is not None:
            application.processEvents()
        Gui.updateGui()
        time.sleep(0.01)
    raise AssertionError(
        f"FreeCADGui document for {document.Name!r} did not become active"
    )


def pump_until(thread: threading.Thread, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    application = QtCore.QCoreApplication.instance()
    while thread.is_alive() and time.monotonic() < deadline:
        if application is not None:
            application.processEvents()
        if ACTIVE_DISPATCHER is not None:
            ACTIVE_DISPATCHER.drain()
        Gui.updateGui()
        time.sleep(0.001)
    if thread.is_alive():
        raise TimeoutError(f"GUI-thread pump exceeded {timeout:g} seconds")
    thread.join()


def rpc(
    client: WalterClient,
    method: str,
    params: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], float]:
    result: list[dict[str, Any]] = []
    errors: list[BaseException] = []
    started = time.perf_counter()

    def request() -> None:
        try:
            result.append(client.call(method, params or {}))
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=request, name="walter-smoke-client", daemon=True)
    thread.start()
    pump_until(thread)
    elapsed = time.perf_counter() - started
    if errors:
        raise errors[0]
    return result[0], elapsed


def current_revision(client: WalterClient, doc_name: str) -> int:
    result, _elapsed = rpc(client, "inspect_document", {"doc_name": doc_name})
    return int(result["state_revision"])


def verify_busy_edit_mode(
    client: WalterClient,
    document: Any,
    object_name: str,
) -> int:
    sketch = document.addObject("Sketcher::SketchObject", "BusyEditSketch")
    document.recompute()
    Gui.ActiveDocument.setEdit(sketch.Name)
    try:
        revision = current_revision(client, document.Name)
        try:
            rpc(
                client,
                "resize_box",
                {
                    "doc_name": document.Name,
                    "expected_revision": revision,
                    "object_name": object_name,
                    "length": 99.0,
                },
            )
        except WalterClientError as exc:
            if exc.error_code != "BUSY_IN_EDIT_MODE":
                raise AssertionError(f"Expected BUSY_IN_EDIT_MODE, got {exc.error_code}") from exc
        else:
            raise AssertionError("Write succeeded while a Sketch edit mode was active")
        if Gui.ActiveDocument.getInEdit() is None:
            raise AssertionError("WALTER closed the engineer's active edit mode")
    finally:
        Gui.ActiveDocument.resetEdit()
    return current_revision(client, document.Name)


def verify_passive_assembly_edit_mode(
    client: WalterClient,
    document: Any,
    object_name: str,
) -> int:
    assembly = document.addObject("Assembly::AssemblyObject", "PassiveAssembly")
    document.recompute()
    Gui.ActiveDocument.setEdit(assembly.Name)
    try:
        inspection, _elapsed = rpc(
            client,
            "inspect_document",
            {"doc_name": document.Name},
        )
        if inspection["in_edit_mode"]:
            raise AssertionError("Passive Assembly edit mode was reported as modal")
        revision = int(inspection["state_revision"])
        rpc(
            client,
            "resize_box",
            {
                "doc_name": document.Name,
                "expected_revision": revision,
                "object_name": object_name,
                "length": 88.0,
            },
        )
    finally:
        Gui.ActiveDocument.resetEdit()
    return current_revision(client, document.Name)


def create_cylinder_and_select_face(document: Any) -> tuple[str, float]:
    cylinder = document.Body.newObject("PartDesign::AdditiveCylinder", "SelectionCylinder")
    cylinder.Radius = 5.0
    cylinder.Height = 12.0
    cylinder.Placement.Base.z = 9.0
    document.recompute()
    if not cylinder.Shape.isValid():
        raise AssertionError("Native selection cylinder is invalid")
    for index, face in enumerate(cylinder.Shape.Faces, start=1):
        surface = getattr(face, "Surface", None)
        if surface is not None and hasattr(surface, "Radius"):
            subelement = f"Face{index}"
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(document.Name, cylinder.Name, subelement)
            return subelement, float(surface.Radius)
    raise AssertionError("No cylindrical face was found on the native AdditiveCylinder")


def run_smoke() -> None:
    global ACTIVE_DISPATCHER
    report: dict[str, Any] = {
        "mutations": 50,
        "checks": {},
    }
    dispatcher = BridgeDispatcher(App, Gui)
    ACTIVE_DISPATCHER = dispatcher
    bridge = WalterBridgeServer(dispatcher, port=0)
    client: WalterClient | None = None
    exit_code = 0
    document = None
    try:
        if DOCUMENT_NAME in App.listDocuments():
            App.closeDocument(DOCUMENT_NAME)
        document = App.newDocument(DOCUMENT_NAME)
        wait_for_gui_document(document)
        bridge.start()
        client = WalterClient(
            port=bridge.bound_port,
            auth_token=bridge.auth_token,
        )

        created, _elapsed = rpc(
            client,
            "create_box",
            {
                "doc_name": document.Name,
                "expected_revision": 0,
                "body_name": "Body",
                "object_name": "Box",
                "length": 20.0,
                "width": 10.0,
                "height": 10.0,
                "label": "Phase 1 Smoke Box",
            },
        )
        if document.Box.TypeId != "PartDesign::AdditiveBox":
            raise AssertionError("Bridge did not create native PartDesign geometry")

        object_names_before_undo = sorted(obj.Name for obj in document.Objects)
        document.undo()
        Gui.updateGui()
        if document.getObject("Box") is not None or document.getObject("Body") is not None:
            raise AssertionError("Single Std_Undo did not roll back the complete AI transaction")
        document.redo()
        Gui.updateGui()
        if sorted(obj.Name for obj in document.Objects) != object_names_before_undo:
            raise AssertionError("Std_Redo did not restore the complete AI transaction")
        report["checks"]["single_step_undo_redo"] = True

        revision = current_revision(client, document.Name)
        latencies = []
        for index in range(50):
            resized, elapsed = rpc(
                client,
                "resize_box",
                {
                    "doc_name": document.Name,
                    "expected_revision": revision,
                    "object_name": "Box",
                    "length": 20.0 + index + 1.0,
                },
            )
            revision = int(resized["state_revision"])
            latencies.append(elapsed)
            if not 20.0 < document.Box.Length.Value < 71.0:
                raise AssertionError("Rapid mutation did not reach the live document")
        if max(latencies) >= 0.5:
            raise AssertionError(
                f"Standard mutation latency exceeded 500 ms: {max(latencies):.3f} s"
            )
        report["checks"]["rapid_mutations"] = {
            "count": 50,
            "max_latency_ms": round(max(latencies) * 1000, 2),
        }

        revision = verify_passive_assembly_edit_mode(client, document, "Box")
        report["checks"]["passive_assembly_edit_mode"] = True

        revision = verify_busy_edit_mode(client, document, "Box")
        report["checks"]["busy_in_edit_mode"] = True

        subelement, expected_radius = create_cylinder_and_select_face(document)
        Gui.updateGui()
        selection, _elapsed = rpc(client, "get_selection", {"doc_name": document.Name})
        selected = selection["selection"][0]
        if selected["Name"] != "SelectionCylinder" or selected["SubElement"] != subelement:
            raise AssertionError("Selection provenance did not preserve native object identity")
        if abs(float(selected["geometry"]["radius"]) - expected_radius) > 1e-4:
            raise AssertionError("Selection cylindrical radius is outside the 1e-4 mm tolerance")
        report["checks"]["selection_provenance"] = selected

        view = Gui.ActiveDocument.ActiveView
        animation_enabled = bool(view.isAnimationEnabled())
        view.stopAnimating()
        view.setAnimationEnabled(False)
        view.viewAxonometric()
        view.fitAll()
        Gui.updateGui()
        application = QtCore.QCoreApplication.instance()
        if application is not None:
            for _index in range(3):
                view.redraw()
                application.processEvents()
                time.sleep(0.01)
        camera_before = view.getCamera()
        revision_before_capture = current_revision(client, document.Name)
        object_names_before_capture = sorted(obj.Name for obj in document.Objects)
        unclipped, _elapsed = rpc(
            client,
            "capture_viewport",
            {
                "doc_name": document.Name,
                "views": ["front"],
                "display_mode": "rendered",
                "resolution": [320, 240],
            },
        )
        sectioned, section_elapsed = rpc(
            client,
            "capture_viewport",
            {
                "doc_name": document.Name,
                "views": ["front"],
                "display_mode": "rendered",
                "clip_plane": {
                    "point": [document.Box.Length.Value / 2.0, 0.0, 0.0],
                    "normal": [1.0, 0.0, 0.0],
                },
                "resolution": [320, 240],
            },
        )
        if view.hasClippingPlane():
            raise AssertionError("capture_viewport left its temporary clipping plane active")
        camera_after_section = view.getCamera()
        if camera_after_section != camera_before:
            raise AssertionError(
                "section capture did not restore the exact camera\n"
                f"before={camera_before!r}\nafter={camera_after_section!r}"
            )
        if (
            unclipped["images"][0]["sha256"]
            == sectioned["images"][0]["sha256"]
        ):
            raise AssertionError("section capture did not change the rendered image")
        if sectioned["clip_plane"]["normal"] != [1.0, 0.0, 0.0]:
            raise AssertionError("section capture did not return normalized clip metadata")
        if current_revision(client, document.Name) != revision_before_capture:
            raise AssertionError("section capture changed state_revision")
        if sorted(obj.Name for obj in document.Objects) != object_names_before_capture:
            raise AssertionError("section capture changed the document DAG")

        existing_plane = App.Placement(
            App.Vector(0.0, 0.0, 0.0),
            App.Rotation(App.Vector(0.0, 0.0, 1.0), App.Vector(0.0, 1.0, 0.0)),
        )
        view.toggleClippingPlane(1, False, True, existing_plane)
        try:
            if not view.hasClippingPlane():
                raise AssertionError("Failed to establish the engineer's active clip plane")
            camera_with_engineer_clip = view.getCamera()
            try:
                rpc(
                    client,
                    "capture_viewport",
                    {
                        "doc_name": document.Name,
                        "clip_plane": {
                            "point": [0.0, 0.0, 0.0],
                            "normal": [1.0, 0.0, 0.0],
                        },
                    },
                )
            except WalterClientError as exc:
                if exc.error_code != "INVALID_REQUEST":
                    raise AssertionError(
                        f"Expected INVALID_REQUEST, got {exc.error_code}"
                    ) from exc
            else:
                raise AssertionError(
                    "capture_viewport replaced an engineer-owned active clip plane"
                )
            if not view.hasClippingPlane():
                raise AssertionError("capture_viewport disabled the engineer's active clip plane")
            if view.getCamera() != camera_with_engineer_clip:
                raise AssertionError("active-plane rejection changed the camera")
        finally:
            view.toggleClippingPlane(0, False, True)
            view.redraw()

        captured, capture_elapsed = rpc(
            client,
            "capture_viewport",
            {
                "doc_name": document.Name,
                "views": ["iso", "front", "top", "right"],
                "display_mode": "wireframe",
                "resolution": [320, 240],
            },
        )
        camera_after = view.getCamera()
        if camera_after != camera_before:
            raise AssertionError("capture_viewport did not restore the exact camera")
        if len(captured["images"]) != 4:
            raise AssertionError("capture_viewport did not return four standard views")
        if view.isAnimationEnabled():
            raise AssertionError("capture_viewport did not restore animation state")
        view.setAnimationEnabled(animation_enabled)
        if capture_elapsed >= 1.5:
            raise AssertionError(
                f"Four-view capture exceeded 1.5 s: {capture_elapsed:.3f} s"
            )
        report["checks"]["camera_restore"] = {
            "views": 4,
            "capture_ms": round(capture_elapsed * 1000, 2),
        }
        report["checks"]["section_capture_restore"] = {
            "capture_ms": round(section_elapsed * 1000, 2),
            "clip_plane": sectioned["clip_plane"],
            "active_plane_preserved": True,
        }

        qa_section, qa_section_elapsed = rpc(
            client,
            "capture_viewport",
            {
                "doc_name": document.Name,
                "preset": "qa_assembly_section",
                "display_mode": "rendered",
                "resolution": [320, 240],
            },
        )
        if view.hasClippingPlane():
            raise AssertionError(
                "qa_assembly_section left a temporary clipping plane active"
            )
        if view.getCamera() != camera_before:
            raise AssertionError(
                "qa_assembly_section did not restore the exact camera"
            )
        qa_labels = [img["view"] for img in qa_section["images"]]
        if qa_labels != ["iso", "section_x", "section_y"]:
            raise AssertionError(
                f"Expected qa_assembly_section views [iso, section_x, section_y], got {qa_labels}"
            )
        if qa_section["images"][0]["sha256"] == qa_section["images"][1]["sha256"]:
            raise AssertionError(
                "qa_assembly_section section_x did not differ from iso image"
            )
        if current_revision(client, document.Name) != revision_before_capture:
            raise AssertionError("qa_assembly_section changed state_revision")
        if sorted(obj.Name for obj in document.Objects) != object_names_before_capture:
            raise AssertionError("qa_assembly_section changed the document DAG")
        report["checks"]["qa_assembly_section_restore"] = {
            "capture_ms": round(qa_section_elapsed * 1000, 2),
            "section_center": qa_section.get("section_center"),
            "views": qa_labels,
        }
        report["state_revision"] = current_revision(client, document.Name)
    except BaseException as exc:
        exit_code = 1
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["traceback"] = traceback.format_exc()
    finally:
        if client is not None:
            client.close()
        bridge.stop()
        if document is not None and document.Name in App.listDocuments():
            App.closeDocument(document.Name)
    print(json.dumps(report, indent=2, sort_keys=True), flush=True)
    application = QtWidgets.QApplication.instance()
    if application is not None:
        application.exit(exit_code)
    main_window = Gui.getMainWindow()
    if main_window is not None:
        main_window.close()
    QtCore.QTimer.singleShot(100, lambda: os._exit(exit_code))


QtCore.QTimer.singleShot(0, run_smoke)
