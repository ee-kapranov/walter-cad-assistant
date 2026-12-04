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
    temporary_root = Path(tempfile.mkdtemp(prefix="walter-tools-"))
    shutil.copytree(source_root, temporary_root, dirs_exist_ok=True)
    name = "WalterReusableToolTest"
    if name in App.listDocuments():
        App.closeDocument(name)
    document = App.newDocument(name)
    body = document.addObject("PartDesign::Body", "Body")
    box = body.newObject("PartDesign::AdditiveBox", "BaseBox")
    box.Length = 40
    box.Width = 30
    box.Height = 5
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


def test_bolt_pattern_tool_creates_native_fully_constrained_pocket(
    tool_session: tuple[BridgeDispatcher, Any, Path],
) -> None:
    bridge, document, temporary_root = tool_session
    initial_volume = document.Body.Shape.Volume
    initial_registry = json.loads(
        (temporary_root / "registry.json").read_text(encoding="utf-8")
    )
    initial_usage = next(
        item["usage_count"]
        for item in initial_registry["tools"]
        if item["id"] == "bolt_pattern_holes"
    )
    result = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": 0,
            "tool_id": "bolt_pattern_holes",
            "params": {
                "body_name": "Body",
                "centers": [[10, 10], [30, 10], [10, 20], [30, 20]],
                "diameter": 4,
                "depth": 5,
            },
        },
    )

    assert result["fully_constrained"] is True
    assert result["hole_count"] == 4
    assert document.BoltPatternSketch.FullyConstrained
    assert document.BoltPatternPocket.TypeId == "PartDesign::Pocket"
    assert document.Body.Tip is document.BoltPatternPocket
    assert len(document.Body.Shape.Solids) == 1
    assert document.Body.Shape.isValid()
    assert document.Body.Shape.check(True) is None
    assert document.Body.Shape.Volume < initial_volume
    registry = json.loads(
        (temporary_root / "registry.json").read_text(encoding="utf-8")
    )
    bolt_pattern = next(
        item for item in registry["tools"] if item["id"] == "bolt_pattern_holes"
    )
    assert bolt_pattern["usage_count"] == initial_usage + 1
