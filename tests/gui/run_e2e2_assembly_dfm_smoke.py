"""Live FreeCAD GUI benchmark for the E2E-2 assembly interference and DFM loop."""

from __future__ import annotations

import json
import os
import sys
import tempfile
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

DOCUMENT_NAME = "WalterE2E2AssemblyDfm"
INTERFERENCE_VOLUME = 11.2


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

    thread = threading.Thread(target=request, name="walter-e2e2-client", daemon=True)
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


def create_native_fixture(document: Any) -> None:
    parameters = document.addObject("App::VarSet", "Parameters")
    parameters.Label = "E2E-2 Parameters"
    parameters.addProperty("App::PropertyLength", "WallThickness", "WALTER")
    parameters.addProperty("App::PropertyLength", "BossZ", "WALTER")
    parameters.WallThickness = 0.5
    parameters.BossZ = 0.5

    enclosure_body = document.addObject("PartDesign::Body", "EnclosureBody")
    enclosure = enclosure_body.newObject("PartDesign::AdditiveBox", "EnclosureWall")
    enclosure.Label = "Enclosure Wall"
    enclosure.Length = 30.0
    enclosure.Width = 0.5
    enclosure.Height = 5.0
    enclosure.setExpression("Width", "Parameters.WallThickness")
    enclosure_body.Tip = enclosure

    pcb_body = document.addObject("PartDesign::Body", "PcbBody")
    pcb = pcb_body.newObject("PartDesign::AdditiveBox", "Pcb")
    pcb.Label = "PCB"
    pcb.Length = 20.0
    pcb.Width = 10.0
    pcb.Height = 1.2
    pcb.Placement = App.Placement(App.Vector(2.0, 3.0, 0.0), App.Rotation())
    pcb_body.Tip = pcb

    boss_body = document.addObject("PartDesign::Body", "BossBody")
    boss = boss_body.newObject("PartDesign::AdditiveBox", "ScrewBoss")
    boss.Label = "PCB Screw Boss"
    boss.Length = 4.0
    boss.Width = 4.0
    boss.Height = 3.0
    boss.Placement = App.Placement(App.Vector(8.0, 6.0, 0.5), App.Rotation())
    boss.setExpression("Placement.Base.z", "Parameters.BossZ")
    boss_body.Tip = boss

    document.recompute()


