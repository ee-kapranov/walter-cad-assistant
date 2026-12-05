from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import FreeCAD as App
import pytest

from walter_bridge.dispatcher import BridgeDispatcher
from walter_bridge.protocol import WalterRpcError


@pytest.fixture
def dfm_session() -> Iterator[tuple[BridgeDispatcher, Any]]:
    name = "WalterDfmTest"
    if name in App.listDocuments():
        App.closeDocument(name)
    document = App.newDocument(name)
    dispatcher = BridgeDispatcher(App, gui=None)
    dispatcher.revisions.attach(App)
    try:
        yield dispatcher, document
    finally:
        dispatcher.revisions.detach(App)
        if name in App.listDocuments():
            App.closeDocument(name)


def test_native_dfm_audit_reports_thin_wall_and_overhang_read_only(
    dfm_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = dfm_session
    created = bridge.execute(
        "create_box",
        {
            "expected_revision": 0,
            "body_name": "Body",
            "object_name": "ThinBox",
            "length": 10.0,
            "width": 10.0,
            "height": 0.5,
        },
    )
    revision = int(created["state_revision"])
    shape_before = {
        "volume": document.ThinBox.Shape.Volume,
        "x_length": document.ThinBox.Shape.BoundBox.XLength,
        "y_length": document.ThinBox.Shape.BoundBox.YLength,
        "z_length": document.ThinBox.Shape.BoundBox.ZLength,
        "face_count": len(document.ThinBox.Shape.Faces),
    }
    object_count = len(document.Objects)

    result = bridge.execute(
        "audit_dfm",
        {
            "doc_name": document.Name,
            "object_names": ["ThinBox"],
            "min_wall_thickness": 0.8,
            "max_overhang_angle": 45.0,
        },
    )

    assert result["state_revision"] == revision
    assert bridge.revisions.revision(document) == revision
    assert len(document.Objects) == object_count
    assert {
        "volume": document.ThinBox.Shape.Volume,
        "x_length": document.ThinBox.Shape.BoundBox.XLength,
        "y_length": document.ThinBox.Shape.BoundBox.YLength,
        "z_length": document.ThinBox.Shape.BoundBox.ZLength,
        "face_count": len(document.ThinBox.Shape.Faces),
    } == shape_before
    assert [(item["code"], item["measured"]) for item in result["violations"]] == [
        ("MAX_OVERHANG_ANGLE", pytest.approx(90.0)),
        ("MIN_WALL_THICKNESS", pytest.approx(0.5)),
    ]
    wall = result["violations"][1]
    assert wall["sub_elements"] == ["Face5", "Face6"]
    assert result["highlighted"] == []
    assert result["valid"] is False

    with pytest.raises(WalterRpcError, match="GUI"):
        bridge.execute(
            "audit_dfm",
            {
                "doc_name": document.Name,
                "object_names": ["ThinBox"],
                "highlight": True,
            },
        )


def test_native_cnc_audit_reports_concave_vertical_edges_read_only(
    dfm_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = dfm_session
    body = document.addObject("PartDesign::Body", "Body")
    stock = body.newObject("PartDesign::AdditiveBox", "Stock")
    stock.Length = 20.0
    stock.Width = 20.0
    stock.Height = 10.0
    stock.Label = "CNC Stock"
    document.recompute()

    convex_result = bridge.execute(
        "audit_dfm",
        {
            "doc_name": document.Name,
            "object_names": ["Stock"],
            "process": "cnc",
            "min_internal_corner_radius": 2.0,
        },
    )
    assert convex_result["violations"] == []
    assert convex_result["valid"] is True

    pocket = body.newObject("PartDesign::SubtractiveBox", "Pocket")
    pocket.Length = 10.0
    pocket.Width = 10.0
    pocket.Height = 6.0
    pocket.Placement.Base = App.Vector(5.0, 5.0, 4.0)
    pocket.Label = "Square Pocket"
    document.recompute()
    revision = bridge.revisions.revision(document)
    shape_before = {
        "volume": pocket.Shape.Volume,
        "face_count": len(pocket.Shape.Faces),
        "edge_count": len(pocket.Shape.Edges),
        "hash": pocket.Shape.hashCode(),
    }
    object_count = len(document.Objects)

    result = bridge.execute(
        "audit_dfm",
        {
            "doc_name": document.Name,
            "object_names": ["Pocket"],
            "process": "cnc",
            "min_internal_corner_radius": 2.0,
        },
    )

    assert result["rules"] == {
        "min_internal_corner_radius": 2.0,
        "max_tool_reach": 50.0,
        "interference_threshold": 0.05,
    }
    assert result["state_revision"] == revision
    assert bridge.revisions.revision(document) == revision
    assert len(document.Objects) == object_count
    assert {
        "volume": pocket.Shape.Volume,
        "face_count": len(pocket.Shape.Faces),
        "edge_count": len(pocket.Shape.Edges),
        "hash": pocket.Shape.hashCode(),
    } == shape_before
    assert result["violation_count"] == 4
    assert {item["code"] for item in result["violations"]} == {
        "MIN_INTERNAL_CORNER_RADIUS"
    }
    assert all(
        item["sub_elements"][0].startswith("Edge")
        and item["measured"] == 0.0
        and item["threshold"] == 2.0
        for item in result["violations"]
    )

    deep_result = bridge.execute(
        "audit_dfm",
        {
            "doc_name": document.Name,
            "object_names": ["Pocket"],
            "process": "cnc",
            "min_internal_corner_radius": 0.0,
            "max_tool_reach": 5.0,
        },
    )
    assert [(item["code"], item["sub_elements"]) for item in deep_result["violations"]] == [
        ("MAX_TOOL_REACH", ["Face11"]),
    ]
    assert deep_result["violations"][0]["measured"] == pytest.approx(6.0)


def test_native_cnc_audit_verifies_stock_allowance_read_only(
    dfm_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = dfm_session
    stock_body = document.addObject("PartDesign::Body", "StockBody")
    stock = stock_body.newObject("PartDesign::AdditiveBox", "RawStock")
    stock.Length = 20.0
    stock.Width = 20.0
    stock.Height = 10.0
    document.recompute()

    work_body = document.addObject("PartDesign::Body", "FinishedBody")
    finished = work_body.newObject("PartDesign::AdditiveBox", "FinishedPart")
    finished.Length = 18.0
    finished.Width = 18.0
    finished.Height = 8.0
    finished.Placement.Base = App.Vector(1.0, 1.0, 1.0)
    document.recompute()
    revision = bridge.revisions.revision(document)
    state_before = {
        "finished_hash": finished.Shape.hashCode(),
        "stock_hash": stock.Shape.hashCode(),
        "object_count": len(document.Objects),
    }
    request = {
        "doc_name": document.Name,
        "object_names": ["FinishedPart"],
        "process": "cnc",
        "stock_object_name": "RawStock",
        "stock_allowance": 1.0,
        "min_internal_corner_radius": 0.0,
        "max_tool_reach": 0.0,
    }

    exact = bridge.execute("audit_dfm", request)
    assert exact["valid"] is True
    assert exact["violation_count"] == 0
    assert set(exact["stock"]["geometry"]["objects"][0]) >= {
        "Name",
        "Label",
        "valid_geometry",
    }
    assert exact["rules"]["stock_allowance"] == 1.0
    assert bridge.revisions.revision(document) == revision

    insufficient = bridge.execute(
        "audit_dfm",
        {**request, "stock_allowance": 1.001},
    )
    allowance = next(
        item
        for item in insufficient["violations"]
        if item["code"] == "MIN_STOCK_ALLOWANCE"
    )
    assert allowance["minimum_side"] == "-x"
    assert allowance["measured"] == pytest.approx(1.0)
    assert allowance["margins"] == {
        "-x": pytest.approx(1.0),
        "+x": pytest.approx(1.0),
        "-y": pytest.approx(1.0),
        "+y": pytest.approx(1.0),
        "-z": pytest.approx(1.0),
        "+z": pytest.approx(1.0),
    }

    finished.Placement.Base = App.Vector(-1.0, 1.0, 1.0)
    document.recompute()
    outside_revision = bridge.revisions.revision(document)
    outside_state = {
        "finished_hash": finished.Shape.hashCode(),
        "stock_hash": stock.Shape.hashCode(),
        "object_count": len(document.Objects),
    }
    outside = bridge.execute(
        "audit_dfm",
        {**request, "stock_allowance": 0.0},
    )
    containment = next(
        item for item in outside["violations"] if item["code"] == "STOCK_CONTAINS_PART"
    )
    assert containment["measured"] > 0.05
    assert outside["state_revision"] == outside_revision
    assert bridge.revisions.revision(document) == outside_revision
    assert {
        "finished_hash": finished.Shape.hashCode(),
        "stock_hash": stock.Shape.hashCode(),
        "object_count": len(document.Objects),
    } == outside_state
    assert {
        "finished_hash": finished.Shape.hashCode(),
        "stock_hash": stock.Shape.hashCode(),
        "object_count": len(document.Objects),
    } != state_before


def test_native_cnc_audit_reports_enclosed_floor_axis_obstruction_read_only(
    dfm_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = dfm_session
    body = document.addObject("PartDesign::Body", "Body")
    stock = body.newObject("PartDesign::AdditiveBox", "Stock")
    stock.Length = 20.0
    stock.Width = 20.0
    stock.Height = 20.0
    document.recompute()
    cavity = body.newObject("PartDesign::SubtractiveBox", "Cavity")
    cavity.Length = 10.0
    cavity.Width = 10.0
    cavity.Height = 6.0
    cavity.Placement.Base = App.Vector(5.0, 5.0, 4.0)
    document.recompute()
    revision = bridge.revisions.revision(document)
    shape_before = {
        "volume": cavity.Shape.Volume,
        "face_count": len(cavity.Shape.Faces),
        "edge_count": len(cavity.Shape.Edges),
        "hash": cavity.Shape.hashCode(),
    }
    object_count = len(document.Objects)

    result = bridge.execute(
        "audit_dfm",
        {
            "doc_name": document.Name,
            "object_names": ["Cavity"],
            "process": "cnc",
            "min_internal_corner_radius": 0.0,
            "max_tool_reach": 0.0,
        },
    )

    obstruction = next(
        item for item in result["violations"] if item["code"] == "TOOL_AXIS_OBSTRUCTION"
    )
    assert obstruction["sub_elements"] == ["Face11"]
    assert obstruction["measured"] == pytest.approx(6.0, abs=0.1)
    assert obstruction["tool_axis"] == [0.0, 0.0, 1.0]
    assert result["state_revision"] == revision
    assert bridge.revisions.revision(document) == revision
    assert len(document.Objects) == object_count
    assert {
        "volume": cavity.Shape.Volume,
        "face_count": len(cavity.Shape.Faces),
        "edge_count": len(cavity.Shape.Edges),
        "hash": cavity.Shape.hashCode(),
    } == shape_before


def test_native_cnc_audit_reports_fixture_holder_swept_collision_read_only(
    dfm_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = dfm_session
    work_body = document.addObject("PartDesign::Body", "WorkBody")
    stock = work_body.newObject("PartDesign::AdditiveBox", "Stock")
    stock.Length = 20.0
    stock.Width = 20.0
    stock.Height = 10.0
    document.recompute()
    pocket = work_body.newObject("PartDesign::SubtractiveBox", "Pocket")
    pocket.Length = 10.0
    pocket.Width = 10.0
    pocket.Height = 6.0
    pocket.Placement.Base = App.Vector(5.0, 5.0, 4.0)
    document.recompute()

    fixture_body = document.addObject("PartDesign::Body", "FixtureBody")
    fixture = fixture_body.newObject("PartDesign::AdditiveBox", "Fixture")
    fixture.Length = 1.0
    fixture.Width = 1.0
    fixture.Height = 8.0
    fixture.Placement.Base = App.Vector(12.0, 10.0, 8.0)
    document.recompute()
    revision = bridge.revisions.revision(document)
    state_before = {
        "pocket_hash": pocket.Shape.hashCode(),
        "fixture_hash": fixture.Shape.hashCode(),
        "object_count": len(document.Objects),
    }

    result = bridge.execute(
        "audit_dfm",
        {
            "doc_name": document.Name,
            "object_names": ["Pocket"],
            "process": "cnc",
            "fixture_object_names": ["Fixture"],
            "tool_diameter": 2.0,
            "holder_diameter": 6.0,
            "tool_stickout": 5.0,
            "min_internal_corner_radius": 0.0,
            "max_tool_reach": 0.0,
        },
    )

    holder = next(
        item
        for item in result["violations"]
        if item["code"] == "TOOL_HOLDER_COLLISION"
    )
    assert holder["sub_elements"] == ["Face11"]
    assert holder["related_object_name"] == "Fixture"
    assert holder["component_diameter"] == 6.0
    assert holder["measured"] > 0.05
    assert holder["related_sub_elements"]
    assert not any(
        item["code"] == "TOOL_CUTTER_COLLISION"
        for item in result["violations"]
    )
    assert result["state_revision"] == revision
    assert bridge.revisions.revision(document) == revision
    assert {
        "pocket_hash": pocket.Shape.hashCode(),
        "fixture_hash": fixture.Shape.hashCode(),
        "object_count": len(document.Objects),
    } == state_before


def test_native_cnc_audit_reports_lateral_toolpath_collision_read_only(
    dfm_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = dfm_session
    body = document.addObject("PartDesign::Body", "Body")
    stock = body.newObject("PartDesign::AdditiveBox", "Stock")
    stock.Length = 20.0
    stock.Width = 20.0
    stock.Height = 10.0
    document.recompute()
    pocket = body.newObject("PartDesign::SubtractiveBox", "Pocket")
    pocket.Length = 10.0
    pocket.Width = 10.0
    pocket.Height = 6.0
    pocket.Placement.Base = App.Vector(5.0, 5.0, 4.0)
    document.recompute()
    revision = bridge.revisions.revision(document)
    state_before = {
        "hash": pocket.Shape.hashCode(),
        "volume": pocket.Shape.Volume,
        "object_count": len(document.Objects),
    }

    result = bridge.execute(
        "audit_dfm",
        {
            "doc_name": document.Name,
            "object_names": ["Pocket"],
            "process": "cnc",
            "tool_diameter": 2.0,
            "holder_diameter": 4.0,
            "tool_stickout": 5.0,
            "tool_taper_angle": 15.0,
            "lateral_toolpath_points": [[10.0, 10.0], [16.0, 10.0]],
            "min_internal_corner_radius": 0.0,
            "max_tool_reach": 0.0,
        },
    )

    cutter = next(
        item
        for item in result["violations"]
        if item["code"] == "TOOLPATH_CUTTER_COLLISION"
    )
    assert cutter["path_segment"] == 1
    assert cutter["collision_object_name"] == "Pocket"
    assert cutter["collision_sub_elements"]
    assert cutter["measured"] > 0.05
    assert cutter["component_taper_angle"] == 15.0
    assert cutter["component_diameter_max"] > cutter["component_diameter_min"]
    assert result["rules"]["tool_taper_angle"] == 15.0
    assert result["state_revision"] == revision
    assert bridge.revisions.revision(document) == revision
    assert {
        "hash": pocket.Shape.hashCode(),
        "volume": pocket.Shape.Volume,
        "object_count": len(document.Objects),
    } == state_before


def test_native_cnc_audit_reports_oriented_fixture_collision_read_only(
    dfm_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = dfm_session
    work_body = document.addObject("PartDesign::Body", "OrientedWorkBody")
    stock = work_body.newObject("PartDesign::AdditiveBox", "OrientedStock")
    stock.Length = 20.0
    stock.Width = 20.0
    stock.Height = 10.0
    document.recompute()
    pocket = work_body.newObject("PartDesign::SubtractiveBox", "OrientedPocket")
    pocket.Length = 10.0
    pocket.Width = 10.0
    pocket.Height = 6.0
    pocket.Placement.Base = App.Vector(5.0, 5.0, 4.0)
    document.recompute()

    fixture_body = document.addObject("PartDesign::Body", "OrientedFixtureBody")
    fixture = fixture_body.newObject("PartDesign::AdditiveBox", "OrientedFixture")
    fixture.Length = 2.0
    fixture.Width = 2.0
    fixture.Height = 8.0
    fixture.Placement.Base = App.Vector(15.0, 9.0, 9.0)
    document.recompute()
    revision = bridge.revisions.revision(document)
    state_before = {
        "pocket_hash": pocket.Shape.hashCode(),
        "fixture_hash": fixture.Shape.hashCode(),
        "object_count": len(document.Objects),
    }

    result = bridge.execute(
        "audit_dfm",
        {
            "doc_name": document.Name,
            "object_names": ["OrientedPocket"],
            "process": "cnc",
            "fixture_object_names": ["OrientedFixture"],
            "tool_diameter": 2.0,
            "holder_diameter": 4.0,
            "tool_stickout": 5.0,
            "tool_axis": [1.0, 0.0, 1.0],
            "min_internal_corner_radius": 0.0,
            "max_tool_reach": 0.0,
        },
    )

    collision = next(
        item
        for item in result["violations"]
        if item["code"] == "TOOL_HOLDER_COLLISION"
    )
    assert collision["related_object_name"] == "OrientedFixture"
    assert collision["tool_axis"] == pytest.approx(
        [2.0**-0.5, 0.0, 2.0**-0.5]
    )
    assert collision["measured"] > 0.05
    assert collision["related_sub_elements"]
    assert result["state_revision"] == revision
    assert bridge.revisions.revision(document) == revision
    assert {
        "pocket_hash": pocket.Shape.hashCode(),
        "fixture_hash": fixture.Shape.hashCode(),
        "object_count": len(document.Objects),
    } == state_before


def test_native_cnc_audit_reports_oriented_lateral_toolpath_collision_read_only(
    dfm_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = dfm_session
    body = document.addObject("PartDesign::Body", "OrientedPathBody")
    stock = body.newObject("PartDesign::AdditiveBox", "OrientedPathStock")
    stock.Length = 20.0
    stock.Width = 20.0
    stock.Height = 10.0
    document.recompute()
    pocket = body.newObject("PartDesign::SubtractiveBox", "OrientedPathPocket")
    pocket.Length = 10.0
    pocket.Width = 10.0
    pocket.Height = 6.0
    pocket.Placement.Base = App.Vector(5.0, 5.0, 4.0)
    document.recompute()
    revision = bridge.revisions.revision(document)
    state_before = {
        "hash": pocket.Shape.hashCode(),
        "volume": pocket.Shape.Volume,
        "object_count": len(document.Objects),
    }

    result = bridge.execute(
        "audit_dfm",
        {
            "doc_name": document.Name,
            "object_names": ["OrientedPathPocket"],
            "process": "cnc",
            "tool_diameter": 2.0,
            "holder_diameter": 4.0,
            "tool_stickout": 5.0,
            "tool_axis": [0.2, 0.0, 1.0],
            "lateral_toolpath_points": [[10.0, 10.0], [17.0, 10.0]],
            "min_internal_corner_radius": 0.0,
            "max_tool_reach": 0.0,
        },
    )

    cutter = next(
        item
        for item in result["violations"]
        if item["code"] == "TOOLPATH_CUTTER_COLLISION"
    )
    assert cutter["path_segment"] == 1
    assert cutter["collision_object_name"] == "OrientedPathPocket"
    assert cutter["collision_sub_elements"]
    assert cutter["measured"] > 0.05
    assert cutter["tool_axis"] == pytest.approx(
        [0.2 / (1.04**0.5), 0.0, 1.0 / (1.04**0.5)]
    )
    assert result["rules"]["tool_axis"] == cutter["tool_axis"]
    assert result["state_revision"] == revision
    assert bridge.revisions.revision(document) == revision
    assert {
        "hash": pocket.Shape.hashCode(),
        "volume": pocket.Shape.Volume,
        "object_count": len(document.Objects),
    } == state_before


def test_native_cnc_audit_reports_tapered_cutter_fixture_collision_read_only(
    dfm_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = dfm_session
    work_body = document.addObject("PartDesign::Body", "TaperWorkBody")
    stock = work_body.newObject("PartDesign::AdditiveBox", "TaperStock")
    stock.Length = 20.0
    stock.Width = 20.0
    stock.Height = 10.0
    document.recompute()
    pocket = work_body.newObject("PartDesign::SubtractiveBox", "TaperPocket")
    pocket.Length = 10.0
    pocket.Width = 10.0
    pocket.Height = 6.0
    pocket.Placement.Base = App.Vector(5.0, 5.0, 4.0)
    document.recompute()

    fixture_body = document.addObject("PartDesign::Body", "TaperFixtureBody")
    fixture = fixture_body.newObject("PartDesign::AdditiveBox", "TaperFixture")
    fixture.Length = 1.0
    fixture.Width = 1.0
    fixture.Height = 2.0
    fixture.Placement.Base = App.Vector(11.5, 9.5, 6.5)
    document.recompute()
    revision = bridge.revisions.revision(document)
    state_before = {
        "pocket_hash": pocket.Shape.hashCode(),
        "fixture_hash": fixture.Shape.hashCode(),
        "object_count": len(document.Objects),
    }
    request = {
        "doc_name": document.Name,
        "object_names": ["TaperPocket"],
        "process": "cnc",
        "fixture_object_names": ["TaperFixture"],
        "tool_diameter": 2.0,
        "holder_diameter": 3.0,
        "tool_stickout": 6.0,
        "min_internal_corner_radius": 0.0,
        "max_tool_reach": 0.0,
    }

    cylindrical = bridge.execute("audit_dfm", request)
    assert not any(
        item["code"] == "TOOL_CUTTER_COLLISION"
        for item in cylindrical["violations"]
    )

    tapered = bridge.execute(
        "audit_dfm",
        {
            **request,
            "tool_taper_angle": 30.0,
        },
    )
    collision = next(
        item
        for item in tapered["violations"]
        if item["code"] == "TOOL_CUTTER_COLLISION"
    )
    assert collision["component_taper_angle"] == 30.0
    assert collision["component_diameter_min"] == pytest.approx(2.0)
    assert collision["component_diameter_max"] > 7.0
    assert collision["measured"] > 0.05
    assert tapered["rules"]["tool_taper_angle"] == 30.0
    assert tapered["state_revision"] == revision
    assert bridge.revisions.revision(document) == revision
    assert {
        "pocket_hash": pocket.Shape.hashCode(),
        "fixture_hash": fixture.Shape.hashCode(),
        "object_count": len(document.Objects),
    } == state_before
