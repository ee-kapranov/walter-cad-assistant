"""Live FreeCAD GUI benchmark for the E2E-1 collaborative bracket workflow."""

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

DOCUMENT_NAME = "WalterE2E1CollaborativeBracket"
WIDTH = 60.0
DEPTH = 40.0
FLANGE_HEIGHT = 40.0
INITIAL_THICKNESS = 5.0
UPDATED_THICKNESS = 7.0
EDGE_MARGIN = 10.0
M4_CLEARANCE_DIAMETER = 4.5
M4_COUNTERSINK_DIAMETER = 8.8
COUNTERSINK_DEPTH = 2.2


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

    thread = threading.Thread(target=request, name="walter-e2e1-client", daemon=True)
    thread.start()
    pump_until(thread)
    if errors:
        raise errors[0]
    return result[0]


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


def bracket_profile_geometry() -> list[dict[str, Any]]:
    return [
        {
            "type": "line",
            "start": [0, 0],
            "end": [DEPTH, 0],
        },
        {
            "type": "line",
            "start": [DEPTH, 0],
            "end": [DEPTH, INITIAL_THICKNESS],
        },
        {
            "type": "line",
            "start": [DEPTH, INITIAL_THICKNESS],
            "end": [INITIAL_THICKNESS, INITIAL_THICKNESS],
        },
        {
            "type": "line",
            "start": [INITIAL_THICKNESS, INITIAL_THICKNESS],
            "end": [INITIAL_THICKNESS, FLANGE_HEIGHT],
        },
        {
            "type": "line",
            "start": [INITIAL_THICKNESS, FLANGE_HEIGHT],
            "end": [0, FLANGE_HEIGHT],
        },
        {
            "type": "line",
            "start": [0, FLANGE_HEIGHT],
            "end": [0, 0],
        },
    ]


def bracket_profile_constraints() -> list[dict[str, Any]]:
    coincident = [
        {
            "type": "coincident",
            "first_geometry": index,
            "first_position": 2,
            "second_geometry": (index + 1) % 6,
            "second_position": 1,
        }
        for index in range(6)
    ]
    orientation = [
        {"type": "horizontal", "geometry": 0},
        {"type": "vertical", "geometry": 1},
        {"type": "horizontal", "geometry": 2},
        {"type": "vertical", "geometry": 3},
        {"type": "horizontal", "geometry": 4},
        {"type": "vertical", "geometry": 5},
    ]
    dimensions = [
        {"type": "distance_x", "geometry": 0, "position": 1, "value": 0},
        {"type": "distance_y", "geometry": 0, "position": 1, "value": 0},
        {
            "type": "length",
            "geometry": 0,
            "value": DEPTH,
            "name": "BracketDepth",
            "expression": "Parameters.Depth",
        },
        {
            "type": "length",
            "geometry": 1,
            "value": INITIAL_THICKNESS,
            "name": "BaseThickness",
            "expression": "Parameters.Thickness",
        },
        {
            "type": "length",
            "geometry": 3,
            "value": FLANGE_HEIGHT - INITIAL_THICKNESS,
            "name": "UprightClearHeight",
            "expression": "Parameters.FlangeHeight - Parameters.Thickness",
        },
        {
            "type": "length",
            "geometry": 4,
            "value": INITIAL_THICKNESS,
            "name": "UprightThickness",
            "expression": "Parameters.Thickness",
        },
    ]
    return coincident + orientation + dimensions


def select_base_face(document: Any) -> tuple[str, Any]:
    expected_area = WIDTH * (DEPTH - UPDATED_THICKNESS)
    for index, face in enumerate(document.BracketPad.Shape.Faces, start=1):
        center = face.CenterOfMass
        normal = face.normalAt(0.5, 0.5)
        if (
            abs(float(center.z) - UPDATED_THICKNESS) < 1e-7
            and abs(float(face.Area) - expected_area) < 1e-7
            and float(normal.z) > 0.999999
        ):
            face_name = f"Face{index}"
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(document.Name, "BracketPad", face_name)
            return face_name, face
    raise AssertionError("No parametric bracket base face found after the human edit")


def sketch_circle_centers(sketch: Any, radius: float) -> set[tuple[float, float]]:
    centers: set[tuple[float, float]] = set()
    for geometry in sketch.Geometry:
        if abs(float(getattr(geometry, "Radius", -1.0)) - radius) > 1e-7:
            continue
        center = geometry.Center
        centers.add((round(float(center.x), 7), round(float(center.y), 7)))
    return centers


