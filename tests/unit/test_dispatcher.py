from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event, Thread, get_ident
from types import SimpleNamespace
from typing import Any

import pytest

from walter_bridge import __version__ as bridge_version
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
    Partial: bool = False
    restore_count: int = 0
    restored_objects: list[str] = field(default_factory=list)
    observer: Any = None

    def restore(self) -> None:
        self.restore_count += 1
        self.Partial = False
        for name in self.restored_objects:
            if name not in self.objects:
                obj = FakeBox(self, name)
                self.objects[name] = obj
                self.Objects.append(obj)

    def isSaved(self) -> bool:
        return False

    def saveAs(self, file_path: str) -> None:
        path = Path(file_path)
        path.write_bytes(b"FCStd test document")
        self.FileName = str(path)
        self.observer_event(self)

    def getObject(self, name: str) -> Any | None:
        return self.objects.get(name)

    def addObject(self, type_id: str, name: str) -> FakeBody:
        assert type_id == "PartDesign::Body"
        body = FakeBody(self, name)
        self.objects[name] = body
        self.Objects.append(body)
        self.observer_event(body)
        return body

    def removeObject(self, name: str) -> None:
        obj = self.objects.pop(name)
        self.Objects.remove(obj)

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
    def __init__(self, editor: Any = None, active_dialog: Any = False) -> None:
        self.ActiveDocument = FakeGuiDocument(editor)
        self.Control = SimpleNamespace(activeDialog=lambda: active_dialog)
        self.update_count = 0

    def updateGui(self) -> None:
        self.update_count += 1


class FakeGuiDocument:
    def __init__(self, editor: Any) -> None:
        self.editor = editor

    def getInEdit(self) -> Any:
        return self.editor


class FakeApp:
    GuiUp = False

    def __init__(self, document: FakeDocument | None) -> None:
        self.ActiveDocument = document
        self.Console = FakeConsole()
        self._documents = {document.Name: document} if document is not None else {}
        self._observer: Any = None
        self.open_calls: list[str] = []

    def listDocuments(self) -> dict[str, FakeDocument]:
        return dict(self._documents)

    def getDocument(self, name: str) -> FakeDocument:
        return self._documents[name]

    def setActiveDocument(self, name: str) -> None:
        self.ActiveDocument = self._documents[name]

    def openDocument(self, file_path: str) -> FakeDocument:
        self.open_calls.append(file_path)
        path = Path(file_path).expanduser().resolve()
        for existing in self._documents.values():
            if (
                existing.FileName
                and Path(existing.FileName).expanduser().resolve() == path
                and existing.Partial
            ):
                existing.restore()
                self.ActiveDocument = existing
                return existing
        name = path.stem
        if name in self._documents:
            name = f"{name}1"
        document = FakeDocument(Name=name, FileName=str(path))
        self._documents[name] = document
        self.ActiveDocument = document
        document.observer = self._observer
        return document

    def newDocument(self, name: str) -> FakeDocument:
        if name in self._documents:
            raise RuntimeError(f"Document {name!r} already exists")
        document = FakeDocument(Name=name, Label=name)
        self._documents[name] = document
        self.ActiveDocument = document
        document.observer = self._observer
        return document

    def closeDocument(self, name: str) -> None:
        document = self._documents.pop(name)
        if self.ActiveDocument is document:
            self.ActiveDocument = None

    def addDocumentObserver(self, observer: Any) -> None:
        self._observer = observer
        for document in self._documents.values():
            document.observer = observer

    def removeDocumentObserver(self, _observer: Any) -> None:
        self._observer = None
        for document in self._documents.values():
            document.observer = None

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
    assert bridge.active_requests[0]["method"] == "walter.hello"
    assert bridge.active_requests[0]["status"] == "queued"
    assert bridge.active_requests[0]["queued_at"] > 0
    assert bridge.drain() == 1
    assert future.result()["bridge_version"] == bridge_version
    assert bridge.active_requests == []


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
    assert bridge.active_requests[0]["method"] == "create_box"
    assert bridge.active_requests[0]["status"] == "running"
    running = bridge.get_request_status("tracked-request")
    assert running["status"] == "running"
    assert running["bridge_instance_id"] == bridge.bridge_instance_id
    release.set()
    worker.join(2)
    assert future.result()["state_revision"] == 1
    committed = bridge.get_request_status("tracked-request")
    assert committed["status"] == "committed"
    assert committed["state_revision"] == 1
    assert bridge.active_requests == []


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


def test_save_document_as_updates_live_path_in_one_transaction(
    tmp_path: Path,
) -> None:
    bridge, document, gui = dispatcher()
    output_path = tmp_path / "bracket-copy.FCStd"

    result = bridge.execute(
        "save_document_as",
        {
            "expected_revision": 0,
            "output_path": str(output_path),
        },
    )

    assert result["file_path"] == str(output_path)
    assert result["previous_file_path"] == ""
    assert result["doc_name"] == document.Name
    assert result["state_revision"] == 1
    assert document.FileName == str(output_path)
    assert output_path.is_file()
    assert document.open_count == document.commit_count == 1
    assert document.abort_count == 0
    assert gui.update_count == 1


