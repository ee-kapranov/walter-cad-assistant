from __future__ import annotations

import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import FreeCAD as App
import Part
import pytest

from walter_bridge.dispatcher import BridgeDispatcher
from walter_bridge.protocol import WalterRpcError
from walter_tools.loader import ToolLoader


@pytest.fixture
def clearance_session() -> Iterator[tuple[BridgeDispatcher, Any]]:
    source_root = Path(__file__).resolve().parents[1]
    temporary_root = Path(tempfile.mkdtemp(prefix="walter-brep-local-clearance-"))
    shutil.copytree(source_root, temporary_root, dirs_exist_ok=True)
    name = "WalterBrepLocalClearanceTest"
    if name in App.listDocuments():
        App.closeDocument(name)
    document = App.newDocument(name)
    bridge = BridgeDispatcher(App, tool_loader=ToolLoader(temporary_root))
    bridge.revisions.attach(App)
    try:
        yield bridge, document
    finally:
        bridge.revisions.detach(App)
        if name in App.listDocuments():
            App.closeDocument(name)
        shutil.rmtree(temporary_root, ignore_errors=True)


def _create_stepped_curved_wall_target(document: Any) -> Any:
    """Create a hollow target with a wide base flange (YMax=30) and recessed curved wall."""
    # Lower flange: X in [-25, 25], Y in [0, 30], Z in [0, 20]
    flange = Part.makeBox(50.0, 30.0, 20.0, App.Vector(-25.0, 0.0, 0.0))
    # Upper curved wall: half-cylinder shell centered at (0, 0, 20), Z in [20, 60]
    # Outer radius = 22.0 (YMax=22.0), inner radius = 20.0 (inner apex at Y=20.0)
    outer_cyl = Part.makeCylinder(22.0, 40.0, App.Vector(0.0, 0.0, 20.0))
    inner_cyl = Part.makeCylinder(20.0, 42.0, App.Vector(0.0, 0.0, 19.0))
    half_mask = Part.makeBox(60.0, 30.0, 44.0, App.Vector(-30.0, 0.0, 18.0))
    curved_wall = outer_cyl.cut(inner_cyl).common(half_mask)

    body = document.addObject("PartDesign::Body", "CurvedShell")
    feat = body.newObject("PartDesign::Feature", "SteppedWall")
    feat.Shape = flange.fuse(curved_wall)
    body.Tip = feat
    document.recompute()
    return body


def test_brep_local_clearance_clear_gap_and_read_only(
    clearance_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = clearance_session
    _create_stepped_curved_wall_target(document)

    # Thin rib inside curved cavity centered at X=0, YMax=19.5 -> ~0.5 mm clear of R=20.0
    source = document.addObject("Part::Feature", "ClearSupport")
    source.Shape = Part.makeBox(0.2, 10.0, 20.0, App.Vector(-0.1, 9.5, 30.0))
    document.recompute()

    object_count_before = len(document.Objects)
    rev_before = bridge.revisions.revision(document)
    res = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": rev_before,
            "tool_id": "brep_local_clearance",
            "params": {
                "source_object_name": source.Name,
                "target_object_name": "CurvedShell",
                "z_range": [32.0, 48.0],
                "slice_count": 5,
                "protrusion_check": True,
                "clearance_threshold_mm": 0.15,
            },
        },
    )
    assert res["classification"] == "CLEAR"
    assert res["min_distance_mm"] == pytest.approx(0.5, abs=0.05)
    assert res["interference_volume_mm3"] == 0.0
    assert res["protrusion_outside_target_volume_mm3"] > 0.0
    assert len(res["closest_points"]) == 2
    assert len(res["z_slices"]) == 5
    assert all(s["local_min_distance_mm"] == pytest.approx(0.5, abs=0.05) for s in res["z_slices"])
    assert len(document.Objects) == object_count_before


