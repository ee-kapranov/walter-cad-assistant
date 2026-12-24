from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import FreeCAD as App
import pytest

from walter_bridge.dispatcher import BridgeDispatcher


@pytest.fixture
def bridge_session() -> Iterator[tuple[BridgeDispatcher, Any]]:
    name = "WalterFreeCAD263HotfixTest"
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


def test_create_sketch_and_datum_plane_report_world_plane_basis(
    bridge_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = bridge_session
    body_result = bridge.execute(
        "create_body",
        {
            "expected_revision": 0,
            "body_name": "PlaneBody",
        },
    )
    sketch = bridge.execute(
        "create_sketch",
        {
            "expected_revision": body_result["state_revision"],
            "body_name": "PlaneBody",
            "object_name": "YZSketch",
            "support_name": "YZ_Plane",
        },
    )
    datum = bridge.execute(
        "add_datum_plane",
        {
            "expected_revision": sketch["state_revision"],
            "body_name": "PlaneBody",
            "object_name": "YZDatum",
            "support_name": "YZ_Plane",
        },
    )

    for result in (sketch, datum):
        assert result["local_x_world"] == pytest.approx([0.0, 1.0, 0.0])
        assert result["local_y_world"] == pytest.approx([0.0, 0.0, 1.0])
        assert result["normal_world"] == pytest.approx([1.0, 0.0, 0.0])
    assert document.YZSketch.TypeId == "Sketcher::SketchObject"
    assert document.YZDatum.TypeId == "PartDesign::Plane"
