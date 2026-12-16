"""Phase 5 GUI smoke test for native Assembly solving."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT)]

import FreeCAD as App  # noqa: E402
import FreeCADGui as Gui  # noqa: E402
import JointObject  # noqa: E402
from PySide import QtCore, QtWidgets  # noqa: E402

from walter_bridge.dispatcher import BridgeDispatcher  # noqa: E402
from walter_bridge.server import WalterBridgeServer  # noqa: E402
from walter_mcp.client import WalterClient  # noqa: E402

DOCUMENT_NAME = "WalterPhase5NativeStability"


def pump(thread: threading.Thread) -> None:
    deadline = time.monotonic() + 30
    application = QtCore.QCoreApplication.instance()
    while thread.is_alive() and time.monotonic() < deadline:
        if application is not None:
            application.processEvents()
        Gui.updateGui()
        time.sleep(0.001)
    thread.join()


def rpc(client: WalterClient, method: str, params: dict[str, Any]) -> dict[str, Any]:
    result: list[dict[str, Any]] = []
    errors: list[BaseException] = []

    def request() -> None:
        try:
            result.append(client.call(method, params))
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=request, daemon=True)
    thread.start()
    pump(thread)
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
        {"expected_revision": revision, **params},
    )
    return result, int(result["state_revision"])


def run_smoke() -> None:
    report: dict[str, Any] = {"checks": {}}
    exit_code = 0
    bridge: WalterBridgeServer | None = None
    client: WalterClient | None = None
    document = None
    try:
        if DOCUMENT_NAME in App.listDocuments():
            App.closeDocument(DOCUMENT_NAME)
        document = App.newDocument(DOCUMENT_NAME)
        first = document.addObject("PartDesign::Body", "FirstBody")
        first_box = first.newObject("PartDesign::AdditiveBox", "FirstBox")
        first_box.Length = first_box.Width = first_box.Height = 10
        first.Tip = first_box
        second = document.addObject("PartDesign::Body", "SecondBody")
        second_box = second.newObject("PartDesign::AdditiveBox", "SecondBox")
        second_box.Length = second_box.Width = second_box.Height = 10
        second.Tip = second_box
        document.recompute()

        dispatcher = BridgeDispatcher(App, Gui)
        bridge = WalterBridgeServer(dispatcher, port=0)
        bridge.start()
        client = WalterClient(
            port=bridge.bound_port,
            auth_token=bridge.auth_token,
        )
        revision = 0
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
                "component_name": "FirstBody",
                "object_name": "FirstLink",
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

        grounded = document.Joints.newObject("App::FeaturePython", "Grounded")
        JointObject.GroundedJoint(grounded, document.FirstLink)
        document.SecondLink.Placement = App.Placement(
            App.Vector(30, 0, 0),
            App.Rotation(),
        )
        document.recompute()
        revision = rpc(client, "inspect_document", {"doc_name": document.Name})[
            "state_revision"
        ]

        before = list(document.SecondLink.Placement.Base)
        joint, revision = write(
            client,
            revision,
            "add_assembly_joint",
            {
                "assembly_name": "Assembly",
                "object_name": "FixedJoint",
                "joint_type": "Fixed",
                "references": [
                    {"object_name": "FirstLink", "sub_element": "Vertex1"},
                    {"object_name": "SecondLink", "sub_element": "Vertex1"},
                ],
                "solve_assembly": True,
            },
        )
        after = list(document.SecondLink.Placement.Base)
        if not joint["solver_invoked"]:
            raise AssertionError("Native Assembly solver was not invoked")
        if joint["solver"]["solved"] is not True:
            raise AssertionError(f"Native Assembly solve failed: {joint['solver']}")
        if before == after:
            raise AssertionError(
                "Solved Assembly did not update a component placement: "
                f"body={list(document.SecondBody.Placement.Base)} "
                f"link={list(document.SecondLink.Placement.Base)} result={joint}"
            )
        if joint["placement_delta"]["SecondLink"]["translation"] == [0.0, 0.0, 0.0]:
            raise AssertionError("Placement delta did not report the solver movement")
        if joint["solver"]["placement_converged"] is not True:
            raise AssertionError(
                f"Native Assembly solver did not report constrained convergence: "
                f"{joint['solver']}"
            )
        document.recompute()
        report["checks"] = {
            "solver_invoked": True,
            "solver_succeeded": True,
            "component_moved": True,
            "placement_converged": True,
            "placement_delta_reported": True,
            "native_single_solids": (
                len(document.FirstBody.Shape.Solids)
                == len(document.SecondBody.Shape.Solids)
                == 1
            ),
        }
        report["solver"] = joint["solver"]
        report["placement_delta"] = joint["placement_delta"]
        report["state_revision"] = revision
    except BaseException as exc:
        exit_code = 1
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["traceback"] = traceback.format_exc()
    finally:
        if client is not None:
            client.close()
        if bridge is not None:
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