def test_brep_local_clearance_tangent_contact_same_global_boundbox(
    clearance_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = clearance_session
    target = _create_stepped_curved_wall_target(document)
    assert target.Shape.BoundBox.YMax == pytest.approx(30.0, abs=1e-4)

    # Source is tangent to the curved inner face (R=20.0 at X=0, Y=20.0) in the upper Z band,
    # while a lower reference tab matches the target's global BoundBox.YMax (30.0).
    tangent_rib = Part.makeBox(2.0, 10.0, 20.0, App.Vector(-1.0, 10.0, 25.0))
    flange_ref = Part.makeBox(2.0, 30.0, 10.0, App.Vector(-1.0, 0.0, 5.0))
    source = document.addObject("Part::Feature", "TangentRib")
    # Leave a tiny 0.02 mm gap at the inner arc apex so common volume is 0.0,
    # while min distance is < 0.15 mm (tangent/zero-clearance risk).
    tangent_rib = Part.makeBox(0.2, 9.98, 20.0, App.Vector(-0.1, 10.0, 25.0))
    source.Shape = Part.Compound([tangent_rib, flange_ref])
    document.recompute()
    assert source.Shape.BoundBox.YMax == pytest.approx(target.Shape.BoundBox.YMax, abs=1e-4)

    res = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "brep_local_clearance",
            "params": {
                "source_object_name": source.Name,
                "target_object_name": "CurvedShell",
                "z_range": [28.0, 42.0],
                "slice_count": 5,
                "protrusion_check": True,
                "clearance_threshold_mm": 0.15,
            },
        },
    )
    assert res["classification"] == "TANGENT_OR_ZERO_CLEARANCE_RISK"
    assert res["min_distance_mm"] < 0.15
    assert res["interference_volume_mm3"] == pytest.approx(0.0, abs=1e-3)
    assert len(res["z_slices"]) == 5


def test_brep_local_clearance_local_protrusion_inside_global_boundbox(
    clearance_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = clearance_session
    target = _create_stepped_curved_wall_target(document)
    assert target.Shape.BoundBox.YMax == pytest.approx(30.0, abs=1e-4)

    # Source protrudes through recessed curved wall (outer Y=22.0) to Y=24.0,
    # while staying well inside target global BoundBox.YMax (30.0)!
    source = document.addObject("Part::Feature", "ProtrudingBoss")
    source.Shape = Part.makeBox(4.0, 12.0, 16.0, App.Vector(-2.0, 12.0, 32.0))
    document.recompute()
    assert source.Shape.BoundBox.YMax == pytest.approx(24.0, abs=1e-4)
    assert source.Shape.BoundBox.YMax < target.Shape.BoundBox.YMax

    res = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "brep_local_clearance",
            "params": {
                "source_object_name": source.Name,
                "target_object_name": "CurvedShell",
                "z_range": [34.0, 46.0],
                "slice_count": 5,
                "protrusion_check": True,
                "clearance_threshold_mm": 0.15,
            },
        },
    )
    assert res["classification"] == "PROTRUSION"
    assert res["interference_volume_mm3"] > 0.0
    assert res["protrusion_outside_target_volume_mm3"] > 0.0
    assert any(
        s["y_max_delta_mm"] is not None and s["y_max_delta_mm"] > 1.5
        for s in res["z_slices"]
    )

    # With protrusion_check=False, overlapping solid classifies as INTERFERENCE.
    res_no_protrusion = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "brep_local_clearance",
            "params": {
                "source_object_name": source.Name,
                "target_object_name": "CurvedShell",
                "z_range": [34.0, 46.0],
                "slice_count": 3,
                "protrusion_check": False,
                "clearance_threshold_mm": 0.15,
            },
        },
    )
    assert res_no_protrusion["classification"] == "INTERFERENCE"
    assert res_no_protrusion["protrusion_outside_target_volume_mm3"] is None


def test_brep_local_clearance_validation_errors(
    clearance_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = clearance_session
    _create_stepped_curved_wall_target(document)

    rev = bridge.revisions.revision(document)
    with pytest.raises(WalterRpcError, match="distinct"):
        bridge.execute(
            "run_reusable_tool",
            {
                "expected_revision": rev,
                "tool_id": "brep_local_clearance",
                "params": {
                    "source_object_name": "CurvedShell",
                    "target_object_name": "CurvedShell",
                },
            },
        )
    with pytest.raises(WalterRpcError, match="z_max > z_min"):
        bridge.execute(
            "run_reusable_tool",
            {
                "expected_revision": rev,
                "tool_id": "brep_local_clearance",
                "params": {
                    "source_object_name": "CurvedShell",
                    "target_object_name": "Missing",
                    "z_range": [40.0, 30.0],
                },
            },
        )
    with pytest.raises(WalterRpcError, match="not found"):
        bridge.execute(
            "run_reusable_tool",
            {
                "expected_revision": rev,
                "tool_id": "brep_local_clearance",
                "params": {
                    "source_object_name": "CurvedShell",
                    "target_object_name": "Missing",
                },
            },
        )
