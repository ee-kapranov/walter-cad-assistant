from __future__ import annotations

import json
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import FreeCAD as App
import pytest

from walter_bridge.dispatcher import BridgeDispatcher
from walter_tools.loader import ToolLoader


@pytest.fixture
def tool_session() -> Iterator[tuple[BridgeDispatcher, Any, Path]]:
    source_root = Path(__file__).resolve().parents[1]
    temporary_root = Path(tempfile.mkdtemp(prefix="walter-seed-tools-"))
    shutil.copytree(source_root, temporary_root, dirs_exist_ok=True)
    name = "WalterSeedToolTest"
    if name in App.listDocuments():
        App.closeDocument(name)
    document = App.newDocument(name)
    bridge = BridgeDispatcher(App, tool_loader=ToolLoader(temporary_root))
    bridge.revisions.attach(App)
    try:
        yield bridge, document, temporary_root
    finally:
        bridge.revisions.detach(App)
        if name in App.listDocuments():
            App.closeDocument(name)
        shutil.rmtree(temporary_root)


def _box(document: Any, body_name: str, box_name: str, height: float = 5.0) -> Any:
    body = document.addObject("PartDesign::Body", body_name)
    box = body.newObject("PartDesign::AdditiveBox", box_name)
    box.Length = 40
    box.Width = 30
    box.Height = height
    body.Tip = box
    return box


def test_wall_thickness_seed_tool_reports_thin_planar_body(
    tool_session: tuple[BridgeDispatcher, Any, Path],
) -> None:
    bridge, document, _root = tool_session
    _box(document, "ThinBody", "ThinBox", height=0.5)
    document.recompute()

    result = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "wall_thickness_analyzer",
            "params": {"object_name": "ThinBody", "minimum": 0.8},
        },
    )

    assert result["valid"] is False
    assert result["violation_count"] == 1
    assert result["violations"][0]["code"] == "MIN_WALL_THICKNESS"
    assert result["violations"][0]["measured"] == pytest.approx(0.5)


def test_clearance_seed_tool_reports_pairwise_clearance(
    tool_session: tuple[BridgeDispatcher, Any, Path],
) -> None:
    bridge, document, _root = tool_session
    _box(document, "FirstBody", "FirstBox")
    second = _box(document, "SecondBody", "SecondBox")
    second.Placement.Base.x = 45
    document.recompute()

    result = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "assembly_clearance_matrix",
            "params": {
                "object_names": ["FirstBody", "SecondBody"],
                "interference_threshold": 0.05,
            },
        },
    )

    assert result["pair_count"] == 1
    assert result["pairs"][0]["clearance"] == pytest.approx(5.0)
    assert result["interference"] is False


def test_lip_and_groove_seed_tool_creates_native_partdesign_features(
    tool_session: tuple[BridgeDispatcher, Any, Path],
) -> None:
    bridge, document, _root = tool_session
    _box(document, "LipBody", "LipBase")
    _box(document, "GrooveBody", "GrooveBase")
    document.recompute()

    result = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "enclosure_lip_and_groove",
            "params": {
                "lip_body_name": "LipBody",
                "groove_body_name": "GrooveBody",
                "position": [10, 5, 5],
                "length": 20,
                "width": 4,
                "height": 2,
                "clearance": 0.2,
            },
        },
    )

    assert result["lip_name"] == "EnclosureLip"
    assert document.EnclosureLip.TypeId == "PartDesign::AdditiveBox"
    assert document.EnclosureGroove.TypeId == "PartDesign::SubtractiveBox"
    assert document.LipBody.Shape.isValid()
    assert document.GrooveBody.Shape.isValid()
    assert len(document.LipBody.Shape.Solids) == 1
    assert len(document.GrooveBody.Shape.Solids) == 1


def test_verified_dxf_seed_tool_publishes_round_trip_export(
    tool_session: tuple[BridgeDispatcher, Any, Path],
) -> None:
    bridge, document, _root = tool_session
    box = _box(document, "SheetBody", "SheetBox")
    document.recompute()
    output = Path(tempfile.mkdtemp(prefix="walter-dxf-")) / "sheet.dxf"
    try:
        result = bridge.execute(
            "run_reusable_tool",
            {
                "expected_revision": bridge.revisions.revision(document),
                "tool_id": "verified_dxf_sheet_export",
                "params": {
                    "object_name": box.Name,
                    "face_sub_element": "Face1",
                    "output_path": str(output),
                },
            },
        )

        assert result["verified"] is True
        assert result["face_sub_element"] == "Face1"
        assert output.is_file()
        assert output.stat().st_size == result["byte_size"]
    finally:
        shutil.rmtree(output.parent)


def test_all_seed_tools_are_stable_searchable_and_deduplicated(
    tool_session: tuple[BridgeDispatcher, Any, Path],
) -> None:
    _bridge, _document, root = tool_session
    loader = ToolLoader(root)
    expected = {
        "cantilever_snap_fit",
        "bolt_pattern_holes",
        "wall_thickness_analyzer",
        "assembly_clearance_matrix",
        "assembly_skeleton_audit",
        "brep_local_clearance",
        "enclosure_lip_and_groove",
        "verified_dxf_sheet_export",
        "orca_slice_check",
        "blender_render",
        "mesh_section_inspector",
        "mesh_to_brep_deviation",
        "stl_slice_inspector",
        "fdm_insert_boss",
        "captive_nut_pocket",
        "parametric_helix_thread",
    }
    registry = json.loads((root / "registry.json").read_text(encoding="utf-8"))

    assert {entry["id"] for entry in registry["tools"]} == expected
    assert {entry["test_status"] for entry in registry["tools"]} == {"passing"}
    assert {tool["id"] for tool in loader.search()["tools"]} == expected