def test_save_document_as_requires_explicit_overwrite(tmp_path: Path) -> None:
    bridge, document, gui = dispatcher()
    output_path = tmp_path / "existing.FCStd"
    output_path.write_bytes(b"existing")

    with pytest.raises(WalterRpcError, match="overwrite=true") as exc_info:
        bridge.execute(
            "save_document_as",
            {
                "expected_revision": 0,
                "output_path": str(output_path),
            },
        )

    assert exc_info.value.error_code == "INVALID_REQUEST"
    assert output_path.read_bytes() == b"existing"
    assert document.FileName == ""
    assert document.open_count == document.abort_count == 1
    assert gui.update_count == 0


def test_open_document_activates_fcstd_without_transaction(tmp_path: Path) -> None:
    bridge, original, gui = dispatcher()
    file_path = tmp_path / "opened.FCStd"
    file_path.write_bytes(b"FCStd test")

    result = bridge.execute("open_document", {"file_path": str(file_path)})

    assert result == {
        "doc_name": "opened",
        "file_path": str(file_path),
        "already_open": False,
        "promoted_from_partial": False,
        "is_partial": False,
        "active_document": "opened",
        "state_revision": 0,
        "console": [],
    }
    assert bridge.app.ActiveDocument.Name == "opened"
    assert bridge.app.ActiveDocument.FileName == str(file_path)
    assert original.FileName == ""
    assert original.open_count == 0
    assert gui.update_count == 1


def test_inspect_document_returns_clean_empty_session_state() -> None:
    bridge = BridgeDispatcher(FakeApp(None), gui=None)
    bridge.revisions.attach(bridge.app)

    assert bridge.execute("inspect_document", {}) == {
        "has_active_document": False,
        "document_name": None,
        "file_path": None,
        "in_edit_mode": False,
        "project_root": None,
        "project_memory_dir": None,
        "state_revision": 0,
    }


def test_inspect_saved_document_scaffolds_project_memory(
    tmp_path: Path,
) -> None:
    file_path = tmp_path / "01_parts" / "Part.FCStd"
    file_path.parent.mkdir()
    file_path.write_bytes(b"saved FCStd")
    document = FakeDocument(FileName=str(file_path))
    bridge = BridgeDispatcher(FakeApp(document), gui=None)
    bridge.revisions.attach(bridge.app)

    result = bridge.execute("inspect_document", {})

    memory_dir = tmp_path / "walter_docs"
    assert result["project_memory_dir"] == str(memory_dir)
    assert (memory_dir / "decisions.json").is_file()
    assert (memory_dir / "DECISIONS.md").is_file()
    assert (memory_dir / "verification.json").is_file()
    assert (memory_dir / "VERIFICATION.md").is_file()
    assert (memory_dir / "handoff.json").is_file()
    assert (memory_dir / "HANDOFF.md").is_file()


def test_create_document_with_explicit_path_saves_and_activates(
    tmp_path: Path,
) -> None:
    app = FakeApp(None)
    bridge = BridgeDispatcher(app, FakeGui())
    bridge.revisions.attach(app)
    output_path = tmp_path / "new-model"

    result = bridge.execute(
        "create_document",
        {"name": "NewModel", "file_path": str(output_path)},
    )

    resolved_path = tmp_path / "new-model.FCStd"
    assert result["status"] == "created"
    assert result["created"] is True
    assert result["document_name"] == "NewModel"
    assert result["file_path"] == str(resolved_path)
    assert result["state_revision"] == 0
    assert app.ActiveDocument.Name == "NewModel"
    assert resolved_path.is_file()
    assert app.ActiveDocument.open_count == app.ActiveDocument.commit_count == 1
    memory_dir = tmp_path / "walter_docs"
    assert (memory_dir / "decisions.json").is_file()
    assert (memory_dir / "DECISIONS.md").is_file()
    assert (memory_dir / "verification.json").is_file()
    assert (memory_dir / "VERIFICATION.md").is_file()
    assert (memory_dir / "handoff.json").is_file()
    assert (memory_dir / "HANDOFF.md").is_file()

    inspected = bridge.execute("inspect_document", {})
    assert inspected["project_memory_dir"] == str(memory_dir)


def test_create_document_dialog_is_unavailable_headless() -> None:
    bridge = BridgeDispatcher(FakeApp(None), gui=None)
    bridge.revisions.attach(bridge.app)

    assert bridge.execute(
        "create_document",
        {"name": "NewModel", "use_file_dialog": True},
    ) == {
        "status": "error",
        "error_code": "GUI_DIALOG_UNAVAILABLE",
        "created": False,
    }


class FakeSignal:
    def __init__(self) -> None:
        self.callbacks: list[Any] = []

    def connect(self, callback: Any) -> None:
        self.callbacks.append(callback)

    def emit(self, value: Any = None) -> None:
        for callback in list(self.callbacks):
            if value is None:
                callback()
            else:
                callback(value)


