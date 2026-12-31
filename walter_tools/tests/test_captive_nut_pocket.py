from __future__ import annotations

import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import FreeCAD as App
import pytest

from walter_bridge.dispatcher import BridgeDispatcher
from walter_bridge.protocol import WalterRpcError
from walter_tools.loader import ToolLoader


@pytest.fixture
def nut_session() -> Iterator[tuple[BridgeDispatcher, Any, Path]]:
    source_root = Path(__file__).resolve().parents[1]
    temporary_root = Path(tempfile.mkdtemp(prefix="walter-captive-nut-"))
    shutil.copytree(source_root, temporary_root, dirs_exist_ok=True)
    name = "WalterCaptiveNutTest"
    if name in App.listDocuments():
        App.closeDocument(name)
    document = App.newDocument(name)
    body = document.addObject("PartDesign::Body", "Body")
    box = body.newObject("PartDesign::AdditiveBox", "BaseBlock")
    box.Length = 40
    box.Width = 30
    box.Height = 10
    body.Tip = box
    document.recompute()

    bridge = BridgeDispatcher(App, tool_loader=ToolLoader(temporary_root))
    bridge.revisions.attach(App)
    try:
        yield bridge, document, temporary_root
    finally:
        bridge.revisions.detach(App)
        if name in App.listDocuments():
            App.closeDocument(name)
        shutil.rmtree(temporary_root)


def test_captive_nut_hex_m3_with_sacrificial_bridge(
    nut_session: tuple[BridgeDispatcher, Any, Path],
) -> None:
    bridge, document, _root = nut_session
    result = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "captive_nut_pocket",
            "params": {
                "body_name": "Body",
                "support_name": "XY_Plane",
                "center": [20, 15],
                "thread_size": "M3",
                "nut_type": "hex_din934",
                "xy_clearance_mm": 0.2,
                "sacrificial_bridge_mm": 0.2,
                "reversed": True,
            },
        },
    )

    assert result["across_flats_mm"] == pytest.approx(5.5)
    assert result["pocket_across_flats_mm"] == pytest.approx(5.9)
    assert result["nut_thickness_mm"] == pytest.approx(2.4)
    assert result["pocket_depth_mm"] == pytest.approx(2.6)
    assert result["sacrificial_bridge_mm"] == pytest.approx(0.2)
    assert result["side_slot"] is False
    assert result["fully_constrained"] is True
    assert result["bop_valid"] is True
    assert result["bolt_pocket_name"] == "CaptiveNutBoltPocket"

    shape = document.Body.Shape
    assert len(shape.Solids) == 1
    assert shape.isValid()
    assert shape.check(True) is None
    assert document.CaptiveNutSketch.FullyConstrained
    assert document.CaptiveNutBoltPocketSketch.FullyConstrained

    # Verify physical 0.2 mm sacrificial bridge membrane at z in [2.6, 2.8]
    assert not shape.isInside(App.Vector(20.0, 15.0, 1.3), 1e-4, False)
    assert shape.isInside(App.Vector(20.0, 15.0, 2.7), 1e-4, False)
    assert not shape.isInside(App.Vector(20.0, 15.0, 4.8), 1e-4, False)

    # Verify +/- 20% VarSet sweep on clearance & pocket depth
    vs = document.CaptiveNutParameters
    base_clearance = float(vs.XYClearance.Value)
    base_depth = float(vs.PocketDepth.Value)
    for factor in (0.8, 1.2):
        vs.XYClearance = base_clearance * factor
        vs.PocketDepth = base_depth * factor
        document.recompute()
        for obj in document.Objects:
            assert "Error" not in obj.State, f"Error on {obj.Name} at factor={factor}"
        assert len(document.Body.Shape.Solids) == 1
        assert document.Body.Shape.isValid()
        assert document.Body.Shape.check(True) is None


