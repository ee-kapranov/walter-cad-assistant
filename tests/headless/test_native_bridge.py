from __future__ import annotations

from pathlib import Path

import FreeCAD as App
import pytest

from walter_bridge.dispatcher import BridgeDispatcher
from walter_bridge.protocol import WalterRpcError


@pytest.fixture
def document():
    name = "WalterHeadlessBridgeTest"
    if name in App.listDocuments():
        App.closeDocument(name)
    value = App.newDocument(name)
    yield value
    if name in App.listDocuments():
        App.closeDocument(name)


@pytest.fixture
def bridge(document):
    dispatcher = BridgeDispatcher(App, gui=None)
    dispatcher.revisions.attach(App)
    yield dispatcher
    dispatcher.revisions.detach(App)


def test_native_box_and_revision_round_trip(bridge, document) -> None:
    created = bridge.execute(
        "create_box",
        {
            "expected_revision": 0,
            "body_name": "Body",
            "object_name": "Box",
            "length": 20,
            "width": 10,
            "height": 5,
        },
    )

    assert document.Body.TypeId == "PartDesign::Body"
    assert document.Box.TypeId == "PartDesign::AdditiveBox"
    assert document.Box.Shape.isValid()
    assert created["state_revision"] == 1

    resized = bridge.execute(
        "resize_box",
        {
            "expected_revision": created["state_revision"],
            "object_name": "Box",
            "length": 25,
        },
    )
    assert document.Box.Length.Value == pytest.approx(25)
    assert resized["state_revision"] == 2

    inspected = bridge.execute("inspect_document", {"depth": 2})
    assert inspected["active_body"] == "Body"
    assert inspected["state_revision"] == 2
    assert any(obj["Name"] == "Box" for obj in inspected["objects"])


def test_revision_guard_preserves_human_edit(bridge, document) -> None:
    bridge.execute("create_box", {"expected_revision": 0})
    human = document.addObject("PartDesign::Body", "HumanBody")
    human.Label = "Human addition"

    with pytest.raises(WalterRpcError) as exc_info:
        bridge.execute(
            "resize_box",
            {"expected_revision": 1, "object_name": "Box", "length": 11},
        )

    assert exc_info.value.error_code == "REVISION_MISMATCH"
    assert document.getObject("HumanBody") is human
    assert document.Box.Length.Value == pytest.approx(10)


def test_save_as_and_open_live_document(
    bridge,
    document,
    tmp_path: Path,
) -> None:
    saved_path = tmp_path / "saved.FCStd"
    saved = bridge.execute(
        "save_document_as",
        {
            "expected_revision": 0,
            "output_path": str(saved_path),
        },
    )

    assert document.FileName == str(saved_path)
    assert saved_path.is_file()
    assert saved["state_revision"] == 1

    source_path = tmp_path / "source.FCStd"
    source = App.newDocument("WalterOpenSource")
    source.saveAs(str(source_path))
    App.closeDocument(source.Name)

    opened = bridge.execute("open_document", {"file_path": str(source_path)})
    try:
        assert opened["doc_name"] in App.listDocuments()
        assert opened["already_open"] is False
        assert Path(opened["file_path"]).is_file()
        assert App.ActiveDocument.Name == opened["doc_name"]
    finally:
        if opened["doc_name"] in App.listDocuments():
            App.closeDocument(opened["doc_name"])