class FakeFileDialog:
    AcceptSave = object()
    AnyFile = object()
    instances: list[FakeFileDialog] = []

    def __init__(self) -> None:
        self.fileSelected = FakeSignal()
        self.rejected = FakeSignal()
        self.accept_mode: Any = None
        self.file_mode: Any = None
        self.name_filter: str | None = None
        self.suffix: str | None = None
        self.selected_file: str | None = None
        self.opened = False
        self.closed = False
        self.deleted = False
        self.instances.append(self)

    def setAcceptMode(self, value: Any) -> None:
        self.accept_mode = value

    def setFileMode(self, value: Any) -> None:
        self.file_mode = value

    def setNameFilter(self, value: str) -> None:
        self.name_filter = value

    def setDefaultSuffix(self, value: str) -> None:
        self.suffix = value

    def selectFile(self, value: str) -> None:
        self.selected_file = value

    def open(self) -> None:
        self.opened = True

    def close(self) -> None:
        self.closed = True

    def deleteLater(self) -> None:
        self.deleted = True


def gui_dialog_bridge(monkeypatch: pytest.MonkeyPatch) -> tuple[BridgeDispatcher, FakeApp]:
    FakeFileDialog.instances = []
    monkeypatch.setitem(
        sys.modules,
        "PySide",
        SimpleNamespace(
            QtWidgets=SimpleNamespace(QFileDialog=FakeFileDialog),
        ),
    )
    app = FakeApp(None)
    app.GuiUp = True
    bridge = BridgeDispatcher(app, FakeGui())
    bridge.revisions.attach(app)
    return bridge, app


def dialog_params(bridge: BridgeDispatcher) -> dict[str, Any]:
    return {
        "name": "NewModel",
        "use_file_dialog": True,
        "request_id": "create-dialog",
        "deadline_ms": bridge._now_ms() + 1_000_000,
    }


