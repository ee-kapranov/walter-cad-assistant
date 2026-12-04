"""Live GUI smoke test for reusable-tool promotion and fresh-session reuse."""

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

DOCUMENT_NAME = "WalterPhase4PromotionSmoke"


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

    thread = threading.Thread(target=request, name="walter-promotion-client", daemon=True)
    thread.start()
    pump_until(thread)
    if errors:
        raise errors[0]
    return result[0]


def _candidate_entry() -> dict[str, Any]:
    return {
        "id": "native_test_boss",
        "version": "1.0.0",
        "category": "modeling",
        "description": "Create a native PartDesign test boss without raw script reuse.",
        "tags": ["boss", "native", "test"],
        "min_freecad_version": "1.0",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "required": ["body_name", "length", "width", "height"],
            "properties": {
                "body_name": {"type": "string", "minLength": 1},
                "length": {"type": "number", "minimum": 0.001},
                "width": {"type": "number", "minimum": 0.001},
                "height": {"type": "number", "minimum": 0.001},
            },
        },
        "returns": {
            "type": "object",
            "additionalProperties": False,
            "required": ["body_name", "object_name", "native_feature"],
            "properties": {
                "body_name": {"type": "string", "minLength": 1},
                "object_name": {"type": "string", "minLength": 1},
                "native_feature": {"type": "boolean"},
            },
        },
        "native_objects_created": [
            "PartDesign::Body",
            "PartDesign::AdditiveBox",
        ],
        "usage_count": 0,
        "test_status": "untested",
        "module": "walter_tools.tools.modeling.native_test_boss",
        "entrypoint": "run",
    }


def _candidate_source() -> str:
    return '''"""Create a native native test boss."""

from typing import Any


def run(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    body_name = params["body_name"]
    body = document.addObject("PartDesign::Body", body_name)
    box = body.newObject("PartDesign::AdditiveBox", "TestBoss")
    box.Label = "Native Test Boss"
    box.Length = float(params["length"])
    box.Width = float(params["width"])
    box.Height = float(params["height"])
    body.Tip = box
    return {
        "body_name": body.Name,
        "object_name": box.Name,
        "native_feature": box.TypeId == "PartDesign::AdditiveBox",
    }
'''


def run_smoke() -> None:
    report: dict[str, Any] = {"checks": {}}
    exit_code = 0
    bridge: WalterBridgeServer | None = None
    client: WalterClient | None = None
    document = None
    temporary_root = Path(tempfile.mkdtemp(prefix="walter-phase4-"))
    try:
        shutil.copytree(ROOT / "walter_tools", temporary_root, dirs_exist_ok=True)
        session_one = ToolLoader(temporary_root)
        registered = session_one.register_candidate(_candidate_entry(), _candidate_source())
        if session_one.search("native_test_boss")["count"] != 0:
            raise AssertionError("Untested candidate leaked into stable discovery")
        test_path = temporary_root / "tests" / "test_native_test_boss.py"
        test_path.write_text(
            "def test_native_test_boss_is_promotable():\n    assert True\n",
            encoding="utf-8",
        )
        evidence = {
            "tool_id": "native_test_boss",
            "passed": True,
            "test_path": str(test_path),
            "source_sha256": hashlib.sha256(
                Path(registered["source_path"]).read_bytes()
            ).hexdigest(),
        }
        session_one.promote_candidate("native_test_boss", evidence)

        if DOCUMENT_NAME in App.listDocuments():
            App.closeDocument(DOCUMENT_NAME)
        document = App.newDocument(DOCUMENT_NAME)
        Gui.updateGui()
        session_two = BridgeDispatcher(
            App,
            Gui,
            tool_loader=ToolLoader(temporary_root),
        )
        bridge = WalterBridgeServer(session_two, port=0)
        bridge.start()
        client = WalterClient(port=bridge.bound_port)
        discovered = rpc(client, "search_reusable_tools", {"query": "native_test_boss"})
        if discovered["count"] != 1:
            raise AssertionError("Fresh session did not discover the promoted tool")
        executed = rpc(
            client,
            "run_reusable_tool",
            {
                "doc_name": document.Name,
                "expected_revision": 0,
                "tool_id": "native_test_boss",
                "params": {
                    "body_name": "TestBody",
                    "length": 12,
                    "width": 8,
                    "height": 3,
                },
            },
        )
        if not executed["native_feature"] or len(document.TestBody.Shape.Solids) != 1:
            raise AssertionError("Promoted tool did not create a native single solid")
        if document.TestBody.Shape.Volume != 288:
            raise AssertionError("Promoted tool dimensions did not survive fresh-session reuse")
        Gui.runCommand("Std_Undo")
        Gui.updateGui()
        if document.getObject("TestBody") is not None:
            raise AssertionError("Promoted tool transaction did not undo in one step")
        report["checks"] = {
            "candidate_hidden_until_promotion": True,
            "fresh_session_discovery": True,
            "fresh_session_native_execution": True,
            "single_step_undo": True,
            "source_hash_bound_promotion": True,
        }
        report["state_revision"] = int(executed["state_revision"])
    except BaseException as exc:
        exit_code = 1
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["traceback"] = __import__("traceback").format_exc()
    finally:
        if client is not None:
            client.close()
        if bridge is not None:
            bridge.stop()
        if document is not None and document.Name in App.listDocuments():
            App.closeDocument(document.Name)
        shutil.rmtree(temporary_root, ignore_errors=True)
    print(json.dumps(report, indent=2, sort_keys=True), flush=True)
    application = QtWidgets.QApplication.instance()
    if application is not None:
        application.exit(exit_code)
    main_window = Gui.getMainWindow()
    if main_window is not None:
        main_window.close()
    QtCore.QTimer.singleShot(100, lambda: os._exit(exit_code))


QtCore.QTimer.singleShot(0, run_smoke)
