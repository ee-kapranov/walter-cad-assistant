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


def test_compact_and_spatial_query_filters(bridge, document) -> None:
    created = bridge.execute(
        "create_box",
        {
            "expected_revision": 0,
            "body_name": "QueryBody",
            "object_name": "QueryBox",
            "length": 40,
            "width": 20,
            "height": 10,
        },
    )
    bridge.execute(
        "create_sketch",
        {
            "expected_revision": created["state_revision"],
            "body_name": "QueryBody",
            "object_name": "QuerySketch",
            "plane": "XY_Plane",
        },
    )

    doc_compact = bridge.execute(
        "query_document",
        {
            "name_patterns": ["QueryBox", "QuerySketch"],
            "type_id_contains": ["Additive", "Sketch"],
            "fields": ["identity", "shape", "sketch_summary"],
            "shape_fields": ["volume"],
            "compact": True,
        },
    )
    assert doc_compact["total_count"] == 2
    by_name = {obj["Name"]: obj for obj in doc_compact["objects"]}
    assert "Parents" not in by_name["QueryBox"]
    assert "Children" not in by_name["QueryBox"]
    assert by_name["QueryBox"]["shape"] == {"volume": 8000.0}
    assert "constraints" not in by_name["QuerySketch"]["sketch_summary"]
    assert by_name["QuerySketch"]["sketch_summary"]["geometry_count"] == 0

    top_faces = bridge.execute(
        "query_sub_elements",
        {
            "object_name": "QueryBox",
            "sub_element_types": ["face"],
            "geometry_types": ["plane"],
            "z_range": [9.5, 10.5],
            "sort_by": "area_desc",
            "compact": True,
        },
    )
    assert top_faces["total_count"] == 1
    assert "Children" not in top_faces["object"]
    assert all(value is not None for value in top_faces["filters"].values())
    assert "min_area" not in top_faces["filters"]
    face = top_faces["sub_elements"][0]
    assert "kind" not in face
    assert face["sub_element"] == "Face6"
    assert face["area"] == 800.0
    assert face["bbox"] == [0.0, 0.0, 10.0, 40.0, 20.0, 10.0]

    assert all(value is not None for value in doc_compact["filters"].values())
    assert "object_names" not in doc_compact["filters"]

    sorted_faces = bridge.execute(
        "query_sub_elements",
        {
            "object_name": "QueryBox",
            "sub_element_types": ["face"],
            "sort_by": "area_desc",
            "compact": True,
            "limit": 2,
        },
    )
    assert sorted_faces["returned_count"] == 2
    assert sorted_faces["sub_elements"][0]["area"] == 800.0
    assert sorted_faces["sub_elements"][1]["area"] == 800.0


def test_delta_inspect_and_default_compact(bridge, document) -> None:
    initial = bridge.execute("inspect_document", {})
    rev0 = initial["state_revision"]

    unchanged = bridge.execute("inspect_document", {"since_revision": rev0})
    assert unchanged["delta"] is True
    assert unchanged["changed"] is False
    assert unchanged["added"] == []
    assert unchanged["modified"] == []
    assert unchanged["removed"] == []

    created = bridge.execute(
        "create_box",
        {
            "expected_revision": rev0,
            "body_name": "DeltaBody",
            "object_name": "DeltaBox",
            "length": 10,
            "width": 10,
            "height": 10,
        },
    )
    rev1 = created["state_revision"]
    delta_add = bridge.execute("inspect_document", {"since_revision": rev0})
    assert delta_add["delta"] is True
    assert delta_add["changed"] is True
    assert any(item["Name"] == "DeltaBox" for item in delta_add["added"])

    resized = bridge.execute(
        "resize_box",
        {
            "expected_revision": rev1,
            "object_name": "DeltaBox",
            "length": 25,
            "width": 10,
            "height": 10,
        },
    )
    rev2 = resized["state_revision"]
    delta_mod = bridge.execute("inspect_document", {"since_revision": rev1})
    assert delta_mod["delta"] is True
    assert delta_mod["changed"] is True
    assert any(item["Name"] == "DeltaBox" for item in delta_mod["modified"])

    default_query = bridge.execute(
        "query_document",
        {"object_names": ["DeltaBox"], "fields": ["identity", "shape"]},
    )
    assert default_query["filters"]["compact"] is True
    assert "Parents" not in default_query["objects"][0]

    default_sub = bridge.execute(
        "query_sub_elements",
        {"object_name": "DeltaBox", "sub_element_types": ["face"], "limit": 2},
    )
    assert default_sub["filters"]["compact"] is True
    assert "Children" not in default_sub["object"]
    assert rev2 > rev1 > rev0


