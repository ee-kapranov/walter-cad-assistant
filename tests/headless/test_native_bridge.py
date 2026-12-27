from __future__ import annotations

import struct
import zlib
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

    queried = bridge.execute(
        "query_document",
        {
            "object_names": ["Box"],
            "fields": ["identity", "properties", "shape"],
            "property_names": ["Length"],
            "limit": 1,
        },
    )
    assert queried["document"]["state_revision"] == 2
    assert queried["total_count"] == 1
    assert queried["objects"][0]["properties"]["Length"] == {
        "value": 25.0,
        "unit": "mm",
    }
    assert queried["objects"][0]["shape"]["volume"] == pytest.approx(1250.0)

    top_faces = bridge.execute(
        "query_sub_elements",
        {
            "object_name": "Box",
            "sub_element_types": ["face"],
            "geometry_types": ["plane"],
            "normal_direction": [0, 0, 1],
            "min_normal_alignment": 0.999,
            "limit": 10,
        },
    )
    assert top_faces["total_count"] == 1
    assert top_faces["sub_elements"][0]["sub_element"] == "Face6"
    assert top_faces["sub_elements"][0]["area"] == pytest.approx(250.0)
    assert top_faces["sub_elements"][0]["normal_alignment"] == pytest.approx(1.0)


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


def test_attach_reference_image_is_revision_safe(
    bridge,
    document,
    tmp_path: Path,
) -> None:
    image_path = tmp_path / "rectified.png"
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    image_path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00\xff"))
        + chunk(b"IEND", b"")
    )

    attached = bridge.execute(
        "attach_reference_image",
        {
            "expected_revision": 0,
            "image_path": str(image_path),
            "plane": "XY",
            "width_mm": 210,
            "height_mm": 297,
            "origin_offset_mm": [10, 20, 30],
            "transparency": 60,
        },
    )

    image = document.getObject("OscarReferenceImage")
    assert image.TypeId == "Image::ImagePlane"
    assert Path(image.ImageFile).name == image_path.name
    assert image.XSize.Value == pytest.approx(210)
    assert image.YSize.Value == pytest.approx(297)
    assert [image.Placement.Base.x, image.Placement.Base.y, image.Placement.Base.z] == [
        115,
        168.5,
        30,
    ]
    assert attached["pixel_dimensions"] == [1, 1]
    assert attached["placement_origin_mm"] == [115.0, 168.5, 30.0]
    assert attached["state_revision"] == 1

    image_path.write_bytes(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    )
    with pytest.raises(WalterRpcError, match="could not be decoded"):
        bridge.execute(
            "attach_reference_image",
            {
                "expected_revision": 1,
                "image_path": str(image_path),
                "plane": "XY",
                "width_mm": 210,
                "height_mm": 297,
                "origin_offset_mm": [0, 0, 0],
                "object_name": "BrokenReference",
            },
        )
    assert document.getObject("BrokenReference") is None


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


def test_create_document_from_empty_session_saves_fcstd(
    document,
    tmp_path: Path,
) -> None:
    App.closeDocument(document.Name)
    bridge = BridgeDispatcher(App, gui=None)
    bridge.revisions.attach(App)
    output_path = tmp_path / "native-empty-session"

    try:
        empty = bridge.execute("inspect_document", {})
        assert empty == {
            "has_active_document": False,
            "document_name": None,
            "file_path": None,
            "in_edit_mode": False,
            "project_root": None,
            "project_memory_dir": None,
            "state_revision": 0,
        }

        created = bridge.execute(
            "create_document",
            {
                "name": "WalterCreatedDocument",
                "file_path": str(output_path),
            },
        )

        resolved_path = tmp_path / "native-empty-session.FCStd"
        assert created["created"] is True
        assert created["document_name"] == "WalterCreatedDocument"
        assert created["file_path"] == str(resolved_path)
        assert created["state_revision"] == 0
        assert App.ActiveDocument.Name == "WalterCreatedDocument"
        assert resolved_path.is_file()
        memory_dir = tmp_path / "walter_docs"
        assert (memory_dir / "decisions.json").is_file()
        assert (memory_dir / "DECISIONS.md").is_file()
        assert (memory_dir / "verification.json").is_file()
        assert (memory_dir / "VERIFICATION.md").is_file()

        inspected = bridge.execute("inspect_document", {})
        assert inspected["project_memory_dir"] == str(memory_dir)
    finally:
        if "WalterCreatedDocument" in App.listDocuments():
            App.closeDocument("WalterCreatedDocument")
        bridge.revisions.detach(App)
