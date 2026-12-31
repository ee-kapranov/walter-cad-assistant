from __future__ import annotations

import math
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import FreeCAD as App
import Part
import pytest

from walter_bridge.dispatcher import BridgeDispatcher


@pytest.fixture
def bridge_session() -> Iterator[tuple[BridgeDispatcher, Any]]:
    name = "WalterSpatialSensorsTest"
    if name in App.listDocuments():
        App.closeDocument(name)
    document = App.newDocument(name)
    bridge = BridgeDispatcher(App, gui=None)
    bridge.revisions.attach(App)
    try:
        yield bridge, document
    finally:
        bridge.revisions.detach(App)
        if name in App.listDocuments():
            App.closeDocument(name)


def _add_rect_sketch(body: Any, name: str, width: float, height: float) -> Any:
    sk = body.newObject("Sketcher::SketchObject", name)
    xy = next(f for f in body.Origin.OriginFeatures if f.Name.startswith("XY_Plane"))
    sk.AttachmentSupport = [(xy, "")]
    sk.MapMode = "FlatFace"
    sk.addGeometry(Part.LineSegment(App.Vector(0, 0, 0), App.Vector(width, 0, 0)))
    sk.addGeometry(Part.LineSegment(App.Vector(width, 0, 0), App.Vector(width, height, 0)))
    sk.addGeometry(Part.LineSegment(App.Vector(width, height, 0), App.Vector(0, height, 0)))
    sk.addGeometry(Part.LineSegment(App.Vector(0, height, 0), App.Vector(0, 0, 0)))
    return sk