def test_batched_queries_sketch_dimensions_and_write_shape_summary() -> None:
    import FreeCAD

    doc_one = FreeCAD.newDocument("BatchDocOne")
    doc_two = FreeCAD.newDocument("BatchDocTwo")
    bridge = None
    try:
        FreeCAD.setActiveDocument(doc_one.Name)
        bridge = BridgeDispatcher(FreeCAD, None)
        bridge.revisions.attach(FreeCAD)

        created = bridge.execute(
            "create_box",
            {
                "doc_name": doc_one.Name,
                "expected_revision": 0,
                "body_name": "B1",
                "object_name": "BoxOne",
                "length": 20,
                "width": 10,
                "height": 5,
            },
        )
        assert created["shape_summary"]["volume"] == pytest.approx(1000.0)
        assert created["shape_summary"]["solid_count"] == 1
        assert created["shape_summary"]["face_count"] == 6
        assert created["shape_summary"]["is_valid"] is True
        assert created["shape_summary"]["bounding_box"]["x_max"] == pytest.approx(20.0)

        FreeCAD.setActiveDocument(doc_two.Name)
        rev2 = bridge.execute(
            "create_body",
            {"doc_name": doc_two.Name, "expected_revision": 0, "body_name": "B2"},
        )["state_revision"]
        rev2 = bridge.execute(
            "create_sketch",
            {
                "doc_name": doc_two.Name,
                "expected_revision": rev2,
                "body_name": "B2",
                "object_name": "DimSketch",
                "plane": "XY_Plane",
            },
        )["state_revision"]
        bridge.execute(
            "add_sketch_geometry_and_constraints",
            {
                "doc_name": doc_two.Name,
                "expected_revision": rev2,
                "object_name": "DimSketch",
                "geometry": [
                    {"type": "line", "start": [0, 0], "end": [15, 0]},
                ],
                "constraints": [
                    {"type": "horizontal", "geometry": 0},
                    {"type": "distance_x", "geometry": 0, "position": 1, "value": 0},
                    {"type": "distance_y", "geometry": 0, "position": 1, "value": 0},
                    {"type": "length", "geometry": 0, "value": 15.0, "name": "span"},
                ],
            },
        )

        # Compact query omits Label==Name and x_length..z_length
        box_query = bridge.execute(
            "query_document",
            {
                "doc_name": doc_one.Name,
                "object_names": ["BoxOne"],
                "fields": ["identity", "shape"],
            },
        )
        box_item = box_query["objects"][0]
        assert box_item["Label"] == "WALTER Box"
        assert "x_length" not in box_item["shape"]["bounding_box"]

        # Multi-doc batch with sketch_dimensions
        batch = bridge.execute(
            "query_document",
            {
                "queries": [
                    {
                        "doc_name": doc_one.Name,
                        "object_names": ["BoxOne"],
                        "fields": ["identity", "shape"],
                        "shape_fields": ["volume"],
                    },
                    {
                        "doc_name": doc_two.Name,
                        "object_names": ["DimSketch"],
                        "fields": ["identity", "sketch_dimensions"],
                    },
                ]
            },
        )
        assert batch["batch"] is True
        assert batch["query_count"] == 2
        assert batch["results"][0]["objects"][0]["shape"] == {"volume": 1000.0}
        sketch_item = batch["results"][1]["objects"][0]
        assert "Label" not in sketch_item
        dims = sketch_item["sketch_dimensions"]["dimensions"]
        assert [d["type"] for d in dims] == ["DistanceX", "DistanceY", "Distance"]
        assert dims[2]["value"] == pytest.approx(15.0)
        assert dims[2]["name"] == "span"
    finally:
        for name in (doc_one.Name, doc_two.Name):
            if name in FreeCAD.listDocuments():
                FreeCAD.closeDocument(name)
        if bridge is not None:
            bridge.revisions.detach(FreeCAD)


