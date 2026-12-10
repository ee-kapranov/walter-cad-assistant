"""Live FreeCAD benchmark for the E2E-3 structural reinforcement workflow."""

from __future__ import annotations

import base64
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
from walter_bridge.viewport import _snapshot_camera  # noqa: E402
from walter_mcp.client import WalterClient  # noqa: E402

DOCUMENT_NAME = "WalterE2E3StructuralReinforcement"
WIDTH = 30.0
DEPTH = 40.0
FLANGE_HEIGHT = 40.0
THICKNESS = 5.0
GUSSET_LENGTH = 15.0
GUSSET_HEIGHT = 15.0
PRESSURE_MPA = 0.05
MESH_SIZE_MM = 4.0
MIN_DISPLACEMENT_REDUCTION = 0.05


def pump_until(thread: threading.Thread, timeout: float = 75.0) -> None:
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


def rpc(
    client: WalterClient,
    method: str,
    params: dict[str, Any],
    *,
    timeout: float = 60.0,
) -> dict[str, Any]:
    result: list[dict[str, Any]] = []
    errors: list[BaseException] = []

    def request() -> None:
        try:
            result.append(client.call(method, params, timeout=timeout))
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=request, name="walter-e2e3-client", daemon=True)
    thread.start()
    pump_until(thread, timeout=timeout + 5.0)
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


def inspect_revision(client: WalterClient) -> int:
    inspection = rpc(client, "inspect_document", {"doc_name": DOCUMENT_NAME, "depth": 1})
    return int(inspection["state_revision"])


def bracket_profile_geometry() -> list[dict[str, Any]]:
    return [
        {"type": "line", "start": [0, 0], "end": [DEPTH, 0]},
        {"type": "line", "start": [DEPTH, 0], "end": [DEPTH, THICKNESS]},
        {
            "type": "line",
            "start": [DEPTH, THICKNESS],
            "end": [THICKNESS, THICKNESS],
        },
        {
            "type": "line",
            "start": [THICKNESS, THICKNESS],
            "end": [THICKNESS, FLANGE_HEIGHT],
        },
        {
            "type": "line",
            "start": [THICKNESS, FLANGE_HEIGHT],
            "end": [0, FLANGE_HEIGHT],
        },
        {"type": "line", "start": [0, FLANGE_HEIGHT], "end": [0, 0]},
    ]


def bracket_profile_constraints() -> list[dict[str, Any]]:
    constraints: list[dict[str, Any]] = [
        {
            "type": "coincident",
            "first_geometry": index,
            "first_position": 2,
            "second_geometry": (index + 1) % 6,
            "second_position": 1,
        }
        for index in range(6)
    ]
    constraints.extend(
        [
            {"type": "horizontal", "geometry": 0},
            {"type": "vertical", "geometry": 1},
            {"type": "horizontal", "geometry": 2},
            {"type": "vertical", "geometry": 3},
            {"type": "horizontal", "geometry": 4},
            {"type": "vertical", "geometry": 5},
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
                "value": THICKNESS,
                "name": "BaseThickness",
                "expression": "Parameters.Thickness",
            },
            {
                "type": "length",
                "geometry": 3,
                "value": FLANGE_HEIGHT - THICKNESS,
                "name": "UprightClearHeight",
                "expression": "Parameters.FlangeHeight - Parameters.Thickness",
            },
            {
                "type": "length",
                "geometry": 4,
                "value": THICKNESS,
                "name": "UprightThickness",
                "expression": "Parameters.Thickness",
            },
        ]
    )
    return constraints


def gusset_geometry() -> list[dict[str, Any]]:
    return [
        {
            "type": "line",
            "start": [THICKNESS, THICKNESS],
            "end": [THICKNESS + GUSSET_LENGTH, THICKNESS],
        },
        {
            "type": "line",
            "start": [THICKNESS + GUSSET_LENGTH, THICKNESS],
            "end": [THICKNESS, THICKNESS + GUSSET_HEIGHT],
        },
        {
            "type": "line",
            "start": [THICKNESS, THICKNESS + GUSSET_HEIGHT],
            "end": [THICKNESS, THICKNESS],
        },
    ]


