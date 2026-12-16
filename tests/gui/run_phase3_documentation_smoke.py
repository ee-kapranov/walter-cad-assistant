"""Live GUI smoke test for semantic snapshots and native TechDraw pages."""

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

DOCUMENT_NAME = "WalterPhase3DocumentationSmoke"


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

    thread = threading.Thread(target=request, name="walter-documentation-client", daemon=True)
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
        source_visibility = bool(document.Box.ViewObject.Visibility)
        with tempfile.TemporaryDirectory(prefix="walter-gui-docs-") as directory:
            output_path = Path(directory) / "model.fcstd.snapshot.json"
            first = rpc(
                client,
                "export_semantic_snapshot",
                {
                    "doc_name": document.Name,
                    "output_path": str(output_path),
                },
            )
            first_bytes = output_path.read_bytes()
            second = rpc(
                client,
                "export_semantic_snapshot",
                {
                    "doc_name": document.Name,
                    "output_path": str(output_path),
                    "overwrite": True,
                },
            )
            if first_bytes != output_path.read_bytes() or first["sha256"] != second["sha256"]:
                raise AssertionError("Semantic snapshot output was not deterministic")
            if first["state_revision"] != revision or second["state_revision"] != revision:
                raise AssertionError("Semantic snapshot changed the document revision")
        if view.getCamera() != camera_before:
            raise AssertionError("Snapshot changed the engineer camera")

        drawing = rpc(
            client,
            "create_techdraw_page",
            {
                "doc_name": document.Name,
                "expected_revision": revision,
                "object_names": ["Box"],
            },
        )
        if len(drawing["projection_group"]["views"]) != 3:
            raise AssertionError("TechDraw page did not create three views")
        if len(drawing["dimensions"]) != 3:
            raise AssertionError("TechDraw page did not create three dimensions")
        if view.getCamera() != camera_before:
            raise AssertionError("TechDraw creation changed the engineer camera")
        if bool(document.Box.ViewObject.Visibility) != source_visibility:
            raise AssertionError("TechDraw creation changed source visibility")

        Gui.runCommand("Std_Undo")
        Gui.updateGui()
        if document.getObject(drawing["page"]["Name"]) is not None:
            raise AssertionError("TechDraw transaction did not undo in one step")
        if document.getObject("Box") is None:
            raise AssertionError("TechDraw Undo removed source geometry")
        Gui.runCommand("Std_Redo")
        Gui.updateGui()
        if document.getObject(drawing["page"]["Name"]) is None:
            raise AssertionError("TechDraw Redo did not restore the drawing")
        with tempfile.TemporaryDirectory(prefix="walter-gui-techdraw-") as directory:
            pdf_path = Path(directory) / "bracket.pdf"
            exported = rpc(
                client,
                "export_techdraw_pdf",
                {
                    "doc_name": document.Name,
                    "page_name": drawing["page"]["Name"],
                    "output_path": str(pdf_path),
                    "overwrite": True,
                },
            )
            if not exported["verified"] or not pdf_path.read_bytes().startswith(b"%PDF"):
                raise AssertionError("TechDraw GUI PDF export was not verified")
            if not exported["layout"]["valid"]:
                raise AssertionError("TechDraw PDF export skipped the layout guard")
        report["checks"] = {
            "camera_preserved": True,
            "deterministic_snapshot": True,
            "linked_dimensions": True,
            "revision_preserved_by_snapshot": True,
            "single_step_undo_redo": True,
            "source_visibility_preserved": True,
            "three_view_projection": True,
        }
        report["state_revision"] = int(drawing["state_revision"])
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