def test_create_document_dialog_accepts_selected_file_without_blocking(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    bridge, app = gui_dialog_bridge(monkeypatch)
    future = bridge.submit("create_document", dialog_params(bridge))

    assert bridge.drain() == 1
    assert not future.done()
    dialog = FakeFileDialog.instances[0]
    assert dialog.opened is True
    assert dialog.name_filter == "FreeCAD Document (*.FCStd)"
    assert dialog.suffix == "FCStd"
    assert dialog.selected_file == "NewModel.FCStd"
    assert bridge.active_requests[0]["status"] == "running"

    output_path = tmp_path / "selected"
    dialog.fileSelected.emit(str(output_path))

    result = future.result()
    assert result["created"] is True
    assert result["file_path"] == f"{output_path}.FCStd"
    assert app.ActiveDocument.Name == "NewModel"
    assert dialog.closed is True
    assert dialog.deleted is True
    assert bridge.active_requests == []


def test_create_document_dialog_cancel_does_not_mutate_app(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bridge, app = gui_dialog_bridge(monkeypatch)
    future = bridge.submit("create_document", dialog_params(bridge))
    bridge.drain()
    dialog = FakeFileDialog.instances[0]

    dialog.rejected.emit()

    assert future.result() == {
        "status": "cancelled_by_user",
        "created": False,
    }
    assert app.listDocuments() == {}
    assert dialog.closed is True
    assert dialog.deleted is True


def test_create_document_dialog_timeout_cleans_up_without_mutation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bridge, app = gui_dialog_bridge(monkeypatch)
    future = bridge.submit("create_document", dialog_params(bridge))
    bridge.drain()
    pending = next(iter(bridge._pending_create_dialogs.values()))
    pending.deadline_ms = 0
    dialog = pending.dialog

    assert bridge.drain() == 1

    with pytest.raises(WalterRpcError) as exc_info:
        future.result()
    assert exc_info.value.error_code == "TIMEOUT_EXCEEDED"
    assert app.listDocuments() == {}
    assert dialog.closed is True
    assert dialog.deleted is True
    assert bridge.active_requests == []


def test_open_document_reuses_already_open_canonical_path(tmp_path: Path) -> None:
    bridge, document, gui = dispatcher()
    file_path = tmp_path / "already-open.FCStd"
    file_path.write_bytes(b"FCStd test")
    document.FileName = str(file_path)

    result = bridge.execute("open_document", {"file_path": str(file_path)})

    assert result["doc_name"] == document.Name
    assert result["already_open"] is True
    assert result["active_document"] == document.Name
    assert result["state_revision"] == 0
    assert len(bridge.app.listDocuments()) == 1
    assert document.open_count == 0
    assert gui.update_count == 1


def test_open_document_resolves_relative_filename_next_to_active_file(
    tmp_path: Path,
) -> None:
    bridge, document, gui = dispatcher()
    current_path = tmp_path / "Mount.FCStd"
    file_path = tmp_path / "Mount - improved.FCStd"
    current_path.write_bytes(b"current")
    file_path.write_bytes(b"improved")
    document.FileName = str(current_path)

    result = bridge.execute(
        "open_document",
        {"file_path": "Mount - improved.FCStd"},
    )

    assert result["file_path"] == str(file_path)
    assert result["active_document"] == "Mount - improved"
    assert bridge.app.ActiveDocument.Name == "Mount - improved"
    assert gui.update_count == 1


def test_activate_document_switches_without_reopening_or_reloading() -> None:
    bridge, original, gui = dispatcher()
    other = FakeDocument(Name="Improved", FileName="/tmp/improved.FCStd")
    bridge.app._documents[other.Name] = other

    result = bridge.execute("activate_document", {"doc_name": "Improved"})

    assert result == {
        "doc_name": "Improved",
        "file_path": "/tmp/improved.FCStd",
        "active_document": "Improved",
        "is_partial": False,
        "promoted_from_partial": False,
        "state_revision": 0,
        "console": [],
    }
    assert bridge.app.ActiveDocument is other
    assert original.open_count == 0
    assert gui.update_count == 1


def test_open_document_rejects_active_edit_mode(tmp_path: Path) -> None:
    _bridge, document, _gui = dispatcher()
    file_path = tmp_path / "opened.FCStd"
    file_path.write_bytes(b"FCStd test")
    gui = FakeGui(editor=object())
    app = FakeApp(document)
    app.GuiUp = True
    bridge = BridgeDispatcher(app, gui)
    bridge.revisions.attach(bridge.app)

    with pytest.raises(WalterRpcError, match="edit mode") as exc_info:
        bridge.execute("open_document", {"file_path": str(file_path)})

    assert exc_info.value.error_code == "BUSY_IN_EDIT_MODE"
    assert bridge.app.ActiveDocument is document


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


def test_query_document_filters_fields_and_paginates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bridge, document, _gui = dispatcher()
    document.addObject("PartDesign::Body", "MainPivotHousing")
    monkeypatch.setattr(
        "walter_bridge.snapshot.semantic_object",
        lambda obj, **_kwargs: {
            "Name": obj.Name,
            "Label": "Rover Params",
            "TypeId": obj.TypeId,
            "Parents": [],
            "Children": ["MainPivotHousing"],
            "properties": {
                "wheelbase": 420.0,
                "Material": "PETG",
            },
            "expressions": [
                {
                    "property": "wheelbase",
                    "expression": "420 mm",
                }
            ],
        },
    )
    params = document.getObject("MainPivotHousing")
    params.Name = "RoverParams"
    params.Label = "Rover Params"
    params.TypeId = "App::VarSet"

    result = bridge.execute(
        "query_document",
        {
            "type_ids": ["App::VarSet"],
            "name_contains": "Rover",
            "fields": ["identity", "properties", "expressions"],
            "property_names": ["wheelbase"],
            "compact": False,
            "offset": 0,
            "limit": 1,
        },
    )

    assert result["document"]["state_revision"] == 1
    assert result["total_count"] == 1
    assert result["returned_count"] == 1
    assert result["objects"] == [
        {
            "Name": "RoverParams",
            "Label": "Rover Params",
            "TypeId": "App::VarSet",
            "untrusted_model_metadata": True,
            "Parents": [],
            "Children": ["MainPivotHousing"],
            "properties": {"wheelbase": 420.0},
            "expressions": [
                {
                    "property": "wheelbase",
                    "expression": "420 mm",
                }
            ],
        }
    ]


def test_query_sub_elements_rejects_invalid_topology_filters() -> None:
    bridge, _document, _gui = dispatcher()

    with pytest.raises(WalterRpcError, match="object_name"):
        bridge.execute("query_sub_elements", {})
    with pytest.raises(WalterRpcError, match="normal_direction"):
        bridge.execute(
            "query_sub_elements",
            {
                "object_name": "Body",
                "min_normal_alignment": 0.5,
            },
        )


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"limit": 0}, "limit"),
        ({"offset": -1}, "offset"),
        ({"fields": ["generated_code"]}, "unsupported"),
        ({"property_names": []}, "property_names"),
    ],
)
def test_query_document_rejects_unbounded_or_unsupported_requests(
    params: dict[str, Any],
    message: str,
) -> None:
    bridge, _document, _gui = dispatcher()

    with pytest.raises(WalterRpcError, match=message):
        bridge.execute("query_document", params)


def test_busy_editor_prevents_transaction() -> None:
    document = FakeDocument()
    app = FakeApp(document)
    app.GuiUp = True
    bridge = BridgeDispatcher(app, FakeGui(editor="Sketch001"))
    bridge.revisions.attach(bridge.app)

    with pytest.raises(WalterRpcError) as exc_info:
        bridge.execute("create_box", {"expected_revision": 0})

    assert exc_info.value.error_code == "BUSY_IN_EDIT_MODE"
    assert document.open_count == 0


def test_passive_assembly_editor_allows_transaction() -> None:
    document = FakeDocument()
    app = FakeApp(document)
    app.GuiUp = True
    assembly_editor = SimpleNamespace(TypeId="AssemblyGui::ViewProviderAssembly")
    bridge = BridgeDispatcher(app, FakeGui(editor=assembly_editor))
    bridge.revisions.attach(app)

    result = bridge.execute("create_box", {"expected_revision": 0})

    assert result["object"]["Name"] == "Box"
    assert document.open_count == 1


def test_assembly_task_dialog_prevents_transaction() -> None:
    document = FakeDocument()
    app = FakeApp(document)
    app.GuiUp = True
    assembly_editor = SimpleNamespace(TypeId="AssemblyGui::ViewProviderAssembly")
    bridge = BridgeDispatcher(
        app,
        FakeGui(editor=assembly_editor, active_dialog=object()),
    )
    bridge.revisions.attach(app)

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
    assert bridge.recent_transactions[-1]["summary"] == "Calculate a live model summary"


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