def gusset_constraints() -> list[dict[str, Any]]:
    return [
        {
            "type": "coincident",
            "first_geometry": index,
            "first_position": 2,
            "second_geometry": (index + 1) % 3,
            "second_position": 1,
        }
        for index in range(3)
    ] + [
        {"type": "horizontal", "geometry": 0},
        {"type": "vertical", "geometry": 2},
        {
            "type": "distance_x",
            "geometry": 0,
            "position": 1,
            "value": THICKNESS,
            "name": "GussetStartX",
            "expression": "Parameters.Thickness",
        },
        {
            "type": "distance_y",
            "geometry": 0,
            "position": 1,
            "value": THICKNESS,
            "name": "GussetStartZ",
            "expression": "Parameters.Thickness",
        },
        {
            "type": "length",
            "geometry": 0,
            "value": GUSSET_LENGTH,
            "name": "GussetLength",
            "expression": "Parameters.GussetLength",
        },
        {
            "type": "length",
            "geometry": 2,
            "value": GUSSET_HEIGHT,
            "name": "GussetHeight",
            "expression": "Parameters.GussetHeight",
        },
    ]


def load_case_faces(shape: Any) -> tuple[str, str]:
    fixed_face = None
    loaded_face = None
    for index, face in enumerate(shape.Faces, start=1):
        name = f"Face{index}"
        center = face.CenterOfMass
        normal = face.normalAt(0.5, 0.5)
        if (
            abs(float(center.z)) < 1e-6
            and float(normal.z) < -0.999999
            and abs(float(face.Area) - DEPTH * WIDTH) < 1e-4
        ):
            fixed_face = name
        if (
            abs(float(center.x)) < 1e-6
            and float(normal.x) < -0.999999
            and abs(float(face.Area) - FLANGE_HEIGHT * WIDTH) < 1e-4
        ):
            loaded_face = name
    if fixed_face is None or loaded_face is None:
        raise AssertionError("Could not map the native fixed and loaded bracket faces")
    return fixed_face, loaded_face


def run_analysis(
    client: WalterClient,
    revision: int,
    fixed_face: str,
    loaded_face: str,
    *,
    source_name: str,
    analysis_type: str,
    analysis_name: str,
) -> tuple[dict[str, Any], int]:
    loads = []
    if analysis_type == "static":
        loads = [
            {
                "type": "pressure",
                "references": [loaded_face],
                "pressure_mpa": PRESSURE_MPA,
            }
        ]
    result = rpc(
        client,
        "run_fem_analysis",
        {
            "doc_name": DOCUMENT_NAME,
            "expected_revision": revision,
            "object_name": source_name,
            "fixed_sub_elements": [fixed_face],
            "loads": loads,
            "analysis_type": analysis_type,
            "mesh_size_mm": MESH_SIZE_MM,
            "timeout_seconds": 55.0,
            "eigenmodes_count": 3,
            "capture_heatmap": analysis_type == "static",
            "analysis_name": analysis_name,
        },
        timeout=60.0,
    )
    return result, int(result["state_revision"])


def remove_analysis_and_restore_revision(
    client: WalterClient,
    document: Any,
    analysis_name: str,
) -> int:
    Gui.runCommand("Std_Undo")
    Gui.updateGui()
    if document.getObject(analysis_name) is not None:
        raise AssertionError(f"One Undo did not remove {analysis_name}")
    Gui.runCommand("Std_Redo")
    Gui.updateGui()
    if document.getObject(analysis_name) is None:
        raise AssertionError(f"Redo did not restore {analysis_name}")
    Gui.runCommand("Std_Undo")
    Gui.updateGui()
    if document.getObject(analysis_name) is not None:
        raise AssertionError(f"Second Undo did not remove {analysis_name}")
    return inspect_revision(client)