def assert_close(actual: float, expected: float, tolerance: float = 1e-7) -> None:
    if abs(actual - expected) > tolerance:
        raise AssertionError(f"Expected {expected}, got {actual}")


def run_benchmark() -> None:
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
        client = WalterClient(
            port=bridge.bound_port,
            auth_token=bridge.auth_token,
        )
        revision = 0

        _body, revision = write(
            client,
            revision,
            "create_body",
            {"body_name": "Body", "label": "Collaborative L-Bracket"},
        )
        _parameters, revision = write(
            client,
            revision,
            "create_varset",
            {
                "varset_name": "Parameters",
                "parameters": [
                    {"name": "Width", "type": "length", "value": WIDTH},
                    {"name": "Depth", "type": "length", "value": DEPTH},
                    {
                        "name": "FlangeHeight",
                        "type": "length",
                        "value": FLANGE_HEIGHT,
                    },
                    {
                        "name": "Thickness",
                        "type": "length",
                        "value": INITIAL_THICKNESS,
                    },
                    {
                        "name": "HoleDiameter",
                        "type": "length",
                        "value": M4_CLEARANCE_DIAMETER,
                    },
                    {
                        "name": "CountersinkDiameter",
                        "type": "length",
                        "value": M4_COUNTERSINK_DIAMETER,
                    },
                ],
            },
        )
        _sketch, revision = write(
            client,
            revision,
            "create_sketch",
            {
                "body_name": "Body",
                "object_name": "BracketProfile",
                "label": "L-Bracket Profile",
                "support_name": "XZ_Plane",
            },
        )
        profile, revision = write(
            client,
            revision,
            "add_sketch_geometry_and_constraints",
            {
                "object_name": "BracketProfile",
                "geometry": bracket_profile_geometry(),
                "constraints": bracket_profile_constraints(),
            },
        )
        if not profile["sketch"]["fully_constrained"]:
            raise AssertionError("L-bracket profile did not solve to zero DoF")
        _pad, revision = write(
            client,
            revision,
            "add_pad",
            {
                "body_name": "Body",
                "sketch_name": "BracketProfile",
                "object_name": "BracketPad",
                "label": "L-Bracket",
                "length_expression": "Parameters.Width",
            },
        )
        if len(document.Body.Shape.Solids) != 1 or not document.Body.Shape.isValid():
            raise AssertionError("Initial L-bracket is not one valid native solid")

        stale_revision = revision
        document.Parameters.Thickness = UPDATED_THICKNESS
        document.recompute()
        Gui.updateGui()
        assert_close(float(document.BracketPad.Shape.BoundBox.ZLength), FLANGE_HEIGHT)

        try:
            write(
                client,
                stale_revision,
                "set_parameter",
                {
                    "container_name": "Parameters",
                    "parameter_name": "Width",
                    "value": WIDTH,
                },
            )
        except WalterClientError as exc:
            if exc.error_code != "REVISION_MISMATCH":
                raise AssertionError(f"Expected REVISION_MISMATCH, got {exc.error_code}") from exc
        else:
            raise AssertionError("A stale write succeeded after the human VarSet edit")

        selected_face, selected_face_shape = select_base_face(document)
        selection = rpc(client, "get_selection", {"doc_name": document.Name})
        selected = selection["selection"]
        if len(selected) != 1:
            raise AssertionError("E2E-1 expected one selected bracket face")
        if selected[0]["Name"] != "BracketPad" or selected[0]["SubElement"] != selected_face:
            raise AssertionError("Selected generated face provenance was not preserved")

        inspection = rpc(client, "inspect_document", {"doc_name": document.Name, "depth": 3})
        revision = int(inspection["state_revision"])
        if float(document.Parameters.Thickness.Value) != UPDATED_THICKNESS:
            raise AssertionError("Inspection overwrote the human Thickness edit")

        centers = [
            [UPDATED_THICKNESS + EDGE_MARGIN, EDGE_MARGIN],
            [DEPTH - EDGE_MARGIN, EDGE_MARGIN],
            [UPDATED_THICKNESS + EDGE_MARGIN, WIDTH - EDGE_MARGIN],
            [DEPTH - EDGE_MARGIN, WIDTH - EDGE_MARGIN],
        ]
        holes, revision = write(
            client,
            revision,
            "add_countersunk_hole_pattern",
            {
                "body_name": "Body",
                "object_name": "Mounting",
                "support_name": "BracketPad",
                "support_sub_element": selected_face,
                "allow_generated_face": True,
                "centers": centers,
                "hole_diameter": M4_CLEARANCE_DIAMETER,
                "hole_diameter_expression": "Parameters.HoleDiameter",
                "countersink_diameter": M4_COUNTERSINK_DIAMETER,
                "countersink_diameter_expression": "Parameters.CountersinkDiameter",
                "hole_depth": UPDATED_THICKNESS,
                "hole_depth_expression": "Parameters.Thickness",
                "countersink_depth": COUNTERSINK_DEPTH,
            },
        )
        if "TNP_WARNING" not in holes["support"]:
            raise AssertionError("Generated-face mapping did not return a TNP warning")
        if holes["center_count"] != 4 or not all(
            sketch["fully_constrained"] for sketch in holes["sketches"]
        ):
            raise AssertionError("M4 pattern did not create four zero-DoF circle sketches")
        if (
            document.MountingHoles.TypeId != "PartDesign::Pocket"
            or document.MountingCountersinks.TypeId != "PartDesign::Pocket"
        ):
            raise AssertionError("Countersunk pattern is not native PartDesign geometry")

        actual_centers = sketch_circle_centers(
            document.MountingHoleSketch,
            M4_CLEARANCE_DIAMETER / 2.0,
        )
        expected_centers = {
            (round(float(center[0]), 7), round(float(center[1]), 7))
            for center in centers
        }
        if actual_centers != expected_centers:
            raise AssertionError(
                f"Final hole centers do not match the selected face: {actual_centers}"
            )
        selected_face_extents = sorted(
            [
                float(selected_face_shape.BoundBox.XLength),
                float(selected_face_shape.BoundBox.YLength),
                float(selected_face_shape.BoundBox.ZLength),
            ],
            reverse=True,
        )
        assert_close(selected_face_extents[0], WIDTH)
        assert_close(
            selected_face_extents[1],
            DEPTH - UPDATED_THICKNESS,
        )
        for x, y in actual_centers:
            x_margin = min(
                x - UPDATED_THICKNESS,
                DEPTH - x,
            )
            y_margin = min(y, WIDTH - y)
            assert_close(x_margin, EDGE_MARGIN)
            assert_close(y_margin, EDGE_MARGIN)

        revision_before_bop = revision
        if (
            not document.Body.Shape.isValid()
            or not document.Body.Shape.isClosed()
            or len(document.Body.Shape.Solids) != 1
            or document.Body.Shape.check(True) is not None
        ):
            raise AssertionError("Final bracket failed single-solid BOP validation")
        post_bop = rpc(client, "inspect_document", {"doc_name": document.Name, "depth": 2})
        if int(post_bop["state_revision"]) != revision_before_bop:
            raise AssertionError("Read-only BOP validation changed the document revision")

        completed_shape_volume = float(document.Body.Shape.Volume)
        Gui.runCommand("Std_Undo")
        Gui.updateGui()
        if document.getObject("MountingHoles") is not None:
            raise AssertionError("One Undo did not remove the complete hole-pattern transaction")
        Gui.runCommand("Std_Redo")
        Gui.updateGui()
        if document.getObject("MountingHoles") is None:
            raise AssertionError("Redo did not restore the native countersunk pattern")
        assert_close(float(document.Body.Shape.Volume), completed_shape_volume)
        post_redo = rpc(client, "inspect_document", {"doc_name": document.Name, "depth": 3})

        report["checks"] = {
            "native_l_bracket": True,
            "zero_dof_profile": True,
            "human_varset_edit_preserved": True,
            "stale_revision_rejected": True,
            "selection_provenance": True,
            "explicit_generated_face_mapping": True,
            "four_m4_countersunk_holes": True,
            "ten_mm_edge_margin": True,
            "single_valid_solid": True,
            "read_only_bop_check": True,
            "single_step_undo_redo": True,
        }
        report["state_revision"] = int(post_redo["state_revision"])
        report["selected_face"] = selected_face
        report["hole_centers"] = sorted(actual_centers)
        report["thickness"] = float(document.Parameters.Thickness.Value)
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


QtCore.QTimer.singleShot(0, run_benchmark)