def test_cleanup_model_tree_hides_and_deletes_explicit_objects() -> None:
    bridge, document, gui = dispatcher()
    reference = document.addObject("PartDesign::Body", "ReferenceMesh")
    temporary = document.addObject("PartDesign::Body", "TempShape")
    datum = document.addObject("PartDesign::Body", "Dimensions")
    expected_revision = bridge.revisions.revision(document)

    result = bridge.execute(
        "cleanup_model_tree",
        {
            "expected_revision": expected_revision,
            "hide_object_names": ["ReferenceMesh", "Dimensions"],
            "delete_object_names": ["TempShape"],
        },
    )

    assert result["hidden_objects"][0]["Name"] == "ReferenceMesh"
    assert result["hidden_objects"][1]["Name"] == "Dimensions"
    assert result["deleted_objects"][0]["Name"] == "TempShape"
    assert reference.ViewObject.Visibility is False
    assert datum.ViewObject.Visibility is False
    assert document.getObject("TempShape") is None
    assert temporary not in document.Objects
    assert document.open_count == document.commit_count == 1
    assert document.abort_count == 0
    assert gui.update_count == 1


def test_cleanup_model_tree_validates_all_objects_before_mutating() -> None:
    bridge, document, gui = dispatcher()
    datum = document.addObject("PartDesign::Body", "DatumPlane")
    expected_revision = bridge.revisions.revision(document)

    with pytest.raises(WalterRpcError, match="were not found") as exc_info:
        bridge.execute(
            "cleanup_model_tree",
            {
                "expected_revision": expected_revision,
                "hide_object_names": ["DatumPlane", "Missing"],
            },
        )

    assert exc_info.value.error_code == "INVALID_REQUEST"
    assert datum.ViewObject.Visibility is True
    assert document.open_count == document.abort_count == 1
    assert document.commit_count == 0
    assert gui.update_count == 0


def test_cleanup_model_tree_restores_visibility_when_mutation_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bridge, document, _gui = dispatcher()
    datum = document.addObject("PartDesign::Body", "DatumPlane")
    document.addObject("PartDesign::Body", "TempShape")
    expected_revision = bridge.revisions.revision(document)

    def fail_remove(_name: str) -> None:
        raise RuntimeError("delete failed")

    monkeypatch.setattr(document, "removeObject", fail_remove)

    with pytest.raises(WalterRpcError, match="delete failed"):
        bridge.execute(
            "cleanup_model_tree",
            {
                "expected_revision": expected_revision,
                "hide_object_names": ["DatumPlane"],
                "delete_object_names": ["TempShape"],
            },
        )

    assert datum.ViewObject.Visibility is True
    assert document.open_count == document.abort_count == 1
    assert document.commit_count == 0


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("import os\n", "rejects Import"),
        ("document.removeObject('Body')\n", "Attribute 'removeObject'"),
        ("document.getObject('Body').ViewObject.Visibility = False\n", "Attribute 'ViewObject'"),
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


def test_query_document_defaults_to_compact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bridge, document, _gui = dispatcher()
    monkeypatch.setattr(
        "walter_bridge.snapshot.semantic_object",
        lambda obj, **_kwargs: {
            "Name": obj.Name,
            "Label": obj.Label,
            "TypeId": obj.TypeId,
            "Parents": [],
            "Children": ["Child"],
            "properties": {"wheelbase": 420.0},
        },
    )
    params = document.addObject("PartDesign::Body", "Params")
    params.TypeId = "App::VarSet"
    params.OutList = [document.addObject("PartDesign::Body", "Child")]

    result = bridge.execute(
        "query_document",
        {
            "type_ids": ["App::VarSet"],
            "fields": ["identity", "properties"],
            "property_names": ["wheelbase"],
        },
    )
    assert result["filters"]["compact"] is True
    assert "Parents" not in result["objects"][0]
    assert "Children" not in result["objects"][0]


def test_inspect_document_delta_tracks_unchanged_added_modified_removed() -> None:
    bridge, document, _gui = dispatcher()
    base = bridge.execute("inspect_document", {})
    base_rev = base["state_revision"]

    unchanged = bridge.execute("inspect_document", {"since_revision": base_rev})
    assert unchanged["delta"] is True
    assert unchanged["changed"] is False
    assert unchanged["added"] == []
    assert unchanged["modified"] == []
    assert unchanged["removed"] == []
    assert "objects" not in unchanged

    # Add an object via create_box
    created = bridge.execute(
        "create_box",
        {"expected_revision": base_rev, "body_name": "Body", "object_name": "Box"},
    )
    rev1 = created["state_revision"]
    delta1 = bridge.execute("inspect_document", {"since_revision": base_rev})
    assert delta1["delta"] is True
    assert delta1["changed"] is True
    assert {item["Name"] for item in delta1["added"]} >= {"Body", "Box"}
    assert delta1["removed"] == []

    # Modify object via human edit
    box = document.getObject("Box")
    box.Length = 25.0
    bridge.revisions.slotChangedObject(box, "Length")
    rev2 = bridge.revisions.revision(document)
    delta2 = bridge.execute("inspect_document", {"since_revision": rev1})
    assert delta2["delta"] is True
    assert delta2["changed"] is True
    assert any(item["Name"] == "Box" for item in delta2["modified"])

    # Remove object via human edit
    document.removeObject("Box")
    bridge.revisions.slotDeletedObject(box)
    delta3 = bridge.execute("inspect_document", {"since_revision": rev2})
    assert delta3["delta"] is True
    assert delta3["changed"] is True
    assert any(item["Name"] == "Box" for item in delta3["removed"])

    # Ahead baseline falls back cleanly
    ahead = bridge.execute("inspect_document", {"since_revision": 9999})
    assert ahead["delta"] is False
    assert ahead["changed"] is True
    assert ahead["delta_fallback_reason"] == "since_revision_ahead"

    # Invalid since_revision rejected
    with pytest.raises(WalterRpcError, match="since_revision"):
        bridge.execute("inspect_document", {"since_revision": -1})


