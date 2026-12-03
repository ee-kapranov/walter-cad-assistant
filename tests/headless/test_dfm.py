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
