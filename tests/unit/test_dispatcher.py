from __future__ import annotations

from dataclasses import dataclass, field
from threading import Event, Thread, get_ident
from typing import Any

import pytest

from walter_bridge.dispatcher import BridgeDispatcher
from walter_bridge.inspector import object_summary
from walter_bridge.protocol import WalterRpcError
from walter_tools.loader import UsageToken


@dataclass
class FakeQuantity:
    Value: float


class FakeViewObject:
    Visibility = True


class FakeBox:
    def __init__(self, document: FakeDocument, name: str) -> None:
        self.Document = document
        self.Name = name
        self.Label = name
        self.TypeId = "PartDesign::AdditiveBox"
        self.State: list[str] = []
        self.Length = FakeQuantity(10.0)
        self.Width = FakeQuantity(10.0)
        self.Height = FakeQuantity(10.0)
        self.ViewObject = FakeViewObject()
        self.InList: list[Any] = []
        self.OutList: list[Any] = []

    def getStatusString(self) -> str:
        return ""


class FakeBody:
    def __init__(self, document: FakeDocument, name: str) -> None:
        self.Document = document
        self.document = document
        self.Name = name
        self.Label = name
        self.TypeId = "PartDesign::Body"
        self.State: list[str] = []
        self.ViewObject = FakeViewObject()
        self.InList: list[Any] = []
        self.OutList: list[Any] = []
        self.Tip: FakeBox | None = None

    def newObject(self, type_id: str, name: str) -> FakeBox:
        assert type_id == "PartDesign::AdditiveBox"
        box = FakeBox(self.document, name)
        self.document.objects[name] = box
        self.document.Objects.append(box)
        self.document.observer_event(box)
        return box

    def getStatusString(self) -> str:
        return ""


@dataclass
class FakeConsole:
    observer: Any | None = None

    def addObserver(self, observer: Any) -> None:
        self.observer = observer

    def removeObserver(self, observer: Any) -> None:
        assert observer is self.observer
        self.observer = None


@dataclass
class FakeDocument:
    Name: str = "Document"
    Label: str = "Document"
    FileName: str = ""
    Objects: list[Any] = field(default_factory=list)
    objects: dict[str, Any] = field(default_factory=dict)
    open_count: int = 0
    commit_count: int = 0
    abort_count: int = 0
    force_recompute_error: bool = False
    observer: Any = None

    def isSaved(self) -> bool:
        return False

    def getObject(self, name: str) -> Any | None:
        return self.objects.get(name)

    def addObject(self, type_id: str, name: str) -> FakeBody:
        assert type_id == "PartDesign::Body"
        body = FakeBody(self, name)
        self.objects[name] = body
        self.Objects.append(body)
        self.observer_event(body)
        return body

    def openTransaction(self, _name: str) -> None:
        self.open_count += 1

    def commitTransaction(self) -> None:
        self.commit_count += 1

    def abortTransaction(self) -> None:
        self.abort_count += 1

    def recompute(self) -> None:
        if self.force_recompute_error:
            box = self.getObject("Box")
            if box is not None:
                box.State = ["Error"]

    def observer_event(self, obj: Any) -> None:
        if self.observer is not None:
            self.observer.slotCreatedObject(obj)


class FakeGui:
    def __init__(self, editor: Any = None) -> None:
        self.ActiveDocument = FakeGuiDocument(editor)
        self.update_count = 0

    def updateGui(self) -> None:
        self.update_count += 1


class FakeGuiDocument:
    def __init__(self, editor: Any) -> None:
        self.editor = editor

    def getInEdit(self) -> Any:
        return self.editor


class FakeApp:
    def __init__(self, document: FakeDocument | None) -> None:
        self.ActiveDocument = document
        self.Console = FakeConsole()
        self._document = document
        self._observer: Any = None

    def listDocuments(self) -> dict[str, FakeDocument]:
        return {self._document.Name: self._document} if self._document else {}

    def getDocument(self, _name: str) -> FakeDocument:
        assert self._document is not None
        return self._document

    def addDocumentObserver(self, observer: Any) -> None:
        self._observer = observer
        if self._document is not None:
            self._document.observer = observer

    def removeDocumentObserver(self, _observer: Any) -> None:
        self._observer = None
        if self._document is not None:
            self._document.observer = None

    def Version(self) -> list[str]:
        return ["1", "1", "4"]