def test_query_document_compact_trimming_and_sketch_dimensions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bridge, document, _gui = dispatcher()
    sketch_obj = document.addObject("PartDesign::Body", "Sketch001")
    sketch_obj.Label = "Sketch001"
    sketch_obj.TypeId = "Sketcher::SketchObject"
    sketch_obj.PropertiesList = []
    sketch_obj.ExpressionEngine = []
    sketch_obj.GeometryCount = 4
    sketch_obj.ConstraintCount = 3
    sketch_obj.FullyConstrained = True
    sketch_obj.DoF = 0
    sketch_obj.Constraints = [
        SimpleNamespace(
            Type="Coincident",
            First=0,
            FirstPos=2,
            Second=1,
            SecondPos=1,
            Third=-2000,
            ThirdPos=0,
            isDriving=True,
            isInVirtualSpace=False,
            isActive=True,
        ),
        SimpleNamespace(
            Type="DistanceX",
            First=0,
            FirstPos=0,
            Second=-2000,
            SecondPos=0,
            Value=42.123456,
            isDriving=True,
            isInVirtualSpace=False,
            isActive=True,
        ),
        SimpleNamespace(
            Type="Horizontal",
            First=0,
            FirstPos=0,
            Second=-2000,
            SecondPos=0,
            isDriving=False,
            isInVirtualSpace=False,
            isActive=True,
        ),
    ]
    sketch_obj.getConstraintName = lambda idx: (
        "width_x" if idx == 1 else ("ref_horiz" if idx == 2 else "")
    )
    sketch_obj.Shape = SimpleNamespace(
        isNull=lambda: False,
        BoundBox=SimpleNamespace(
            XMin=0.0,
            YMin=0.0,
            ZMin=0.0,
            XMax=42.123456,
            YMax=10.0,
            ZMax=0.0,
            XLength=42.123456,
            YLength=10.0,
            ZLength=0.0,
        ),
        Area=0.0,
        Volume=0.0,
        isValid=lambda: True,
        isClosed=lambda: False,
        Solids=[],
        Faces=[],
        Edges=[],
        Vertexes=[],
    )

    compact_res = bridge.execute(
        "query_document",
        {
            "object_names": ["Sketch001"],
            "fields": [
                "identity",
                "properties",
                "expressions",
                "shape",
                "sketch",
                "sketch_dimensions",
            ],
            "compact": True,
        },
    )
    obj = compact_res["objects"][0]
    assert compact_res["untrusted_model_metadata"] is True
    assert obj["untrusted_model_metadata"] is True
    assert "Label" not in obj
    assert "properties" not in obj
    assert "expressions" not in obj
    assert "Parents" not in obj
    assert "x_length" not in obj["shape"]["bounding_box"]
    assert obj["shape"]["bounding_box"]["x_max"] == 42.1235

    c0, c1, c2 = obj["sketch"]["constraints"]
    assert "name" not in c0
    assert "isDriving" not in c0
    assert "isActive" not in c0
    assert "isInVirtualSpace" not in c0
    assert "Third" not in c0
    assert "Second" not in c1
    assert c1["name"] == "width_x"
    assert c2["isDriving"] is False

    assert obj["sketch_dimensions"] == {
        "geometry_count": 4,
        "constraint_count": 3,
        "fully_constrained": True,
        "solver_dof": 0,
        "dimensions": [
            {"index": 1, "type": "DistanceX", "value": 42.1235, "name": "width_x"},
            {"index": 2, "type": "Horizontal", "name": "ref_horiz", "isDriving": False},
        ],
    }

    full_res = bridge.execute(
        "query_document",
        {
            "object_names": ["Sketch001"],
            "fields": ["identity", "properties", "expressions", "shape", "sketch"],
            "compact": False,
        },
    )
    full_obj = full_res["objects"][0]
    assert full_obj["Label"] == "Sketch001"
    assert full_obj["properties"] == {}
    assert full_obj["expressions"] == []
    assert "x_length" in full_obj["shape"]["bounding_box"]
    assert full_obj["sketch"]["constraints"][0]["isDriving"] is True
    assert full_obj["sketch"]["constraints"][0]["name"] is None