def percentage_reduction(before: float, after: float) -> float:
    return (before - after) / before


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
        document.UndoMode = 1
        Gui.updateGui()
        bridge.start()
        client = WalterClient(
            port=bridge.bound_port,
            auth_token=bridge.auth_token,
        )
        revision = 0

        capabilities = rpc(client, "get_fem_capabilities", {})
        if capabilities["status"] != "available":
            raise AssertionError("Native FEM capability is required for E2E-3")

        _body, revision = write(
            client,
            revision,
            "create_body",
            {"body_name": "Body", "label": "Servo Mounting Bracket"},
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
                        "value": THICKNESS,
                    },
                    {
                        "name": "GussetLength",
                        "type": "length",
                        "value": GUSSET_LENGTH,
                    },
                    {
                        "name": "GussetHeight",
                        "type": "length",
                        "value": GUSSET_HEIGHT,
                    },
                ],
            },
        )
        _profile, revision = write(
            client,
            revision,
            "create_sketch",
            {
                "body_name": "Body",
                "object_name": "BracketProfile",
                "label": "Servo Bracket Profile",
                "support_name": "XZ_Plane",
            },
        )
        constrained, revision = write(
            client,
            revision,
            "add_sketch_geometry_and_constraints",
            {
                "object_name": "BracketProfile",
                "geometry": bracket_profile_geometry(),
                "constraints": bracket_profile_constraints(),
            },
        )
        if not constrained["sketch"]["fully_constrained"]:
            raise AssertionError("Baseline bracket profile is not fully constrained")
        _pad, revision = write(
            client,
            revision,
            "add_pad",
            {
                "body_name": "Body",
                "sketch_name": "BracketProfile",
                "object_name": "BracketPad",
                "label": "Servo Bracket",
                "length_expression": "Parameters.Width",
            },
        )
        if (
            len(document.Body.Shape.Solids) != 1
            or not document.Body.Shape.isValid()
            or not document.Body.Shape.isClosed()
        ):
            raise AssertionError("Baseline bracket is not a valid native single solid")

        fixed_face, loaded_face = load_case_faces(document.BracketPad.Shape)
        view = Gui.ActiveDocument.ActiveView
        camera_before = _snapshot_camera(view)
        visibility_before = {
            obj.Name: bool(obj.ViewObject.Visibility)
            for obj in document.Objects
            if getattr(obj, "ViewObject", None) is not None
        }

        baseline_static, _baseline_revision = run_analysis(
            client,
            revision,
            fixed_face,
            loaded_face,
            source_name="BracketPad",
            analysis_type="static",
            analysis_name="BaselineStaticFEM",
        )
        baseline_png = base64.b64decode(baseline_static["heatmap"]["data_base64"])
        if not baseline_png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise AssertionError("Baseline FEM heatmap did not contain a PNG image")
        revision = remove_analysis_and_restore_revision(
            client, document, "BaselineStaticFEM"
        )

        baseline_modal, _baseline_modal_revision = run_analysis(
            client,
            revision,
            fixed_face,
            loaded_face,
            source_name="BracketPad",
            analysis_type="frequency",
            analysis_name="BaselineModalFEM",
        )
        baseline_frequencies = baseline_modal["results"]["frequencies_hz"]
        revision = remove_analysis_and_restore_revision(
            client, document, "BaselineModalFEM"
        )
        for name, visibility in visibility_before.items():
            obj = document.getObject(name)
            if obj is not None and bool(obj.ViewObject.Visibility) != visibility:
                raise AssertionError(f"Baseline FEM changed visibility for {name}")

        _gusset_profile, revision = write(
            client,
            revision,
            "create_sketch",
            {
                "body_name": "Body",
                "object_name": "GussetProfile",
                "label": "Parametric Gusset Profile",
                "support_name": "XZ_Plane",
            },
        )
        constrained_gusset, revision = write(
            client,
            revision,
            "add_sketch_geometry_and_constraints",
            {
                "object_name": "GussetProfile",
                "geometry": gusset_geometry(),
                "constraints": gusset_constraints(),
            },
        )
        if not constrained_gusset["sketch"]["fully_constrained"]:
            raise AssertionError("Gusset profile is not fully constrained")
        reinforced_pad, revision = write(
            client,
            revision,
            "add_pad",
            {
                "body_name": "Body",
                "sketch_name": "GussetProfile",
                "object_name": "GussetPad",
                "label": "Parametric Structural Gusset",
                "length_expression": "Parameters.Width",
            },
        )
        if (
            reinforced_pad["body"]["Name"] != "Body"
            or len(document.Body.Shape.Solids) != 1
            or not document.Body.Shape.isValid()
            or not document.Body.Shape.isClosed()
        ):
            raise AssertionError("Reinforced bracket is not a valid native single solid")

        reinforced_shape_volume = float(document.Body.Shape.Volume)
        Gui.runCommand("Std_Undo")
        Gui.updateGui()
        if document.getObject("GussetPad") is not None:
            raise AssertionError("One Undo did not remove the complete gusset pad")
        Gui.runCommand("Std_Redo")
        Gui.updateGui()
        if document.getObject("GussetPad") is None:
            raise AssertionError("Redo did not restore the native gusset pad")
        if abs(float(document.Body.Shape.Volume) - reinforced_shape_volume) > 1e-7:
            raise AssertionError("Gusset Undo/Redo changed the reinforced volume")
        revision = inspect_revision(client)

        reinforced_fixed_face, reinforced_loaded_face = load_case_faces(
            document.GussetPad.Shape
        )
        visibility_before_reinforced_fem = {
            obj.Name: bool(obj.ViewObject.Visibility)
            for obj in document.Objects
            if getattr(obj, "ViewObject", None) is not None
        }

        reinforced_static, _reinforced_revision = run_analysis(
            client,
            revision,
            reinforced_fixed_face,
            reinforced_loaded_face,
            source_name="GussetPad",
            analysis_type="static",
            analysis_name="ReinforcedStaticFEM",
        )
        reinforced_png = base64.b64decode(
            reinforced_static["heatmap"]["data_base64"]
        )
        if not reinforced_png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise AssertionError("Reinforced FEM heatmap did not contain a PNG image")
        revision = remove_analysis_and_restore_revision(
            client, document, "ReinforcedStaticFEM"
        )

        reinforced_modal, _reinforced_modal_revision = run_analysis(
            client,
            revision,
            reinforced_fixed_face,
            reinforced_loaded_face,
            source_name="GussetPad",
            analysis_type="frequency",
            analysis_name="ReinforcedModalFEM",
        )
        reinforced_frequencies = reinforced_modal["results"]["frequencies_hz"]
        revision = remove_analysis_and_restore_revision(
            client, document, "ReinforcedModalFEM"
        )

        baseline_displacement = float(
            baseline_static["results"]["max_displacement_mm"]
        )
        reinforced_displacement = float(
            reinforced_static["results"]["max_displacement_mm"]
        )
        baseline_stress = float(baseline_static["results"]["max_von_mises_mpa"])
        reinforced_stress = float(
            reinforced_static["results"]["max_von_mises_mpa"]
        )
        displacement_reduction = percentage_reduction(
            baseline_displacement, reinforced_displacement
        )
        stress_reduction = percentage_reduction(baseline_stress, reinforced_stress)
        if displacement_reduction < MIN_DISPLACEMENT_REDUCTION:
            raise AssertionError(
                "Gusset did not reduce displacement by at least 5%: "
                f"{displacement_reduction:.3%}"
            )
        if len(baseline_frequencies) != 3 or len(reinforced_frequencies) != 3:
            raise AssertionError("E2E-3 modal studies did not return three modes")
        for frequencies in (baseline_frequencies, reinforced_frequencies):
            if frequencies != sorted(frequencies) or any(value <= 0 for value in frequencies):
                raise AssertionError("FEM modal frequencies were not positive and ordered")

        camera_after = _snapshot_camera(view)
        pose_fields = (
            "viewportMapping",
            "orientationQuaternion",
            "position",
            "orientation",
            "aspectRatio",
            "focalDistance",
            "height",
            "heightAngle",
        )
        if any(camera_after.get(field) != camera_before.get(field) for field in pose_fields):
            raise AssertionError("E2E-3 changed the engineer camera pose")
        for name, visibility in visibility_before_reinforced_fem.items():
            obj = document.getObject(name)
            if obj is not None and bool(obj.ViewObject.Visibility) != visibility:
                raise AssertionError(f"Reinforced FEM changed visibility for {name}")
        if not baseline_static["preflight"]["valid_geometry"]:
            raise AssertionError("Baseline FEM BOP preflight failed")
        if not reinforced_static["preflight"]["valid_geometry"]:
            raise AssertionError("Reinforced FEM BOP preflight failed")

        report["checks"] = {
            "native_parametric_bracket": True,
            "zero_dof_profile_and_gusset": True,
            "baseline_static_and_modal_fem": True,
            "native_gusset_reinforcement": True,
            "displacement_reduction_at_least_five_percent": True,
            "positive_ordered_modal_frequencies": True,
            "static_heatmap_pngs": True,
            "camera_preserved": True,
            "visibility_preserved": True,
            "single_step_undo_redo": True,
            "bop_preflight": True,
        }
        report["loads"] = {
            "fixed_face_baseline": fixed_face,
            "loaded_face_baseline": loaded_face,
            "fixed_face_reinforced": reinforced_fixed_face,
            "loaded_face_reinforced": reinforced_loaded_face,
            "pressure_mpa": PRESSURE_MPA,
        }
        report["results"] = {
            "baseline": {
                "max_displacement_mm": baseline_displacement,
                "max_von_mises_mpa": baseline_stress,
                "frequencies_hz": baseline_frequencies,
                "heatmap_bytes": len(baseline_png),
            },
            "reinforced": {
                "max_displacement_mm": reinforced_displacement,
                "max_von_mises_mpa": reinforced_stress,
                "frequencies_hz": reinforced_frequencies,
                "heatmap_bytes": len(reinforced_png),
            },
            "displacement_reduction": displacement_reduction,
            "stress_reduction": stress_reduction,
        }
        report["state_revision"] = revision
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