def dispatcher() -> tuple[BridgeDispatcher, FakeDocument, FakeGui]:
    document = FakeDocument()
    gui = FakeGui()
    value = BridgeDispatcher(FakeApp(document), gui)
    value.revisions.attach(value.app)
    return value, document, gui


def test_queued_calls_wait_for_main_thread_drain() -> None:
    bridge, _document, _gui = dispatcher()
    future = bridge.submit("walter.hello", {})

    assert not future.done()
    assert bridge.drain() == 1
    assert future.result()["bridge_version"] == "0.1.0"


def test_expired_write_is_dropped_before_transaction() -> None:
    bridge, document, _gui = dispatcher()
    future = bridge.submit(
        "create_box",
        {
            "expected_revision": 0,
            "request_id": "expired-request",
            "deadline_ms": 1,
        },
    )

    assert bridge.drain() == 1
    with pytest.raises(WalterRpcError) as exc_info:
        future.result()
    assert exc_info.value.error_code == "TIMEOUT_EXCEEDED"
    assert document.open_count == 0
    assert bridge.get_request_status("expired-request")["status"] == "expired"
    assert (
        bridge.get_request_status("expired-request")["error_code"]
        == "EXPIRED_BEFORE_EXECUTION"
    )


def test_request_journal_tracks_running_and_committed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bridge, _document, _gui = dispatcher()
    entered = Event()
    release = Event()
    original = bridge.execute

    def blocked_execute(method: str, params: dict[str, Any]) -> dict[str, Any]:
        entered.set()
        assert release.wait(2)
        return original(method, params)

    monkeypatch.setattr(bridge, "execute", blocked_execute)
    future = bridge.submit(
        "create_box",
        {
            "expected_revision": 0,
            "request_id": "tracked-request",
            "deadline_ms": bridge._now_ms() + 10_000,
        },
    )
    worker = Thread(target=bridge.drain)
    worker.start()
    assert entered.wait(2)
    running = bridge.get_request_status("tracked-request")
    assert running["status"] == "running"
    assert running["bridge_instance_id"] == bridge.bridge_instance_id
    release.set()
    worker.join(2)
    assert future.result()["state_revision"] == 1
    committed = bridge.get_request_status("tracked-request")
    assert committed["status"] == "committed"
    assert committed["state_revision"] == 1


def test_drain_rejects_execution_from_non_main_thread() -> None:
    bridge, _document, _gui = dispatcher()
    bridge._main_thread_id = get_ident() + 1

    with pytest.raises(RuntimeError, match="outside FreeCAD's main thread"):
        bridge.drain()


def test_create_box_is_one_native_atomic_transaction() -> None:
    bridge, document, gui = dispatcher()

    result = bridge.execute(
        "create_box",
        {
            "expected_revision": 0,
            "body_name": "Body",
            "object_name": "Box",
            "length": 20,
            "width": 15,
            "height": 8,
        },
    )

    assert result["object"]["TypeId"] == "PartDesign::AdditiveBox"
    assert document.open_count == document.commit_count == 1
    assert document.abort_count == 0
    assert gui.update_count == 1
    assert result["state_revision"] == 1


def test_revision_mismatch_prevents_transaction() -> None:
    bridge, document, _gui = dispatcher()
    document.addObject("PartDesign::Body", "HumanEdit")

    with pytest.raises(WalterRpcError, match="changed") as exc_info:
        bridge.execute("create_box", {"expected_revision": 0})

    assert exc_info.value.error_code == "REVISION_MISMATCH"
    assert document.open_count == 0


def test_inspection_depth_bounds_parent_and_child_traversal() -> None:
    bridge, document, _gui = dispatcher()
    root = document.addObject("PartDesign::Body", "Root")
    middle = document.addObject("PartDesign::Body", "Middle")
    leaf = document.addObject("PartDesign::Body", "Leaf")
    root.OutList = [middle]
    middle.InList = [root]
    middle.OutList = [leaf]
    leaf.InList = [middle, middle]

    shallow = bridge.execute("inspect_document", {"depth": 1})
    deep = bridge.execute("inspect_document", {"depth": 2})
    by_name_shallow = {item["Name"]: item for item in shallow["objects"]}
    by_name_deep = {item["Name"]: item for item in deep["objects"]}

    assert by_name_shallow["Leaf"]["Parents"] == ["Middle"]
    assert by_name_deep["Leaf"]["Parents"] == ["Middle", "Root"]
    assert by_name_shallow["Root"]["Children"] == ["Middle"]
    assert by_name_deep["Root"]["Children"] == ["Middle", "Leaf"]
    assert object_summary(leaf)["Parents"] == ["Middle"]


