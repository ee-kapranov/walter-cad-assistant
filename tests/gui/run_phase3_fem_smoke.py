"""Live FreeCAD GUI smoke test for bounded native FEM analysis."""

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

DOCUMENT_NAME = "WalterPhase3FemSmoke"


def pump_until(thread: threading.Thread, timeout: float = 60.0) -> None:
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
    timeout: float | None = None,
) -> dict[str, Any]:
    result: list[dict[str, Any]] = []
    errors: list[BaseException] = []

    def request() -> None:
        try:
            result.append(client.call(method, params, timeout=timeout))
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=request, name="walter-fem-client", daemon=True)
    thread.start()
    pump_until(thread, timeout=(timeout or 60.0) + 5.0)
    if errors:
        raise errors[0]
    return result[0]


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
        document.UndoMode = 1
        Gui.updateGui()
        bridge.start()
        client = WalterClient(
            port=bridge.bound_port,
            auth_token=bridge.auth_token,
        )

        capabilities = rpc(client, "get_fem_capabilities", {})
        if capabilities["status"] != "available":
            raise AssertionError("Native FEM capabilities are unavailable")

        created = rpc(
            client,
            "create_box",
            {
                "doc_name": document.Name,
                "expected_revision": 0,
                "body_name": "BeamBody",
                "object_name": "Beam",
                "length": 100.0,
                "width": 10.0,
                "height": 10.0,
            },
        )
        revision = int(created["state_revision"])
        Gui.updateGui()
        view = Gui.ActiveDocument.ActiveView
        camera_before = _snapshot_camera(view)
        visibility_before = {
            obj.Name: bool(obj.ViewObject.Visibility)
            for obj in document.Objects
            if getattr(obj, "ViewObject", None) is not None
        }

        solved = rpc(
            client,
            "run_fem_analysis",
            {
                "doc_name": document.Name,
                "expected_revision": revision,
                "object_name": "Beam",
                "fixed_sub_elements": ["Face1"],
                "loads": [
                    {
                        "type": "force",
                        "references": ["Face2"],
                        "force_n": 100.0,
                        "direction_sub_element": "Edge1",
                        "reversed": True,
                    }
                ],
                "youngs_modulus_mpa": 210_000.0,
                "poisson_ratio": 0.3,
                "density_kg_m3": 7_850.0,
                "yield_strength_mpa": 250.0,
                "mesh_size_mm": 5.0,
                "timeout_seconds": 45.0,
                "capture_heatmap": True,
                "analysis_name": "StaticFEM",
            },
            timeout=50.0,
        )
        Gui.updateGui()

        if solved.get("job_status") != "completed":
            raise AssertionError("FEM solve was not completed by the background worker")
        heatmap = solved["heatmap"]
        png = base64.b64decode(heatmap["data_base64"])
        if not png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise AssertionError("FEM heatmap did not contain a PNG image")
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
        if any(
            camera_after.get(field) != camera_before.get(field)
            for field in pose_fields
        ):
            raise AssertionError(
                f"FEM heatmap changed the engineer camera pose\n"
                f"before={camera_before}\nafter={camera_after}"
            )
        for name, visibility in visibility_before.items():
            obj = document.getObject(name)
            if obj is not None and bool(obj.ViewObject.Visibility) != visibility:
                raise AssertionError(f"FEM heatmap changed visibility for {name}")
        if solved["results"]["max_displacement_mm"] <= 0:
            raise AssertionError("FEM solve returned no displacement")
        if solved["results"]["max_von_mises_mpa"] <= 0:
            raise AssertionError("FEM solve returned no von Mises stress")
        if document.getObject("StaticFEM") is None:
            raise AssertionError("Native FEM analysis was not retained")

        Gui.runCommand("Std_Undo")
        Gui.updateGui()
        if document.getObject("StaticFEM") is not None:
            raise AssertionError("One Undo did not remove the complete FEM transaction")
        if document.getObject("Beam") is None:
            raise AssertionError("FEM Undo removed the source geometry")

        Gui.runCommand("Std_Redo")
        Gui.updateGui()
        if document.getObject("StaticFEM") is None:
            raise AssertionError("FEM Undo/Redo did not restore the native analysis")
        report["checks"] = {
            "capabilities": True,
            "background_worker_completed": True,
            "camera_preserved": True,
            "heatmap_png": True,
            "native_result_metrics": True,
            "single_step_undo_redo": True,
            "visibility_preserved": True,
        }
        report["results"] = solved["results"]
        report["heatmap_bytes"] = len(png)
        report["state_revision"] = solved["state_revision"]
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