def test_query_document_only_with_expressions_filter() -> None:
    bridge, document, _gui = dispatcher()
    plain = document.addObject("PartDesign::Body", "PlainPad")
    plain.TypeId = "PartDesign::Pad"
    plain.ExpressionEngine = []
    driven = document.addObject("PartDesign::Body", "DrivenPad")
    driven.TypeId = "PartDesign::Pad"
    driven.ExpressionEngine = [("Length", "Params.len")]
    other = document.addObject("PartDesign::Body", "OtherExpr")
    other.TypeId = "PartDesign::Pad"
    other.ExpressionEngine = [("Offset", "2 mm")]

    all_expr = bridge.execute(
        "query_document",
        {
            "fields": ["identity", "expressions"],
            "only_with_expressions": True,
        },
    )
    assert all_expr["filters"]["only_with_expressions"] is True
    assert {obj["Name"] for obj in all_expr["objects"]} == {"DrivenPad", "OtherExpr"}

    scoped = bridge.execute(
        "query_document",
        {
            "fields": ["identity", "expressions"],
            "property_names": ["Length"],
            "only_with_expressions": True,
        },
    )
    assert [obj["Name"] for obj in scoped["objects"]] == ["DrivenPad"]


def test_query_document_batch_multi_doc_and_partial_missing() -> None:
    doc_a = FakeDocument("EndCap")
    pad_a = doc_a.addObject("PartDesign::Body", "PadA")
    pad_a.TypeId = "PartDesign::Pad"
    pad_a.ExpressionEngine = [("Length", "3 mm")]
    doc_b = FakeDocument("Tube")
    chamfer_b = doc_b.addObject("PartDesign::Body", "ChamferB")
    chamfer_b.TypeId = "PartDesign::Chamfer"

    class MultiDocApp(FakeApp):
        def __init__(self) -> None:
            super().__init__(doc_a)
            self._docs = {"EndCap": doc_a, "Tube": doc_b}

        def listDocuments(self) -> dict[str, FakeDocument]:
            return dict(self._docs)

        def getDocument(self, name: str) -> FakeDocument:
            return self._docs[name]

    app = MultiDocApp()
    bridge = BridgeDispatcher(app, FakeGui())
    bridge.revisions.attach(app)

    batch = bridge.execute(
        "query_document",
        {
            "queries": [
                {
                    "doc_name": "EndCap",
                    "fields": ["identity", "expressions"],
                    "only_with_expressions": True,
                },
                {"doc_name": "Tube", "fields": ["identity"], "object_names": ["ChamferB"]},
                {"doc_name": "ControlCap", "fields": ["identity"]},
            ]
        },
    )
    assert batch["batch"] is True
    assert batch["untrusted_model_metadata"] is True
    assert batch["query_count"] == 3
    assert batch["results"][0]["document"]["Name"] == "EndCap"
    assert [o["Name"] for o in batch["results"][0]["objects"]] == ["PadA"]
    assert batch["results"][1]["document"]["Name"] == "Tube"
    assert [o["Name"] for o in batch["results"][1]["objects"]] == ["ChamferB"]
    err = batch["results"][2]["error"]
    assert err["error_code"] == "NO_ACTIVE_DOCUMENT"
    assert err["data"]["open_documents"] == ["EndCap", "Tube"]

    with pytest.raises(WalterRpcError, match="cannot be combined"):
        bridge.execute(
            "query_document",
            {"doc_name": "EndCap", "queries": [{"doc_name": "Tube"}]},
        )


def test_resolve_document_no_active_document_includes_open_documents() -> None:
    doc_a = FakeDocument("ControlCap1")
    doc_b = FakeDocument("EndCap")

    class MultiDocApp(FakeApp):
        def listDocuments(self) -> dict[str, FakeDocument]:
            return {"ControlCap1": doc_a, "EndCap": doc_b}

    bridge = BridgeDispatcher(MultiDocApp(doc_a), FakeGui())
    with pytest.raises(WalterRpcError) as exc_info:
        bridge.execute("query_document", {"doc_name": "ControlCap"})
    assert exc_info.value.error_code == "NO_ACTIVE_DOCUMENT"
    assert exc_info.value.data["open_documents"] == ["ControlCap1", "EndCap"]


def test_execute_write_attaches_shape_summary_when_available() -> None:
    bridge, document, _gui = dispatcher()
    created = bridge.execute(
        "create_box",
        {"expected_revision": 0, "body_name": "Body", "object_name": "Box"},
    )
    assert "shape_summary" not in created

    box = document.getObject("Box")
    box.Shape = SimpleNamespace(
        isNull=lambda: False,
        BoundBox=SimpleNamespace(
            XMin=0.0,
            YMin=0.0,
            ZMin=0.0,
            XMax=20.123456,
            YMax=10.0,
            ZMax=5.0,
        ),
        Volume=1006.17281,
        Solids=[object()],
        Faces=[object()] * 6,
        isValid=lambda: True,
    )
    resized = bridge.execute(
        "resize_box",
        {"expected_revision": created["state_revision"], "object_name": "Box", "length": 20.123456},
    )
    assert resized["shape_summary"] == {
        "bounding_box": {
            "x_min": 0.0,
            "y_min": 0.0,
            "z_min": 0.0,
            "x_max": 20.1235,
            "y_max": 10.0,
            "z_max": 5.0,
        },
        "volume": 1006.1728,
        "solid_count": 1,
        "face_count": 6,
        "is_valid": True,
    }