def test_busy_editor_prevents_transaction() -> None:
    document = FakeDocument()
    bridge = BridgeDispatcher(FakeApp(document), FakeGui(editor="Sketch001"))
    bridge.revisions.attach(bridge.app)

    with pytest.raises(WalterRpcError) as exc_info:
        bridge.execute("create_box", {"expected_revision": 0})

    assert exc_info.value.error_code == "BUSY_IN_EDIT_MODE"
    assert document.open_count == 0


def test_recompute_failure_aborts_without_advancing_revision() -> None:
    bridge, document, _gui = dispatcher()
    bridge.execute("create_box", {"expected_revision": 0})
    document.force_recompute_error = True

    with pytest.raises(WalterRpcError) as exc_info:
        bridge.execute(
            "resize_box",
            {"expected_revision": 1, "object_name": "Box", "length": 25},
        )

    assert exc_info.value.error_code == "RECOMPUTE_FAILED"
    assert document.abort_count == 1
    assert bridge.revisions.revision(document) == 1


def test_controlled_python_executes_inside_atomic_transaction() -> None:
    bridge, document, gui = dispatcher()

    result = bridge.execute(
        "execute_freecad_python",
        {
            "expected_revision": 0,
            "reason": "Calculate a live model summary",
            "code": "result['object_count'] = len(document.Objects)\n",
        },
    )

    assert result["result"] == {"object_count": 0}
    assert result["reason"] == "Calculate a live model summary"
    assert document.open_count == document.commit_count == 1
    assert document.abort_count == 0
    assert gui.update_count == 1


def test_reusable_tool_runs_inside_atomic_transaction(monkeypatch: pytest.MonkeyPatch) -> None:
    bridge, document, gui = dispatcher()
    token = UsageToken("test_tool", 0, 1)
    received: dict[str, Any] = {}

    def fake_run(**kwargs: Any) -> tuple[dict[str, Any], UsageToken]:
        received.update(kwargs)
        return {"ran": True}, token

    monkeypatch.setattr(bridge.tool_loader, "run", fake_run)
    result = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": 0,
            "tool_id": "test_tool",
            "params": {"value": 1},
        },
    )

    assert result["ran"] is True
    assert "_walter_usage_token" not in result
    assert received["document"] is document
    assert received["freecad_version"] == "1.1.4"
    assert document.open_count == document.commit_count == 1
    assert gui.update_count == 1


def test_reusable_tool_recompute_failure_rolls_back_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bridge, document, _gui = dispatcher()
    token = UsageToken("test_tool", 0, 1)
    rolled_back: list[UsageToken] = []
    document.addObject("PartDesign::Body", "Body").newObject(
        "PartDesign::AdditiveBox",
        "Box",
    )
    document.force_recompute_error = True
    monkeypatch.setattr(
        bridge.tool_loader,
        "run",
        lambda **_kwargs: ({"ran": True}, token),
    )
    monkeypatch.setattr(bridge.tool_loader, "rollback_usage", rolled_back.append)

    with pytest.raises(WalterRpcError) as exc_info:
        bridge.execute(
            "run_reusable_tool",
            {
                "expected_revision": bridge.revisions.revision(document),
                "tool_id": "test_tool",
                "params": {},
            },
        )

    assert exc_info.value.error_code == "RECOMPUTE_FAILED"
    assert rolled_back == [token]
    assert document.abort_count == 1
    assert document.commit_count == 0


def test_fem_analysis_is_one_atomic_transaction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bridge, document, gui = dispatcher()
    received: dict[str, Any] = {}

    def fake_run(
        app: Any,
        analyzed_document: FakeDocument,
        state_revision: int,
        params: dict[str, Any],
        *,
        gui: Any,
    ) -> dict[str, Any]:
        received.update(
            {
                "app": app,
                "document": analyzed_document,
                "state_revision": state_revision,
                "params": params,
                "gui": gui,
            }
        )
        return {"solved": True}

    monkeypatch.setattr("walter_bridge.dispatcher.run_fem_analysis", fake_run)

    result = bridge.execute(
        "run_fem_analysis",
        {
            "expected_revision": 0,
            "object_name": "Beam",
            "fixed_sub_elements": ["Face1"],
            "loads": [],
            "analysis_type": "frequency",
        },
    )

    assert result["solved"] is True
    assert received["document"] is document
    assert received["state_revision"] == 0
    assert received["gui"] is gui
    assert document.open_count == document.commit_count == 1


