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
from walter_bridge.observer import capture_console  # noqa: E402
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


def boss_geometry() -> list[dict[str, Any]]:
    return [
        {"type": "line", "start": [5, 2], "end": [15, 2]},
        {"type": "line", "start": [15, 2], "end": [15, 8]},
        {"type": "line", "start": [15, 8], "end": [5, 8]},
        {"type": "line", "start": [5, 8], "end": [5, 2]},
    ]


def boss_constraints() -> list[dict[str, Any]]:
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
        {"type": "distance_x", "geometry": 0, "position": 1, "value": 5},
        {"type": "distance_y", "geometry": 0, "position": 1, "value": 2},
        {"type": "length", "geometry": 0, "value": 10},
        {"type": "length", "geometry": 1, "value": 6},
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
        client = WalterClient(
            port=bridge.bound_port,
            auth_token=bridge.auth_token,
        )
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
                    {"name": "HoleDiameter", "type": "length", "value": 4},
                    {"name": "CountersinkDiameter", "type": "length", "value": 8},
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
        vertical_edge = next(
            f"Edge{index}"
            for index, edge in enumerate(document.BasePad.Shape.Edges, start=1)
            if abs(float(edge.Length) - 5.0) < 1e-7
            and abs(float(edge.CenterOfMass.x)) < 1e-7
            and abs(float(edge.CenterOfMass.y)) < 1e-7
        )
        _result, revision = write(
            client,
            revision,
            "add_dressup",
            {
                "body_name": "Body",
                "base_name": "BasePad",
                "object_name": "CornerFillet",
                "dressup_type": "fillet",
                "sub_elements": [vertical_edge],
                "size": 0.5,
            },
        )
        _result, revision = write(
            client,
            revision,
            "add_datum_plane",
            {
                "body_name": "Body",
                "object_name": "BossPlane",
                "support_name": "XY_Plane",
                "offset_expression": "Parameters.Depth",
            },
        )
        _result, revision = write(
            client,
            revision,
            "create_sketch",
            {
                "body_name": "Body",
                "object_name": "BossSketch",
                "support_name": "BossPlane",
            },
        )
        _result, revision = write(
            client,
            revision,
            "add_sketch_geometry_and_constraints",
            {
                "object_name": "BossSketch",
                "geometry": boss_geometry(),
                "constraints": boss_constraints(),
            },
        )
        with capture_console(App) as insertion_console:
            inserted, revision = write(
                client,
                revision,
                "add_pad",
                {
                    "body_name": "Body",
                    "sketch_name": "BossSketch",
                    "object_name": "BossPad",
                    "length": 2,
                },
            )
        invalid_link_messages = [
            entry["message"]
            for entry in insertion_console.entries
            if "invalid edge link" in entry["message"].casefold()
            or "missing element reference" in entry["message"].casefold()
        ]
        if invalid_link_messages:
            raise AssertionError(
                f"Dress-up insertion emitted transient link warnings: {invalid_link_messages}"
            )
        if (
            document.Body.Tip is not document.CornerFillet
            or document.CornerFillet.Base[0] is not document.BossPad
            or inserted["dressup_insertion"] is None
        ):
            raise AssertionError("Structural feature was not inserted before the live fillet")
        Gui.runCommand("Std_Undo")
        Gui.updateGui()
        if (
            document.getObject("BossPad") is not None
            or document.Body.Tip is not document.CornerFillet
        ):
            raise AssertionError("One Undo did not roll back dress-up insertion")
        Gui.runCommand("Std_Redo")
        Gui.updateGui()
        if (
            document.getObject("BossPad") is None
            or document.CornerFillet.Base[0] is not document.BossPad
        ):
            raise AssertionError("Redo did not restore dress-up insertion")
        post_insertion = rpc(client, "inspect_document", {"doc_name": document.Name})
        revision = int(post_insertion["state_revision"])
        report["checks"]["dressup_safe_insertion"] = True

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

        holes, revision = write(
            client,
            revision,
            "add_countersunk_hole_pattern",
            {
                "body_name": "Body",
                "object_name": "Mounting",
                "support_name": "BasePad",
                "support_sub_element": selected_face,
                "allow_generated_face": True,
                "centers": [[3, 3], [17, 3], [3, 7], [17, 7]],
                "hole_diameter": 4,
                "hole_diameter_expression": "Parameters.HoleDiameter",
                "countersink_diameter": 8,
                "countersink_diameter_expression": "Parameters.CountersinkDiameter",
                "hole_depth": 7,
                "hole_depth_expression": "Parameters.Depth",
                "countersink_depth": 2,
            },
        )
        if "TNP_WARNING" not in holes["support"]:
            raise AssertionError("Explicit generated-face mapping did not return a TNP warning")
        if not all(sketch["fully_constrained"] for sketch in holes["sketches"]):
            raise AssertionError("Hole sketches are not fully constrained")
        if (
            document.MountingHoles.TypeId != "PartDesign::Pocket"
            or document.MountingCountersinks.TypeId != "PartDesign::Pocket"
        ):
            raise AssertionError("Countersunk pattern is not built from native pockets")
        Gui.runCommand("Std_Undo")
        Gui.updateGui()
        if document.getObject("MountingHoles") is not None:
            raise AssertionError("One Undo did not roll back the complete pattern transaction")
        Gui.runCommand("Std_Redo")
        Gui.updateGui()
        if document.getObject("MountingHoles") is None:
            raise AssertionError("Redo did not restore the native hole pattern")
        post_redo = rpc(client, "inspect_document", {"doc_name": document.Name})
        revision = int(post_redo["state_revision"])
        capabilities = rpc(client, "get_workbench_capabilities", {})
        geometry_audit = False
        geometry_audit_read_only = False
        sheetmetal_verified = False
        if capabilities["workbenches"]["sheetmetal"]["status"] == "available":
            _sheet_body, revision = write(
                client,
                revision,
                "create_body",
                {"body_name": "SheetBody", "label": "Sheet Metal Body"},
            )
            _sheet_sketch, revision = write(
                client,
                revision,
                "create_sketch",
                {
                    "body_name": "SheetBody",
                    "object_name": "SheetSketch",
                    "support_name": "XY_Plane",
                },
            )
            constrained, revision = write(
                client,
                revision,
                "add_sketch_geometry_and_constraints",
                {
                    "object_name": "SheetSketch",
                    "geometry": rectangle_geometry(),
                    "constraints": rectangle_constraints(),
                },
            )
            if not constrained["sketch"]["fully_constrained"]:
                raise AssertionError("SheetMetal base sketch is not fully constrained")
            _base_wall, revision = write(
                client,
                revision,
                "add_sheetmetal_base_wall",
                {
                    "body_name": "SheetBody",
                    "sketch_name": "SheetSketch",
                    "thickness": 1,
                    "object_name": "BaseWall",
                },
            )
            _bend, revision = write(
                client,
                revision,
                "add_sheetmetal_bend",
                {
                    "base_name": "BaseWall",
                    "sub_element": "Edge1",
                    "angle": 90,
                    "radius": 1,
                    "length": 20,
                    "object_name": "Bend",
                },
            )
            if (
                document.SheetBody.Tip is not document.Bend
                or len(document.SheetBody.Shape.Solids) != 1
                or not document.SheetBody.Shape.isValid()
            ):
                raise AssertionError("Live SheetMetal bend is not one valid native solid")
            Gui.runCommand("Std_Undo")
            Gui.updateGui()
            if (
                document.getObject("Bend") is not None
                or document.SheetBody.Tip is not document.BaseWall
            ):
                raise AssertionError("One Undo did not roll back the live SheetMetal bend")
            Gui.runCommand("Std_Redo")
            Gui.updateGui()
            if document.getObject("Bend") is None or document.SheetBody.Tip is not document.Bend:
                raise AssertionError("Redo did not restore the live SheetMetal bend")
            post_sheetmetal = rpc(client, "inspect_document", {"doc_name": document.Name})
            revision = int(post_sheetmetal["state_revision"])
            _unfold, revision = write(
                client,
                revision,
                "unfold_sheetmetal",
                {
                    "object_name": "Bend",
                    "face_sub_element": "Face5",
                    "unfold_object_name": "FlatPattern",
                },
            )
            sheetmetal_verified = (
                document.FlatPattern.TypeId == "Part::FeaturePython"
                and len(document.FlatPattern.Shape.Solids) == 1
                and document.FlatPattern.Shape.isValid()
            )
            if not sheetmetal_verified:
                raise AssertionError("Live SheetMetal unfold did not create a valid native flat")
        if capabilities["workbenches"]["assembly"]["status"] == "available":
            _second, revision = write(
                client,
                revision,
                "create_box",
                {
                    "body_name": "SecondBody",
                    "object_name": "SecondBox",
                    "length": 10,
                    "width": 5,
                    "height": 5,
                },
            )
            document.SecondBody.Placement = App.Placement(
                App.Vector(30.0, 0.0, 0.0),
                App.Rotation(),
            )
            document.recompute()
            Gui.updateGui()
            audit_inspection = rpc(
                client,
                "inspect_document",
                {"doc_name": document.Name},
            )
            audit_revision = int(audit_inspection["state_revision"])
            audit = rpc(
                client,
                "audit_geometry",
                {
                    "doc_name": document.Name,
                    "object_names": ["BasePad", "SecondBox"],
                    "interference_threshold": 0.05,
                },
            )
            if (
                audit["state_revision"] != audit_revision
                or not audit["valid_geometry"]
                or audit["interference"]
                or audit["pairs"][0]["classification"] != "clear"
            ):
                raise AssertionError("Live geometry audit contract did not hold")
            revision = audit_revision
            geometry_audit = bool(audit["valid_geometry"])
            geometry_audit_read_only = audit["state_revision"] == audit_revision
            _assembly, revision = write(
                client,
                revision,
                "create_assembly",
                {"object_name": "Assembly", "joint_group_name": "Joints"},
            )
            _first_link, revision = write(
                client,
                revision,
                "add_assembly_component",
                {
                    "assembly_name": "Assembly",
                    "component_name": "Body",
                    "object_name": "BracketLink",
                },
            )
            _second_link, revision = write(
                client,
                revision,
                "add_assembly_component",
                {
                    "assembly_name": "Assembly",
                    "component_name": "SecondBody",
                    "object_name": "SecondLink",
                },
            )
            joint_types = ("Fixed", "Revolute", "Cylindrical", "Slider")
            for joint_type in joint_types:
                object_name = f"{joint_type}Joint"
                joint, revision = write(
                    client,
                    revision,
                    "add_assembly_joint",
                    {
                        "assembly_name": "Assembly",
                        "object_name": object_name,
                        "joint_type": joint_type,
                        "solve_assembly": False,
                        "references": [
                            {"object_name": "BracketLink"},
                            {"object_name": "SecondLink"},
                        ],
                    },
                )
                if (
                    document.getObject(object_name).JointType != joint_type
                    or joint["solver_invoked"]
                ):
                    raise AssertionError(
                        "Assembly joint was not created natively without solving"
                    )
        report["checks"].update(
            {
                "selection_provenance": True,
                "revision_conflict": True,
                "native_parametric_tree": True,
                "explicit_face_mapping": True,
                "single_step_undo_redo": True,
                "fully_constrained_holes": True,
                "four_hole_pattern": holes["center_count"] == 4,
                "assembly_capability": capabilities["workbenches"]["assembly"]["status"],
                "sheetmetal_capability": capabilities["workbenches"]["sheetmetal"]["status"],
                "sheetmetal_verified": sheetmetal_verified,
                "one_solid": len(document.Body.Shape.Solids) == 1,
                "valid_bop": document.Body.Shape.isValid(),
                "geometry_audit": geometry_audit,
                "geometry_audit_read_only": geometry_audit_read_only,
            }
        )
        report["state_revision"] = revision
        report["pattern"] = {
            "center_count": holes["center_count"],
            "through_pocket": holes["through_pocket"],
            "countersink_pocket": holes["countersink_pocket"],
        }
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