def test_open_document_promotes_already_open_partial_document(tmp_path: Path) -> None:
    bridge, document, gui = dispatcher()
    file_path = tmp_path / "ControlCap.FCStd"
    file_path.write_bytes(b"FCStd test")
    document.Name = "ControlCap1"
    document.Label = "ControlCap"
    document.FileName = str(file_path)
    document.Partial = True
    document.restored_objects = ["PcbMountParams"]
    bridge.app._documents = {"ControlCap1": document}
    bridge.revisions.record_snapshot("ControlCap1", 0, {"Box": {"summary": {}, "fingerprint": "p"}})

    result = bridge.execute("open_document", {"file_path": str(file_path)})

    assert result["doc_name"] == "ControlCap1"
    assert result["already_open"] is True
    assert result["promoted_from_partial"] is True
    assert result["is_partial"] is False
    assert result["active_document"] == "ControlCap1"
    assert result["state_revision"] == 1
    assert document.Partial is False
    assert document.getObject("PcbMountParams") is not None
    assert bridge.revisions.get_snapshot("ControlCap1", 0) is None
    assert bridge.app.open_calls == [str(file_path.resolve())]
    assert gui.update_count == 1


def test_open_document_still_does_not_reload_full_document(tmp_path: Path) -> None:
    bridge, document, gui = dispatcher()
    file_path = tmp_path / "already-open-full.FCStd"
    file_path.write_bytes(b"FCStd test")
    document.FileName = str(file_path)
    document.Partial = False

    result = bridge.execute("open_document", {"file_path": str(file_path)})

    assert result["already_open"] is True
    assert result["promoted_from_partial"] is False
    assert result["is_partial"] is False
    assert bridge.app.open_calls == []
    assert document.restore_count == 0
    assert gui.update_count == 1


def test_activate_document_promotes_partial_document_and_respects_load_partial_false(
    tmp_path: Path,
) -> None:
    bridge, _original, gui = dispatcher()
    part_path = tmp_path / "ControlCap.FCStd"
    part_path.write_bytes(b"FCStd test")
    partial_doc = FakeDocument(
        Name="ControlCap1",
        Label="ControlCap",
        FileName=str(part_path),
        Partial=True,
        restored_objects=["PcbMountParams"],
    )
    bridge.app._documents[partial_doc.Name] = partial_doc

    kept_partial = bridge.execute(
        "activate_document",
        {"doc_name": "ControlCap1", "load_partial": False},
    )
    assert kept_partial["doc_name"] == "ControlCap1"
    assert kept_partial["is_partial"] is True
    assert kept_partial["promoted_from_partial"] is False
    assert partial_doc.Partial is True
    assert bridge.app.open_calls == []

    promoted = bridge.execute("activate_document", {"doc_name": "ControlCap1"})
    assert promoted["doc_name"] == "ControlCap1"
    assert promoted["is_partial"] is False
    assert promoted["promoted_from_partial"] is True
    assert promoted["state_revision"] == 1
    assert partial_doc.Partial is False
    assert partial_doc.getObject("PcbMountParams") is not None
    assert bridge.app.open_calls == [str(part_path.resolve())]
    assert gui.update_count == 2

    with pytest.raises(WalterRpcError, match="load_partial") as exc_info:
        bridge.execute(
            "activate_document",
            {"doc_name": "ControlCap1", "load_partial": "yes"},
        )
    assert exc_info.value.error_code == "INVALID_REQUEST"


def test_write_rejects_partial_document_before_transaction(tmp_path: Path) -> None:
    bridge, document, _gui = dispatcher()
    part_path = tmp_path / "ControlCap.FCStd"
    part_path.write_bytes(b"FCStd test")
    document.FileName = str(part_path)
    document.Partial = True

    with pytest.raises(WalterRpcError, match="partially loaded") as exc_info:
        bridge.execute("create_box", {"expected_revision": 0})

    assert exc_info.value.error_code == "PARTIAL_DOCUMENT"
    assert exc_info.value.data["doc_name"] == document.Name
    assert exc_info.value.data["file_path"] == str(part_path)
    assert exc_info.value.data["recommended_rpc"] == "open_document"
    assert document.open_count == 0


def test_hello_inspect_and_query_expose_partial_document_state(tmp_path: Path) -> None:
    bridge, document, _gui = dispatcher()
    part_path = tmp_path / "ControlCap.FCStd"
    part_path.write_bytes(b"FCStd test")
    document.Name = "ControlCap1"
    document.FileName = str(part_path)
    document.Partial = True
    bridge.app._documents = {"ControlCap1": document}

    hello = bridge.execute("walter.hello", {})
    assert hello["partial_documents"] == ["ControlCap1"]

    inspected = bridge.execute("inspect_document", {"doc_name": "ControlCap1"})
    assert inspected["is_partial"] is True
    assert any(w["code"] == "PARTIAL_DOCUMENT" for w in inspected["tree_hygiene_warnings"])

    queried = bridge.execute("query_document", {"doc_name": "ControlCap1"})
    assert queried["document"]["is_partial"] is True


