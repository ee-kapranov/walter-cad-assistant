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
def snap_fit_session() -> Iterator[tuple[BridgeDispatcher, Any, Path]]:
    source_root = Path(__file__).resolve().parents[1]
    temporary_root = Path(tempfile.mkdtemp(prefix="walter-snap-fit-"))
    shutil.copytree(source_root, temporary_root, dirs_exist_ok=True)
    name = "WalterSnapFitToolTest"
    if name in App.listDocuments():
        App.closeDocument(name)
    document = App.newDocument(name)
    body = document.addObject("PartDesign::Body", "EnclosureBody")
    wall = body.newObject("PartDesign::AdditiveBox", "EnclosureWall")
    wall.Length = 40
    wall.Width = 30
    wall.Height = 10
    body.Tip = wall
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


def test_cantilever_snap_fit_creates_editable_native_single_solid(
    snap_fit_session: tuple[BridgeDispatcher, Any, Path],
) -> None:
    bridge, document, root = snap_fit_session
    initial_registry = json.loads((root / "registry.json").read_text(encoding="utf-8"))
    initial_usage = next(
        item["usage_count"] for item in initial_registry["tools"]
        if item["id"] == "cantilever_snap_fit"
    )
    result = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "cantilever_snap_fit",
            "params": {
                "body_name": "EnclosureBody",
                "origin": [40, 10, 4],
                "beam_length": 18,
                "width": 4,
                "beam_thickness": 2,
                "hook_depth": 3,
                "hook_height": 2,
                "root_overlap": 1,
            },
        },
    )

    assert result["native_feature"] is True
    assert result["fully_parametric"] is True
    assert document.SnapFitBeam.TypeId == "PartDesign::AdditiveBox"
    assert document.SnapFitHook.TypeId == "PartDesign::AdditiveBox"
    assert document.EnclosureBody.Tip is document.SnapFitHook
    assert document.SnapFitParameters.BeamLength.Value == pytest.approx(18)
    assert len(document.SnapFitBeam.ExpressionEngine) == 6
    assert len(document.SnapFitHook.ExpressionEngine) == 6
    assert len(document.EnclosureBody.Shape.Solids) == 1
    assert document.EnclosureBody.Shape.isValid()
    assert document.EnclosureBody.Shape.check(True) is None
    initial_volume = document.EnclosureBody.Shape.Volume

    document.SnapFitParameters.BeamLength = 20
    document.recompute()

    assert document.SnapFitBeam.Length.Value == pytest.approx(21)
    assert document.SnapFitHook.Placement.Base.x == pytest.approx(57)
    assert document.EnclosureBody.Shape.Volume == pytest.approx(initial_volume + 16)
    registry = json.loads((root / "registry.json").read_text(encoding="utf-8"))
    snap_fit = next(item for item in registry["tools"] if item["id"] == "cantilever_snap_fit")
    assert snap_fit["usage_count"] == initial_usage + 1
