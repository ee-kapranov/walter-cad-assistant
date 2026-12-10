"""Live FreeCAD GUI smoke test for FDM DFM audits and highlighting."""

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
from walter_mcp.client import WalterClient  # noqa: E402

DOCUMENT_NAME = "WalterPhase3DfmSmoke"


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

    thread = threading.Thread(target=request, name="walter-dfm-client", daemon=True)
    thread.start()
    pump_until(thread)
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
        Gui.updateGui()
        bridge.start()
        client = WalterClient(
            port=bridge.bound_port,
            auth_token=bridge.auth_token,
        )
        created = rpc(
            client,
            "create_box",
            {
                "doc_name": document.Name,
                "expected_revision": 0,
                "body_name": "Body",
                "object_name": "ThinBox",
                "length": 10.0,
                "width": 10.0,
                "height": 0.5,
            },
        )
        revision = int(created["state_revision"])
        view = Gui.ActiveDocument.ActiveView
        camera_before = view.getCamera()
        visibility_before = document.ThinBox.ViewObject.Visibility
        object_count_before = len(document.Objects)
        Gui.Selection.clearSelection()

        audit = rpc(
            client,
            "audit_dfm",
            {
                "doc_name": document.Name,
                "object_names": ["ThinBox"],
                "min_wall_thickness": 0.8,
                "max_overhang_angle": 45.0,
                "highlight": True,
            },
        )
        Gui.updateGui()

        if audit["state_revision"] != revision:
            raise AssertionError("DFM audit changed the document revision")
        if view.getCamera() != camera_before:
            raise AssertionError("DFM highlighting changed the engineer camera")
        if document.ThinBox.ViewObject.Visibility != visibility_before:
            raise AssertionError("DFM highlighting changed object visibility")
        if len(document.Objects) != object_count_before:
            raise AssertionError("DFM highlighting changed the document DAG")
        selected = {
            (item.ObjectName, sub_element)
            for item in Gui.Selection.getSelectionEx(document.Name)
            for sub_element in item.SubElementNames
        }
        expected = {
            (item["object_name"], item["sub_element"])
            for item in audit["highlighted"]
        }
        if expected != {("ThinBox", "Face5"), ("ThinBox", "Face6")}:
            raise AssertionError("DFM result did not identify the exact wall faces")
        if not expected.issubset(selected):
            raise AssertionError("DFM findings were not highlighted in FreeCAD")

        Gui.runCommand("Std_Undo")
        Gui.updateGui()
        if document.getObject("Body") is not None or document.getObject("ThinBox") is not None:
            raise AssertionError("DFM audit added an Undo transaction")
        report["checks"] = {
            "camera_preserved": True,
            "exact_face_highlighting": True,
            "revision_preserved": True,
            "undo_stack_preserved": True,
            "visibility_preserved": True,
        }
        report["state_revision"] = revision
        report["violations"] = audit["violations"]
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
