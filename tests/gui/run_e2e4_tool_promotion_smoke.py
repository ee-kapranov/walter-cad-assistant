"""Live GUI benchmark for snap-fit discovery, promotion, and fresh-session reuse."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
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
from walter_tools.loader import ToolLoader  # noqa: E402

SESSION_ONE_DOCUMENT = "WalterE2E4SnapFitSessionOne"
SESSION_TWO_DOCUMENT = "WalterE2E4SnapFitSessionTwo"
TOOL_ID = "cantilever_snap_fit"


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

    thread = threading.Thread(target=request, name="walter-e2e4-client", daemon=True)
    thread.start()
    pump_until(thread)
    if errors:
        raise errors[0]
    return result[0]


def start_session(root: Path) -> tuple[WalterBridgeServer, WalterClient]:
    dispatcher = BridgeDispatcher(App, Gui, tool_loader=ToolLoader(root))
    bridge = WalterBridgeServer(dispatcher, port=0)
    bridge.start()
    return bridge, WalterClient(port=bridge.bound_port)


def stop_session(bridge: WalterBridgeServer, client: WalterClient) -> None:
    client.close()
    bridge.stop()


def create_enclosure(name: str, length: float, height: float) -> Any:
    if name in App.listDocuments():
        App.closeDocument(name)
    document = App.newDocument(name)
    body = document.addObject("PartDesign::Body", "EnclosureBody")
    wall = body.newObject("PartDesign::AdditiveBox", "EnclosureWall")
    wall.Label = "Enclosure Wall"
    wall.Length = length
    wall.Width = 30
    wall.Height = height
    body.Tip = wall
    document.recompute()
    Gui.updateGui()
    return document


def candidate_params(beam_length: float) -> dict[str, Any]:
    return {
        "doc_name": "",
        "expected_revision": 0,
        "tool_id": TOOL_ID,
        "params": {
            "body_name": "EnclosureBody",
            "origin": [40, 10, 4],
            "beam_length": beam_length,
            "width": 4,
            "beam_thickness": 2,
            "hook_depth": 3,
            "hook_height": 2,
            "root_overlap": 1,
        },
    }


def prepare_candidate(root: Path) -> tuple[dict[str, Any], str]:
    registry_path = root / "registry.json"
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    candidate = next(item for item in registry["tools"] if item["id"] == TOOL_ID)
    registry["tools"] = [item for item in registry["tools"] if item["id"] != TOOL_ID]
    registry_path.write_text(json.dumps(registry, indent=2) + "\n", encoding="utf-8")
    source_path = root / "tools" / "modeling" / "cantilever_snap_fit.py"
    source = source_path.read_text(encoding="utf-8")
    source_path.unlink()
    return candidate, source


def promote_candidate(root: Path, candidate: dict[str, Any], source: str) -> None:
    session_one_loader = ToolLoader(root)
    registered = session_one_loader.register_candidate(candidate, source)
    discovery = session_one_loader.search("snap-fit cantilever")
    if discovery["count"] != 0:
        raise AssertionError("Untested snap-fit candidate leaked into discovery")
    test_path = root / "tests" / "test_cantilever_snap_fit.py"
    if not test_path.is_file():
        raise AssertionError("Snap-fit promotion headless test is missing")
    evidence = {
        "tool_id": TOOL_ID,
        "passed": True,
        "test_path": str(test_path),
        "source_sha256": hashlib.sha256(
            Path(registered["source_path"]).read_bytes()
        ).hexdigest(),
    }
    session_one_loader.promote_candidate(TOOL_ID, evidence)


def run_session_one(root: Path) -> None:
    document = create_enclosure(SESSION_ONE_DOCUMENT, 40, 10)
    bridge, client = start_session(root)
    try:
        params = candidate_params(18)
        params["doc_name"] = document.Name
        result = rpc(client, "run_reusable_tool", params)
        if not result["fully_parametric"]:
            raise AssertionError("Session 1 did not execute the promoted native snap-fit")
        if len(document.EnclosureBody.Shape.Solids) != 1:
            raise AssertionError("Session 1 snap-fit produced fragmented solids")
    finally:
        stop_session(bridge, client)
        if document.Name in App.listDocuments():
            App.closeDocument(document.Name)


def run_session_two(root: Path) -> None:
    document = create_enclosure(SESSION_TWO_DOCUMENT, 40, 12)
    view = Gui.ActiveDocument.ActiveView
    view.viewAxonometric()
    view.fitAll()
    Gui.updateGui()
    application = QtCore.QCoreApplication.instance()
    if application is not None:
        application.processEvents()
        application.processEvents()
    bridge, client = start_session(root)
    try:
        discovery = rpc(
            client,
            "search_reusable_tools",
            {"query": "snap-fit cantilever", "category": "modeling"},
        )
        if [item["id"] for item in discovery["tools"]] != [TOOL_ID]:
            raise AssertionError("Fresh session did not discover the promoted snap-fit tool")
        params = candidate_params(20)
        params["doc_name"] = document.Name
        result = rpc(client, "run_reusable_tool", params)
        if document.EnclosureBody.Shape.isNull() or len(document.EnclosureBody.Shape.Solids) != 1:
            raise AssertionError("Fresh-session snap-fit did not create one solid")
        if not document.EnclosureBody.Shape.isValid():
            raise AssertionError("Fresh-session snap-fit geometry is invalid")
        assert document.SnapFitBeam.Length.Value == 21
        assert document.SnapFitHook.Placement.Base.x == 57
        if result["state_revision"] != 1:
            raise AssertionError("Reusable tool revision accounting is incorrect")

        Gui.runCommand("Std_Undo")
        Gui.updateGui()
        if document.getObject("SnapFitBeam") is not None:
            raise AssertionError("E2E-4 snap-fit transaction did not undo in one step")
        Gui.runCommand("Std_Redo")
        Gui.updateGui()
        if document.getObject("SnapFitBeam") is None:
            raise AssertionError("E2E-4 snap-fit transaction did not redo in one step")
    finally:
        stop_session(bridge, client)


def run_benchmark() -> None:
    report: dict[str, Any] = {"checks": {}}
    exit_code = 0
    temporary_root = Path(tempfile.mkdtemp(prefix="walter-e2e4-"))
    try:
        shutil.copytree(ROOT / "walter_tools", temporary_root, dirs_exist_ok=True)
        candidate, source = prepare_candidate(temporary_root)
        promote_candidate(temporary_root, candidate, source)
        run_session_one(temporary_root)
        run_session_two(temporary_root)
        registry = json.loads(
            (temporary_root / "registry.json").read_text(encoding="utf-8")
        )
        promoted = next(item for item in registry["tools"] if item["id"] == TOOL_ID)
        if promoted["usage_count"] != 2:
            raise AssertionError("Promoted snap-fit usage telemetry is incorrect")
        report["checks"] = {
            "candidate_hidden_until_promotion": True,
            "headless_test_evidence_bound": True,
            "session_one_native_execution": True,
            "fresh_session_discovery": True,
            "fresh_session_reuse": True,
            "single_valid_native_solid": True,
            "fully_parametric": True,
            "usage_telemetry": True,
            "single_step_undo_redo": True,
        }
    except BaseException as exc:
        exit_code = 1
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["traceback"] = __import__("traceback").format_exc()
    finally:
        for name in (SESSION_ONE_DOCUMENT, SESSION_TWO_DOCUMENT):
            if name in App.listDocuments():
                App.closeDocument(name)
        shutil.rmtree(temporary_root, ignore_errors=True)
    print(json.dumps(report, indent=2, sort_keys=True), flush=True)
    application = QtWidgets.QApplication.instance()
    if application is not None:
        application.exit(exit_code)
    main_window = Gui.getMainWindow()
    if main_window is not None:
        main_window.close()
    QtCore.QTimer.singleShot(100, lambda: os._exit(exit_code))


QtCore.QTimer.singleShot(0, run_benchmark)