def test_spatial_frames_plane_basis_and_link_placement(
    bridge_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = bridge_session
    part = document.addObject("App::Part", "PartContainer")
    part.Placement = App.Placement(
        App.Vector(100.0, 0.0, 0.0),
        App.Rotation(App.Vector(0.0, 0.0, 1.0), 90.0),
    )
    body = document.addObject("PartDesign::Body", "BracketBody")
    part.addObject(body)
    body.Placement = App.Placement(App.Vector(10.0, 0.0, 0.0), App.Rotation())

    sk = _add_rect_sketch(body, "BaseSketch", 20.0, 10.0)
    pad = body.newObject("PartDesign::Pad", "BasePad")
    pad.Profile = sk
    pad.Length = 5.0

    datum = body.newObject("PartDesign::Plane", "TopDatum")
    xy = next(f for f in body.Origin.OriginFeatures if f.Name.startswith("XY_Plane"))
    datum.AttachmentSupport = [(xy, "")]
    datum.MapMode = "FlatFace"
    datum.AttachmentOffset = App.Placement(App.Vector(0.0, 0.0, 5.0), App.Rotation())

    varset = document.addObject("App::VarSet", "Params")
    varset.addProperty("App::PropertyLength", "Width", "Dims").Width = 20.0

    link = document.addObject("App::Link", "LinkInPart")
    link.LinkedObject = body
    part.addObject(link)
    link.Placement = App.Placement(App.Vector(0.0, 50.0, 0.0), App.Rotation())
    document.recompute()

    rev_before = bridge.revisions.revision(document)

    q_obj = bridge.execute(
        "query_document",
        {
            "object_names": [
                "BracketBody",
                "BasePad",
                "BaseSketch",
                "TopDatum",
                "Params",
                "LinkInPart",
            ],
            "fields": ["identity", "spatial", "plane_basis"],
            "coordinate_space": "object_shape",
            "compact": False,
        },
    )
    by_name = {item["Name"]: item for item in q_obj["objects"]}

    # plane_basis only appears on Sketcher::SketchObject and PartDesign::Plane
    assert "plane_basis" in by_name["BaseSketch"]
    assert "plane_basis" in by_name["TopDatum"]
    assert "plane_basis" not in by_name["BasePad"]
    assert "plane_basis" not in by_name["Params"]

    sk_basis = by_name["BaseSketch"]["plane_basis"]
    assert sk_basis["origin_body_local"] == pytest.approx([0.0, 0.0, 0.0], abs=1e-4)
    assert sk_basis["origin_world"] == pytest.approx([100.0, 10.0, 0.0], abs=1e-4)
    assert sk_basis["local_x_world"] == pytest.approx([0.0, 1.0, 0.0], abs=1e-4)
    assert sk_basis["local_y_world"] == pytest.approx([-1.0, 0.0, 0.0], abs=1e-4)
    assert sk_basis["normal_world"] == pytest.approx([0.0, 0.0, 1.0], abs=1e-4)
    assert sk_basis["support"][0] == xy.Name

    dt_basis = by_name["TopDatum"]["plane_basis"]
    assert dt_basis["origin_body_local"] == pytest.approx([0.0, 0.0, 5.0], abs=1e-4)
    assert dt_basis["origin_world"] == pytest.approx([100.0, 10.0, 5.0], abs=1e-4)

    # Compare object_shape vs body_local vs world on BracketBody
    q_local = bridge.execute(
        "query_document",
        {
            "object_names": ["BracketBody"],
            "fields": ["spatial"],
            "coordinate_space": "body_local",
        },
    )["objects"][0]["spatial"]
    q_world = bridge.execute(
        "query_document",
        {
            "object_names": ["BracketBody"],
            "fields": ["spatial"],
            "coordinate_space": "world",
        },
    )["objects"][0]["spatial"]
    q_shape = by_name["BracketBody"]["spatial"]

    assert q_shape["bounding_box"]["x_min"] == pytest.approx(10.0, abs=1e-3)
    assert q_local["bounding_box"]["x_min"] == pytest.approx(0.0, abs=1e-3)
    assert q_world["bounding_box"]["x_min"] == pytest.approx(90.0, abs=1e-3)
    assert q_world["bounding_box"]["x_max"] == pytest.approx(100.0, abs=1e-3)
    assert q_world["bounding_box"]["y_min"] == pytest.approx(10.0, abs=1e-3)
    assert q_world["bounding_box"]["y_max"] == pytest.approx(30.0, abs=1e-3)

    # LinkInPart world bbox must reflect PartContainer's 90° Z rotation + (100, 0, 0) offset
    # and LinkInPart's (0, 50, 0) placement (local body bbox is [0..20, 0..10, 0..5]
    # or body.Placement (10,0,0) depending on FreeCAD Link shape; check exact gp * shape!).
    link_world = by_name["LinkInPart"]["spatial"]["world_bounding_box"]
    link_shape_copy = link.Shape.copy()
    link_shape_copy.Placement = part.getGlobalPlacement().multiply(link.Placement)
    exp_box = link_shape_copy.BoundBox
    assert link_world["x_min"] == pytest.approx(exp_box.XMin, abs=1e-3)
    assert link_world["x_max"] == pytest.approx(exp_box.XMax, abs=1e-3)
    assert link_world["y_min"] == pytest.approx(exp_box.YMin, abs=1e-3)
    assert link_world["y_max"] == pytest.approx(exp_box.YMax, abs=1e-3)

    # query_sub_elements in object_shape vs body_local vs world
    se_shape = bridge.execute(
        "query_sub_elements",
        {
            "object_name": "BracketBody",
            "sub_element_types": ["face"],
            "geometry_types": ["plane"],
            "coordinate_space": "object_shape",
            "compact": False,
        },
    )
    se_local = bridge.execute(
        "query_sub_elements",
        {
            "object_name": "BracketBody",
            "sub_element_types": ["face"],
            "geometry_types": ["plane"],
            "coordinate_space": "body_local",
            "compact": False,
        },
    )
    se_world = bridge.execute(
        "query_sub_elements",
        {
            "object_name": "BracketBody",
            "sub_element_types": ["face"],
            "geometry_types": ["plane"],
            "coordinate_space": "world",
            "compact": False,
        },
    )
    assert se_shape["coordinate_space"] == "object_shape"
    assert se_local["coordinate_space"] == "body_local"
    assert se_world["coordinate_space"] == "world"

    shape_xmin = min(item["bounding_box"]["x_min"] for item in se_shape["sub_elements"])
    local_xmin = min(item["bounding_box"]["x_min"] for item in se_local["sub_elements"])
    world_xmin = min(item["bounding_box"]["x_min"] for item in se_world["sub_elements"])
    assert shape_xmin == pytest.approx(10.0, abs=1e-3)
    assert local_xmin == pytest.approx(0.0, abs=1e-3)
    assert world_xmin == pytest.approx(90.0, abs=1e-3)

    assert bridge.revisions.revision(document) == rev_before


def test_trimmed_face_and_cylinder_normals_across_coordinate_spaces(
    bridge_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = bridge_session
    part = document.addObject("App::Part", "RotPart")
    part.Placement = App.Placement(
        App.Vector(0.0, 0.0, 0.0),
        App.Rotation(App.Vector(0.0, 1.0, 0.0), 90.0),
    )
    body = document.addObject("PartDesign::Body", "PlateBody")
    part.addObject(body)
    sk = _add_rect_sketch(body, "PlateSk", 20.0, 10.0)
    pad = body.newObject("PartDesign::Pad", "PlatePad")
    pad.Profile = sk
    pad.Length = 5.0

    hole_sk = body.newObject("Sketcher::SketchObject", "HoleSk")
    xy = next(f for f in body.Origin.OriginFeatures if f.Name.startswith("XY_Plane"))
    hole_sk.AttachmentSupport = [(xy, "")]
    hole_sk.MapMode = "FlatFace"
    hole_sk.addGeometry(Part.Circle(App.Vector(10.0, 5.0, 0.0), App.Vector(0.0, 0.0, 1.0), 3.0))
    pocket = body.newObject("PartDesign::Pocket", "HolePocket")
    pocket.Profile = hole_sk
    pocket.Type = "ThroughAll"
    pocket.Reversed = True
    document.recompute()

    rev_before = bridge.revisions.revision(document)

    local_faces = bridge.execute(
        "query_sub_elements",
        {
            "object_name": "PlateBody",
            "sub_element_types": ["face"],
            "coordinate_space": "body_local",
            "compact": False,
        },
    )["sub_elements"]
    top_local = [
        f
        for f in local_faces
        if f["geometry_type"] == "plane"
        and abs(f["bounding_box"]["z_min"] - 5.0) < 1e-4
        and abs(f["bounding_box"]["z_max"] - 5.0) < 1e-4
    ]
    assert len(top_local) == 1
    assert top_local[0]["geometry"]["normal"] == pytest.approx([0.0, 0.0, 1.0], abs=1e-4)

    cyl_local = [f for f in local_faces if f["geometry_type"] == "cylinder"]
    assert len(cyl_local) == 1
    cyl_n = cyl_local[0]["geometry"]["normal"]
    assert math.isclose(sum(c * c for c in cyl_n), 1.0, abs_tol=1e-6)
    assert abs(cyl_n[2]) < 1e-4

    world_faces = bridge.execute(
        "query_sub_elements",
        {
            "object_name": "PlateBody",
            "sub_element_types": ["face"],
            "coordinate_space": "world",
            "compact": False,
        },
    )["sub_elements"]
    top_world = next(f for f in world_faces if f["sub_element"] == top_local[0]["sub_element"])
    # Rotated +90° around Y maps +Z normal to +X normal.
    assert top_world["geometry"]["normal"] == pytest.approx([1.0, 0.0, 0.0], abs=1e-4)
    assert bridge.revisions.revision(document) == rev_before


def test_audit_geometry_measure_pairs_and_selection_distance(
    bridge_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = bridge_session
    box_a = document.addObject("Part::Box", "BoxA")
    box_a.Length = 10.0
    box_a.Width = 10.0
    box_a.Height = 4.0

    box_b = document.addObject("Part::Box", "BoxB")
    box_b.Length = 10.0
    box_b.Width = 10.0
    box_b.Height = 4.0
    box_b.Placement = App.Placement(App.Vector(0.0, 0.0, 4.25), App.Rotation())
    document.recompute()

    # Locate exact facing faces and one perpendicular side face.
    top_a_idx = next(
        i
        for i, f in enumerate(box_a.Shape.Faces, 1)
        if abs(f.BoundBox.ZMin - 4.0) < 1e-4 and abs(f.BoundBox.ZMax - 4.0) < 1e-4
    )
    bot_b_idx = next(
        i
        for i, f in enumerate(box_b.Shape.Faces, 1)
        if abs(f.BoundBox.ZMin - 4.25) < 1e-4 and abs(f.BoundBox.ZMax - 4.25) < 1e-4
    )
    side_a_idx = next(
        i
        for i, f in enumerate(box_a.Shape.Faces, 1)
        if abs(f.BoundBox.XMin - 10.0) < 1e-4 and abs(f.BoundBox.XMax - 10.0) < 1e-4
    )

    # Also test rotated body inside App::Part
    part = document.addObject("App::Part", "MovedPart")
    part.Placement = App.Placement(App.Vector(50.0, 0.0, 0.0), App.Rotation())
    body = document.addObject("PartDesign::Body", "MovedBody")
    part.addObject(body)
    sk = _add_rect_sketch(body, "MovedSk", 10.0, 10.0)
    pad = body.newObject("PartDesign::Pad", "MovedPad")
    pad.Profile = sk
    pad.Length = 4.0
    document.recompute()

    rev_before = bridge.revisions.revision(document)
    audit = bridge.execute(
        "audit_geometry",
        {
            "object_names": ["BoxA", "BoxB", "MovedBody"],
            "measure_pairs": [
                {
                    "first": {"object_name": "BoxA", "sub_element": f"Face{top_a_idx}"},
                    "second": {"object_name": "BoxB", "sub_element": f"Face{bot_b_idx}"},
                },
                {
                    "first": {"object_name": "BoxA", "sub_element": f"Face{side_a_idx}"},
                    "second": {"object_name": "BoxB", "sub_element": f"Face{bot_b_idx}"},
                },
                {
                    "first": {"object_name": "BoxA"},
                    "second": {"object_name": "MovedBody"},
                },
                {
                    "first": {"object_name": "BoxA", "sub_element": "Edge1"},
                    "second": {"object_name": "BoxB", "sub_element": "Edge1"},
                },
            ],
        },
    )
    dm = audit["distance_measurements"]
    assert len(dm) == 4
    assert dm[0]["distance_mm"] == pytest.approx(0.25, abs=1e-4)
    assert dm[0]["normal_angle_deg"] == pytest.approx(180.0, abs=1e-2)
    assert dm[0]["parallel"] is True

    assert dm[1]["distance_mm"] == pytest.approx(0.25, abs=1e-4)
    assert dm[1]["normal_angle_deg"] == pytest.approx(90.0, abs=1e-2)
    assert dm[1]["parallel"] is False

    # BoxA x=[0,10], MovedBody world x=[50,60] -> gap 40.0 mm
    assert dm[2]["distance_mm"] == pytest.approx(40.0, abs=1e-4)
    assert math.isfinite(dm[3]["distance_mm"])

    # Fake Gui.Selection with two real FreeCAD face selections
    fake_gui = SimpleNamespace(
        ActiveDocument=SimpleNamespace(Document=document),
        Selection=SimpleNamespace(
            getSelectionEx=lambda _name: [
                SimpleNamespace(Object=box_a, SubElementNames=[f"Face{top_a_idx}"]),
                SimpleNamespace(Object=box_b, SubElementNames=[f"Face{bot_b_idx}"]),
            ]
        ),
    )
    bridge_gui = BridgeDispatcher(App, gui=fake_gui)
    bridge_gui.revisions = bridge.revisions
    sel = bridge_gui.execute("get_selection", {"coordinate_space": "world"})
    assert sel["selection"][0]["owner_body"] is None
    assert sel["selection"][0]["world_bounding_box"]["z_min"] == pytest.approx(4.0, abs=1e-4)
    assert sel["selection_distance"]["distance_mm"] == pytest.approx(0.25, abs=1e-4)
    assert sel["selection_distance"]["parallel"] is True

    # Body-local selection check
    fake_gui_body = SimpleNamespace(
        ActiveDocument=SimpleNamespace(Document=document),
        Selection=SimpleNamespace(
            getSelectionEx=lambda _name: [
                SimpleNamespace(Object=body, SubElementNames=[]),
            ]
        ),
    )
    bridge_gui.gui = fake_gui_body
    sel_body = bridge_gui.execute("get_selection", {"coordinate_space": "body_local"})
    assert sel_body["selection"][0]["owner_body"] == "MovedBody"
    assert sel_body["selection"][0]["body_local_bounding_box"]["x_min"] == pytest.approx(
        0.0, abs=1e-4
    )
    assert sel_body["selection"][0]["world_bounding_box"]["x_min"] == pytest.approx(
        50.0, abs=1e-4
    )

    assert bridge.revisions.revision(document) == rev_before