def test_captive_nut_square_m4_no_bridge_passes_dfm(
    nut_session: tuple[BridgeDispatcher, Any, Path],
) -> None:
    bridge, document, _root = nut_session
    result = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "captive_nut_pocket",
            "params": {
                "body_name": "Body",
                "support_name": "XY_Plane",
                "center": [20, 15],
                "thread_size": "M4",
                "nut_type": "square_din562",
                "xy_clearance_mm": 0.2,
                "sacrificial_bridge_mm": 0.0,
                "reversed": True,
            },
        },
    )

    assert result["across_flats_mm"] == pytest.approx(7.0)
    assert result["pocket_across_flats_mm"] == pytest.approx(7.4)
    assert result["sacrificial_bridge_mm"] == pytest.approx(0.0)
    shape = document.Body.Shape
    assert len(shape.Solids) == 1
    assert shape.isValid()
    assert shape.check(True) is None
    # Continuous stepped hole: no membrane at pocket_depth + 0.1
    assert not shape.isInside(App.Vector(20.0, 15.0, result["pocket_depth_mm"] + 0.1), 1e-4, False)

    dfm = bridge.execute(
        "audit_dfm",
        {"process": "fdm", "object_names": ["Body"]},
    )
    wall_violations = [
        item for item in dfm.get("violations", []) if item.get("code") == "MIN_WALL_THICKNESS"
    ]
    assert wall_violations == []


@pytest.mark.parametrize("nut_type", ["hex_din934", "square_din562"])
def test_captive_nut_side_slot(
    nut_session: tuple[BridgeDispatcher, Any, Path],
    nut_type: str,
) -> None:
    bridge, document, _root = nut_session
    result = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "captive_nut_pocket",
            "params": {
                "body_name": "Body",
                "support_name": "XY_Plane",
                "center": [30, 15],
                "thread_size": "M3",
                "nut_type": nut_type,
                "side_slot": True,
                "slot_length_mm": 12.0,
                "slot_offset_z_mm": 3.0,
                "sacrificial_bridge_mm": 0.2,
                "reversed": True,
            },
        },
    )

    assert result["side_slot"] is True
    assert result["fully_constrained"] is True
    assert result["bop_valid"] is True
    shape = document.Body.Shape
    assert len(shape.Solids) == 1
    assert shape.isValid()
    assert shape.check(True) is None
    # Side wall at x=39.5, y=15, z inside pocket cavity should be open into the slot
    pocket_mid_z = 3.0 + result["pocket_depth_mm"] / 2.0
    bridge_mid_z = 3.0 + result["pocket_depth_mm"] + result["sacrificial_bridge_mm"] / 2.0
    bolt_z = 3.0 + result["pocket_depth_mm"] + result["sacrificial_bridge_mm"] + 1.5
    assert not shape.isInside(App.Vector(39.5, 15.0, pocket_mid_z), 1e-4, False)
    # Sacrificial bridge directly above the nut cavity
    assert shape.isInside(App.Vector(30.0, 15.0, bridge_mid_z), 1e-4, False)
    # Bolt hole above the bridge
    assert not shape.isInside(App.Vector(30.0, 15.0, bolt_z), 1e-4, False)


def test_captive_nut_error_contracts(
    nut_session: tuple[BridgeDispatcher, Any, Path],
) -> None:
    bridge, document, _root = nut_session
    baseline_objects = {obj.Name for obj in document.Objects}
    baseline_rev = bridge.revisions.revision(document)

    with pytest.raises(WalterRpcError) as tnp_exc:
        bridge.execute(
            "run_reusable_tool",
            {
                "expected_revision": baseline_rev,
                "tool_id": "captive_nut_pocket",
                "params": {
                    "body_name": "Body",
                    "support_name": "BaseBlock",
                    "center": [20, 15],
                    "thread_size": "M3",
                },
            },
        )
    assert tnp_exc.value.error_code == "TNP_FACE_SUPPORT_BLOCKED"
    assert {obj.Name for obj in document.Objects} == baseline_objects