def test_export_is_read_only_and_allowed_during_active_edit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = FakeDocument()
    bridge = BridgeDispatcher(FakeApp(document), FakeGui(editor="Sketch001"))
    bridge.revisions.attach(bridge.app)
    received: dict[str, Any] = {}

    def fake_export(
        app: Any,
        exported_document: FakeDocument,
        state_revision: int,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        received.update(
            {
                "app": app,
                "document": exported_document,
                "state_revision": state_revision,
                "params": params,
            }
        )
        return {"verified": True, "state_revision": state_revision}

    monkeypatch.setattr("walter_bridge.dispatcher.export_manufacturing", fake_export)

    result = bridge.execute(
        "export_manufacturing",
        {
            "format": "step",
            "object_names": ["Box"],
            "output_path": "/tmp/box.step",
        },
    )

    assert result == {"verified": True, "state_revision": 0}
    assert received["document"] is document
    assert received["params"]["format"] == "step"
    assert document.open_count == document.commit_count == document.abort_count == 0


def test_snapshot_is_read_only_and_allowed_during_active_edit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = FakeDocument()
    bridge = BridgeDispatcher(FakeApp(document), FakeGui(editor="Sketch001"))
    bridge.revisions.attach(bridge.app)
    received: dict[str, Any] = {}

    def fake_snapshot(
        snapshotted_document: FakeDocument,
        state_revision: int,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        received.update(
            {
                "document": snapshotted_document,
                "state_revision": state_revision,
                "params": params,
            }
        )
        return {"state_revision": state_revision}

    monkeypatch.setattr(
        "walter_bridge.dispatcher.export_semantic_snapshot",
        fake_snapshot,
    )

    result = bridge.execute(
        "export_semantic_snapshot",
        {"output_path": "/tmp/model.fcstd.snapshot.json"},
    )

    assert result == {"state_revision": 0}
    assert received["document"] is document
    assert received["state_revision"] == 0
    assert document.open_count == document.commit_count == document.abort_count == 0


def test_techdraw_page_is_one_atomic_transaction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bridge, document, gui = dispatcher()
    received: dict[str, Any] = {}

    def fake_drawing(
        app: Any,
        drawn_document: FakeDocument,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        received.update(
            {
                "app": app,
                "document": drawn_document,
                "params": params,
            }
        )
        return {"page": {"Name": "WALTERDrawing"}}

    monkeypatch.setattr("walter_bridge.dispatcher.create_techdraw_page", fake_drawing)

    result = bridge.execute(
        "create_techdraw_page",
        {"expected_revision": 0, "object_names": ["Box"]},
    )

    assert result["page"]["Name"] == "WALTERDrawing"
    assert received["document"] is document
    assert received["params"]["object_names"] == ["Box"]
    assert document.open_count == document.commit_count == 1
    assert gui.update_count == 1


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("import os\n", "rejects Import"),
        ("document.removeObject('Body')\n", "Attribute 'removeObject'"),
        ("document.saveAs('/tmp/model.FCStd')\n", "Attribute 'saveAs'"),
        ("document.openTransaction('bypass')\n", "Attribute 'openTransaction'"),
        ("App.getDocument('Other')\n", "Name 'App'"),
        ("Gui.doCommand('import os')\n", "Attribute 'doCommand'"),
        ("items = [item for item in range(10)]\n", "rejects ListComp"),
        ("while True:\n    pass\n", "rejects While"),
    ],
)
def test_controlled_python_policy_rejects_unsafe_code(code: str, message: str) -> None:
    bridge, document, _gui = dispatcher()

    with pytest.raises(WalterRpcError, match=message) as exc_info:
        bridge.execute(
            "execute_freecad_python",
            {
                "expected_revision": 0,
                "reason": "Unsafe operation probe",
                "code": code,
            },
        )

    assert exc_info.value.error_code == "INVALID_REQUEST"
    assert document.open_count == document.abort_count == 1
    assert document.commit_count == 0


def test_controlled_python_runtime_failure_aborts_transaction() -> None:
    bridge, document, _gui = dispatcher()

    with pytest.raises(WalterRpcError, match="ValueError") as exc_info:
        bridge.execute(
            "execute_freecad_python",
            {
                "expected_revision": 0,
                "reason": "Exercise failure rollback",
                "code": "int('not-an-integer')\n",
            },
        )

    assert exc_info.value.error_code == "RECOMPUTE_FAILED"
    assert document.open_count == document.abort_count == 1
    assert document.commit_count == 0