def selected_sub_elements(document_name: str) -> set[tuple[str, str]]:
    return {
        (item.ObjectName, sub_element)
        for item in Gui.Selection.getSelectionEx(document_name)
        for sub_element in item.SubElementNames
    }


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
        create_native_fixture(document)
        Gui.updateGui()
        bridge.start()
        client = WalterClient(
            port=bridge.bound_port,
            auth_token=bridge.auth_token,
        )
        revision = 0

        capabilities = rpc(client, "get_workbench_capabilities", {})
        if capabilities["workbenches"]["assembly"]["status"] != "available":
            raise AssertionError("Native Assembly capability is required for E2E-2")
        _assembly, revision = write(
            client,
            revision,
            "create_assembly",
            {"object_name": "Assembly", "joint_group_name": "Joints"},
        )
        for component_name, link_name in (
            ("EnclosureBody", "EnclosureLink"),
            ("PcbBody", "PcbLink"),
            ("BossBody", "BossLink"),
        ):
            _link, revision = write(
                client,
                revision,
                "add_assembly_component",
                {
                    "assembly_name": "Assembly",
                    "component_name": component_name,
                    "object_name": link_name,
                },
            )

        view = Gui.ActiveDocument.ActiveView
        camera_before = _snapshot_camera(view)
        visibility_before = {
            obj.Name: bool(obj.ViewObject.Visibility)
            for obj in document.Objects
            if getattr(obj, "ViewObject", None) is not None
        }
        object_count_before = len(document.Objects)
        Gui.Selection.clearSelection()

        initial = rpc(
            client,
            "audit_dfm",
            {
                "doc_name": document.Name,
                "object_names": ["EnclosureWall", "Pcb", "ScrewBoss"],
                "min_wall_thickness": 0.8,
                "max_overhang_angle": 90.0,
                "interference_threshold": 0.05,
                "highlight": True,
            },
        )
        collision = [
            item
            for item in initial["geometry"]["pairs"]
            if item["first"] == "Pcb"
            and item["second"] == "ScrewBoss"
            and item["interference"]
        ]
        wall_violations = [
            item
            for item in initial["violations"]
            if item["code"] == "MIN_WALL_THICKNESS"
            and item["object_name"] == "EnclosureWall"
        ]
        if len(collision) != 1:
            raise AssertionError("Initial PCB/boss collision was not detected")
        if abs(collision[0]["common_volume"] - INTERFERENCE_VOLUME) > 1e-7:
            raise AssertionError(
                f"Unexpected collision volume: {collision[0]['common_volume']}"
            )
        if len(wall_violations) != 1:
            raise AssertionError("Initial 0.5 mm wall violation was not detected")
        if abs(wall_violations[0]["measured"] - 0.5) > 1e-7:
            raise AssertionError("Wall violation did not preserve the native measurement")
        expected_highlights = {
            (item["object_name"], item["sub_element"])
            for item in initial["highlighted"]
        }
        expected_wall_faces = {
            ("EnclosureWall", sub_element)
            for sub_element in wall_violations[0]["sub_elements"]
        }
        if expected_highlights != expected_wall_faces:
            raise AssertionError("DFM highlights did not exactly match wall sub-elements")
        if not expected_highlights.issubset(selected_sub_elements(document.Name)):
            raise AssertionError("Reported DFM sub-elements were not highlighted")
        if initial["state_revision"] != revision:
            raise AssertionError("Initial DFM audit changed the document revision")
        if len(document.Objects) != object_count_before:
            raise AssertionError("Initial DFM audit changed the document DAG")

        _wall_fix, revision = write(
            client,
            revision,
            "set_parameter",
            {
                "container_name": "Parameters",
                "parameter_name": "WallThickness",
                "value": 1.0,
            },
        )
        _boss_fix, revision = write(
            client,
            revision,
            "set_parameter",
            {
                "container_name": "Parameters",
                "parameter_name": "BossZ",
                "value": 1.5,
            },
        )
        if abs(float(document.EnclosureWall.Shape.BoundBox.YLength) - 1.0) > 1e-7:
            raise AssertionError("WallThickness did not update the native wall")
        if abs(float(document.ScrewBoss.Placement.Base.z) - 1.5) > 1e-7:
            raise AssertionError("BossZ did not update the native placement")

        Gui.Selection.clearSelection()
        final = rpc(
            client,
            "audit_dfm",
            {
                "doc_name": document.Name,
                "object_names": ["EnclosureWall", "Pcb", "ScrewBoss"],
                "min_wall_thickness": 0.8,
                "max_overhang_angle": 90.0,
                "interference_threshold": 0.05,
                "highlight": True,
            },
        )
        if final["state_revision"] != revision:
            raise AssertionError("Final DFM audit changed the document revision")
        if not final["valid"] or final["violations"] or final["geometry"]["interference"]:
            raise AssertionError(f"Corrected model still violates DFM: {final['violations']}")
        if final["highlighted"] or selected_sub_elements(document.Name):
            raise AssertionError("Corrected model retained stale DFM highlights")

        with tempfile.TemporaryDirectory(prefix="walter-e2e2-") as directory:
            output_path = Path(directory) / "verified-assembly.3mf"
            exported = rpc(
                client,
                "export_manufacturing",
                {
                    "doc_name": document.Name,
                    "format": "3mf",
                    "object_names": ["EnclosureWall", "Pcb", "ScrewBoss"],
                    "output_path": str(output_path),
                    "dimensional_tolerance": 0.01,
                },
            )
            if not exported["verified"] or not exported["verification"]["passed"]:
                raise AssertionError("E2E-2 3MF export failed round-trip verification")
            if exported["state_revision"] != revision:
                raise AssertionError("3MF export changed source revision")
            if not output_path.is_file() or output_path.stat().st_size == 0:
                raise AssertionError("Verified 3MF was not published")
            if exported["verification"]["max_bounding_box_delta"] > 0.01:
                raise AssertionError("3MF bounds exceeded dimensional tolerance")
            if App.listDocuments().keys() != {document.Name}:
                raise AssertionError("3MF export left temporary documents open")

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
            raise AssertionError("E2E-2 changed the engineer camera pose")
        for name, visibility in visibility_before.items():
            obj = document.getObject(name)
            if obj is not None and bool(obj.ViewObject.Visibility) != visibility:
                raise AssertionError(f"E2E-2 changed visibility for {name}")

        Gui.runCommand("Std_Undo")
        Gui.updateGui()
        if abs(float(document.ScrewBoss.Placement.Base.z) - 0.5) > 1e-7:
            raise AssertionError("One Undo did not atomically revert the boss correction")
        Gui.runCommand("Std_Redo")
        Gui.updateGui()
        if abs(float(document.ScrewBoss.Placement.Base.z) - 1.5) > 1e-7:
            raise AssertionError("Redo did not restore the corrected boss placement")
        post_redo = rpc(client, "inspect_document", {"doc_name": document.Name})

        report["checks"] = {
            "native_three_component_assembly": True,
            "initial_collision_detected": True,
            "collision_volume": collision[0]["common_volume"],
            "initial_thin_wall_detected": True,
            "exact_native_face_highlighting": True,
            "varset_wall_correction": True,
            "varset_clearance_correction": True,
            "post_fix_audit_valid": True,
            "verified_3mf": True,
            "camera_preserved": True,
            "visibility_preserved": True,
            "single_step_parameter_undo_redo": True,
            "temporary_documents_cleaned": True,
        }
        report["initial_state_revision"] = initial["state_revision"]
        report["corrected_state_revision"] = revision
        report["post_redo_state_revision"] = post_redo["state_revision"]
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
