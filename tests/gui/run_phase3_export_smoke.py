"""Live GUI smoke test for verified manufacturing exports."""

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
from walter_mcp.client import WalterClient  # noqa: E402

DOCUMENT_NAME = "WalterPhase3ExportSmoke"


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

    thread = threading.Thread(target=request, name="walter-export-client", daemon=True)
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
                "object_name": "Box",
                "length": 20,
                "width": 10,
                "height": 5,
            },
        )
        revision = int(created["state_revision"])
        view = Gui.ActiveDocument.ActiveView
        camera_before = view.getCamera()
        with tempfile.TemporaryDirectory(prefix="walter-gui-export-") as directory:
            output_path = Path(directory) / "native-box.step"
            exported = rpc(
                client,
                "export_manufacturing",
                {
                    "doc_name": document.Name,
                    "format": "step",
                    "object_names": ["Box"],
                    "output_path": str(output_path),
                },
            )
            if not exported["verified"] or exported["state_revision"] != revision:
                raise AssertionError("Verified export changed source state")
            if not output_path.is_file() or output_path.stat().st_size == 0:
                raise AssertionError("Verified STEP file was not published")
            if view.getCamera() != camera_before:
                raise AssertionError("Export changed the engineer camera")
            if App.listDocuments().keys() != {document.Name}:
                raise AssertionError("Export left temporary documents open")

        Gui.runCommand("Std_Undo")
        Gui.updateGui()
        if document.getObject("Box") is not None:
            raise AssertionError("Export consumed the native Undo stack")
        Gui.runCommand("Std_Redo")
        Gui.updateGui()
        if document.getObject("Box") is None:
            raise AssertionError("Native Redo did not restore the model")
        report["checks"] = {
            "atomic_step_publish": True,
            "camera_preserved": True,
            "revision_preserved": True,
            "temporary_documents_cleaned": True,
            "undo_stack_preserved": True,
            "verified_round_trip": True,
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


QtCore.QTimer.singleShot(0, run_smoke)