def test_partial_document_detection_guard_and_promotion(tmp_path: Path) -> None:
    params_path = tmp_path / "Params.FCStd"
    part_path = tmp_path / "ControlCap.FCStd"
    asm_path = tmp_path / "Asm.FCStd"

    for name in list(App.listDocuments()):
        App.closeDocument(name)

    bridge = None
    try:
        params_doc = App.newDocument("Params")
        params_vs = params_doc.addObject("App::VarSet", "VarSet")
        params_vs.addProperty("App::PropertyLength", "Wall", "Base", "")
        params_vs.Wall = 2.0
        params_doc.recompute()
        params_doc.saveAs(str(params_path))

        part_doc = App.newDocument("ControlCap")
        part_doc.saveAs(str(part_path))
        mount_vs = part_doc.addObject("App::VarSet", "PcbMountParams")
        mount_vs.addProperty("App::PropertyLength", "MountZ", "Base", "")
        mount_vs.MountZ = 5.0
        box = part_doc.addObject("Part::Box", "Box")
        box.setExpression("Length", "Params#VarSet.Wall * 10")
        box.Width = 10.0
        box.Height = 5.0
        part_doc.recompute()
        part_doc.save()

        asm_doc = App.newDocument("Asm")
        asm_doc.saveAs(str(asm_path))
        link = asm_doc.addObject("App::Link", "CapLink")
        link.LinkedObject = box
        asm_doc.recompute()
        asm_doc.save()

        for name in list(App.listDocuments()):
            App.closeDocument(name)

        # Occupy 'ControlCap' so the external reference loads as suffixed 'ControlCap1'.
        App.newDocument("ControlCap")
        App.openDocument(str(asm_path))

        bridge = BridgeDispatcher(App, gui=None)
        bridge.revisions.attach(App)

        hello = bridge.execute("walter.hello", {})
        assert "ControlCap1" in hello["partial_documents"]

        inspected = bridge.execute("inspect_document", {"doc_name": "ControlCap1"})
        assert inspected["is_partial"] is True
        assert any(w["code"] == "PARTIAL_DOCUMENT" for w in inspected["tree_hygiene_warnings"])
        assert all(obj["Name"] != "PcbMountParams" for obj in inspected["objects"])

        queried = bridge.execute("query_document", {"doc_name": "ControlCap1"})
        assert queried["document"]["is_partial"] is True

        with pytest.raises(WalterRpcError) as exc_info:
            bridge.execute(
                "create_varset",
                {
                    "doc_name": "ControlCap1",
                    "name": "ShouldNotExist",
                    "expected_revision": inspected["state_revision"],
                },
            )
        assert exc_info.value.error_code == "PARTIAL_DOCUMENT"
        assert App.getDocument("ControlCap1").getObject("ShouldNotExist") is None

        promoted = bridge.execute("open_document", {"file_path": str(part_path)})
        assert promoted["doc_name"] == "ControlCap1"
        assert promoted["already_open"] is True
        assert promoted["promoted_from_partial"] is True
        assert promoted["is_partial"] is False
        assert promoted["state_revision"] > inspected["state_revision"]

        cap_doc = App.getDocument("ControlCap1")
        assert cap_doc.Partial is False
        assert cap_doc.getObject("PcbMountParams") is not None

        resized = bridge.execute(
            "set_object_property",
            {
                "doc_name": "ControlCap1",
                "object_name": "Box",
                "property_name": "Width",
                "mode": "value",
                "value": 15.0,
                "expected_revision": promoted["state_revision"],
            },
        )
        assert resized["state_revision"] > promoted["state_revision"]

        asm_live = App.getDocument("Asm")
        asm_live.recompute()
        cap_link = asm_live.getObject("CapLink")
        assert cap_link.LinkedObject.Document.Name == "ControlCap1"
        assert cap_link.LinkedObject.Width.Value == pytest.approx(15.0)
        assert cap_link.LinkedObject.Length.Value == pytest.approx(20.0)

        # Verify activate_document also promotes a PartialDoc in place.
        bridge.revisions.detach(App)
        for name in list(App.listDocuments()):
            App.closeDocument(name)
        App.openDocument(str(asm_path))
        bridge.revisions.attach(App)
        assert "ControlCap" in bridge.execute("walter.hello", {})["partial_documents"]
        activated = bridge.execute("activate_document", {"doc_name": "ControlCap"})
        assert activated["doc_name"] == "ControlCap"
        assert activated["promoted_from_partial"] is True
        assert activated["is_partial"] is False
        assert App.getDocument("ControlCap").getObject("PcbMountParams") is not None
    finally:
        if bridge is not None:
            bridge.revisions.detach(App)
        for name in list(App.listDocuments()):
            App.closeDocument(name)


