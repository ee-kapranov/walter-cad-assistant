"""Live FreeCAD GUI smoke test for Sprint 2A native modeling."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT)]

import FreeCAD as App  # noqa: E402
import FreeCADGui as Gui  # noqa: E402
from PySide import QtCore, QtWidgets  # noqa: E402

from walter_bridge.dispatcher import BridgeDispatcher  # noqa: E402
from walter_bridge.server import WalterBridgeServer  # noqa: E402
from walter_mcp.client import WalterClient, WalterClientError  # noqa: E402

DOCUMENT_NAME = "WalterPhase2ModelingSmoke"


def pump_until(thread: threading.Thread, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    application = QtCore.QCoreApplication.instance()
    while thread.is_alive() and time.monotonic() < deadline:
        if application is not None:
            application.processEvents()
        Gui.updateGui()
        time.sleep(0.001)
    thread.join(timeout=0.1)
    if thread.is_alive():
        raise TimeoutError(f"GUI-thread pump exceeded {timeout:g} seconds")


def rpc(client: WalterClient, method: str, params: dict[str, Any]) -> dict[str, Any]:
    result: list[dict[str, Any]] = []
    errors: list[BaseException] = []

    def request() -> None:
        try:
            result.append(client.call(method, params))
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=request, name="walter-modeling-client", daemon=True)
    thread.start()
    pump_until(thread)
    if errors:
        raise errors[0]
    return result[0]


def rectangle_geometry() -> list[dict[str, Any]]:
    return [
        {"type": "line", "start": [0, 0], "end": [20, 0]},
        {"type": "line", "start": [20, 0], "end": [20, 10]},
        {"type": "line", "start": [20, 10], "end": [0, 10]},
        {"type": "line", "start": [0, 10], "end": [0, 0]},
    ]


def rectangle_constraints() -> list[dict[str, Any]]:
    return [
        {
            "type": "coincident",
            "first_geometry": 0,
            "first_position": 2,
            "second_geometry": 1,
            "second_position": 1,
        },
        {
            "type": "coincident",
            "first_geometry": 1,
            "first_position": 2,
            "second_geometry": 2,
            "second_position": 1,
        },
        {
            "type": "coincident",
            "first_geometry": 2,
            "first_position": 2,
            "second_geometry": 3,
            "second_position": 1,
        },
        {
            "type": "coincident",
            "first_geometry": 3,
            "first_position": 2,
            "second_geometry": 0,
            "second_position": 1,
        },
        {"type": "horizontal", "geometry": 0},
        {"type": "horizontal", "geometry": 2},
        {"type": "vertical", "geometry": 1},
        {"type": "vertical", "geometry": 3},
        {"type": "distance_x", "geometry": 0, "position": 1, "value": 0},
        {"type": "distance_y", "geometry": 0, "position": 1, "value": 0},
        {
            "type": "length",
            "geometry": 0,
            "value": 20,
            "name": "Width",
            "expression": "Parameters.Width",
        },
        {
            "type": "length",
            "geometry": 1,
            "value": 10,
            "name": "Height",
            "expression": "Parameters.Height",
        },
    ]


def write(
    client: WalterClient,
    revision: int,
    method: str,
    params: dict[str, Any],
) -> tuple[dict[str, Any], int]:
    result = rpc(
        client,
        method,
        {
            "doc_name": DOCUMENT_NAME,
            "expected_revision": revision,
            **params,
        },
    )
    return result, int(result["state_revision"])


def select_top_face(document: Any) -> str:
    for index, face in enumerate(document.BasePad.Shape.Faces, start=1):
        center = face.CenterOfMass
        if abs(float(center.z) - 5.0) < 1e-7 and abs(float(face.Area) - 200.0) < 1e-7:
            name = f"Face{index}"
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(document.Name, "BasePad", name)
            return name
    raise AssertionError("No top face found on BasePad")


def run_smoke() -> None:
    report: dict[str, Any] = {"checks": {}}
    exit_code = 0
    dispatcher = BridgeDispatcher(App, Gui)
    bridge = WalterBridgeServer(dispatcher, port=0)
    client: WalterClient | None = None
    document = None
    try:
        if DOCUMENT_NAME in App.listDocuments():
            App.closeDocument(DOCUMENT_NAME)
        document = App.newDocument(DOCUMENT_NAME)
        Gui.updateGui()
        bridge.start()
        client = WalterClient(port=bridge.bound_port)
        revision = 0

        _result, revision = write(
            client, revision, "create_body", {"body_name": "Body", "label": "Bracket Body"}
        )
        _result, revision = write(
            client,
            revision,
            "create_varset",
            {
                "varset_name": "Parameters",
                "parameters": [
                    {"name": "Width", "type": "length", "value": 20},
                    {"name": "Height", "type": "length", "value": 10},
                    {"name": "Depth", "type": "length", "value": 5},
                    {"name": "HoleRadius", "type": "length", "value": 2},
                ],
            },
        )
        _result, revision = write(
            client,
            revision,
            "create_sketch",
            {
                "body_name": "Body",
                "object_name": "BaseSketch",
                "support_name": "XY_Plane",
            },
        )
        sketch, revision = write(
            client,
            revision,
            "add_sketch_geometry_and_constraints",
            {
                "object_name": "BaseSketch",
                "geometry": rectangle_geometry(),
                "constraints": rectangle_constraints(),
            },
        )
        if not sketch["sketch"]["fully_constrained"]:
            raise AssertionError("Base sketch is not fully constrained")
        _result, revision = write(
            client,
            revision,
            "add_pad",
            {
                "body_name": "Body",
                "sketch_name": "BaseSketch",
                "object_name": "BasePad",
                "length_expression": "Parameters.Depth",
            },
        )

        selected_face = select_top_face(document)
        selection = rpc(client, "get_selection", {"doc_name": document.Name})
        selected = selection["selection"][0]
        if selected["Name"] != "BasePad" or selected["SubElement"] != selected_face:
            raise AssertionError("Native face selection did not preserve provenance")

        document.Parameters.Depth = 7.0
        document.recompute()
        Gui.updateGui()
        try:
            write(
                client,
                revision,
                "add_datum_plane",
                {
                    "body_name": "Body",
                    "object_name": "HolePlane",
                    "support_name": "XY_Plane",
                    "offset_expression": "Parameters.Depth",
                },
            )
        except WalterClientError as exc:
            if exc.error_code != "REVISION_MISMATCH":
                raise AssertionError(f"Expected REVISION_MISMATCH, got {exc.error_code}") from exc
        else:
            raise AssertionError("Stale write succeeded after the engineer changed the model")
        inspection = rpc(client, "inspect_document", {"doc_name": document.Name, "depth": 2})
        revision = int(inspection["state_revision"])
        report["checks"]["human_parameter_preserved"] = (
            document.Parameters.Depth.Value == 7.0
            and document.BasePad.Shape.BoundBox.ZLength == 7.0
        )

        _result, revision = write(
            client,
            revision,
            "add_datum_plane",
            {
                "body_name": "Body",
                "object_name": "HolePlane",
                "support_name": "BasePad",
                "support_sub_element": selected_face,
                "allow_generated_face": True,
            },
        )
        if "TNP_WARNING" not in _result["support"]:
            raise AssertionError("Explicit generated-face mapping did not return a TNP warning")
        _result, revision = write(
            client,
            revision,
            "create_sketch",
            {
                "body_name": "Body",
                "object_name": "HoleSketch",
                "support_name": "HolePlane",
            },
        )
        hole_sketch, revision = write(
            client,
            revision,
            "add_sketch_geometry_and_constraints",
            {
                "object_name": "HoleSketch",
                "geometry": [{"type": "circle", "center": [5, 5], "radius": 2}],
                "constraints": [
                    {
                        "type": "distance_x",
                        "geometry": 0,
                        "position": 3,
                        "value": 5,
                        "name": "CenterX",
                    },
                    {
                        "type": "distance_y",
                        "geometry": 0,
                        "position": 3,
                        "value": 5,
                        "name": "CenterY",
                    },
                    {
                        "type": "radius",
                        "geometry": 0,
                        "value": 2,
                        "name": "Radius",
                        "expression": "Parameters.HoleRadius",
                    },
                ],
            },
        )
        if not hole_sketch["sketch"]["fully_constrained"]:
            raise AssertionError("Hole sketch is not fully constrained")
        pocket, revision = write(
            client,
            revision,
            "add_pocket",
            {
                "body_name": "Body",
                "sketch_name": "HoleSketch",
                "object_name": "MountingHole",
                "length": 7.0,
            },
        )
        if document.MountingHole.TypeId != "PartDesign::Pocket":
            raise AssertionError("Mounting hole is not native PartDesign Pocket")
        Gui.runCommand("Std_Undo")
        Gui.updateGui()
        if document.getObject("MountingHole") is not None:
            raise AssertionError("One Undo did not roll back the complete pocket transaction")
        Gui.runCommand("Std_Redo")
        Gui.updateGui()
        if document.getObject("MountingHole") is None:
            raise AssertionError("Redo did not restore the native pocket")
        report["checks"].update(
            {
                "selection_provenance": True,
                "revision_conflict": True,
                "native_parametric_tree": True,
                "explicit_face_mapping": True,
                "single_step_undo_redo": True,
                "fully_constrained_hole": True,
                "one_solid": len(document.Body.Shape.Solids) == 1,
                "valid_bop": document.Body.Shape.isValid(),
            }
        )
        report["state_revision"] = revision
        report["pocket"] = pocket["object"]
    except BaseException as exc:
        exit_code = 1
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["traceback"] = __import__("traceback").format_exc()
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
