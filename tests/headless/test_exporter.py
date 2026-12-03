from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import FreeCAD as App
import pytest

from walter_bridge.dispatcher import BridgeDispatcher
from walter_bridge.protocol import WalterRpcError


@pytest.fixture
def export_session() -> Iterator[tuple[BridgeDispatcher, Any]]:
    name = "WalterExportTest"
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


@pytest.mark.parametrize("export_format", ["step", "3mf", "stl"])
def test_verified_3d_export_preserves_source(
    export_session: tuple[BridgeDispatcher, Any],
    tmp_path: Path,
    export_format: str,
) -> None:
    bridge, document = export_session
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
    source_revision = int(created["state_revision"])
    source_shape = document.Box.Shape.copy()
    output_path = tmp_path / f"native-box.{export_format}"

    result = bridge.execute(
        "export_manufacturing",
        {
            "format": export_format,
            "object_names": ["Box"],
            "output_path": str(output_path),
        },
    )

    assert result["verified"] is True
    assert result["state_revision"] == source_revision
    assert bridge.revisions.revision(document) == source_revision
    assert result["byte_size"] == output_path.stat().st_size
    assert result["verification"]["passed"] is True
    assert result["verification"]["max_bounding_box_delta"] <= 0.01
    assert document.Box.Shape.BoundBox.XLength == pytest.approx(
        source_shape.BoundBox.XLength
    )
    assert document.Box.Shape.BoundBox.YLength == pytest.approx(
        source_shape.BoundBox.YLength
    )
    assert document.Box.Shape.BoundBox.ZLength == pytest.approx(
        source_shape.BoundBox.ZLength
    )
    assert App.ActiveDocument is document

    with pytest.raises(WalterRpcError, match="already exists") as exc_info:
        bridge.execute(
            "export_manufacturing",
            {
                "format": export_format,
                "object_names": ["Box"],
                "output_path": str(output_path),
            },
        )
    assert exc_info.value.error_code == "INVALID_REQUEST"


def test_verified_dxf_uses_exact_face_normal_and_preserves_circle_diameter(
    export_session: tuple[BridgeDispatcher, Any],
    tmp_path: Path,
) -> None:
    bridge, document = export_session
    body = document.addObject("PartDesign::Body", "Body")
    cylinder = body.newObject("PartDesign::AdditiveCylinder", "Cylinder")
    cylinder.Label = "Native Cylinder"
    cylinder.Radius = 5.0
    cylinder.Height = 10.0
    body.Tip = cylinder
    document.recompute()
    source_revision = bridge.revisions.revision(document)
    face_name = next(
        f"Face{index}"
        for index, face in enumerate(cylinder.Shape.Faces, start=1)
        if len(
            [
                edge
                for edge in face.Edges
                if type(getattr(edge, "Curve", None)).__name__ == "Circle"
            ]
        )
        == 1
        and float(face.Area) == pytest.approx(25.0 * 3.141592653589793)
    )
    output_path = tmp_path / "circular-face.dxf"

    result = bridge.execute(
        "export_manufacturing",
        {
            "format": "dxf",
            "object_names": ["Cylinder"],
            "face_sub_element": face_name,
            "output_path": str(output_path),
            "dimensional_tolerance": 0.005,
        },
    )

    verification = result["verification"]
    assert result["verified"] is True
    assert result["state_revision"] == source_revision
    assert bridge.revisions.revision(document) == source_revision
    assert verification["passed"] is True
    assert len(verification["circle_diameter_deltas"]) == 1
    assert verification["circle_diameter_deltas"][0] < 0.005
    assert verification["scale"] == 1.0
    assert output_path.stat().st_size > 0
    assert App.ActiveDocument is document


def test_export_rejects_nonexistent_objects_and_missing_parent(
    export_session: tuple[BridgeDispatcher, Any],
    tmp_path: Path,
) -> None:
    bridge, _document = export_session

    with pytest.raises(WalterRpcError, match="parent directory"):
        bridge.execute(
            "export_manufacturing",
            {
                "format": "step",
                "object_names": ["Box"],
                "output_path": str(tmp_path / "missing" / "box.step"),
            },
        )
    with pytest.raises(WalterRpcError, match="not found") as exc_info:
        bridge.execute(
            "export_manufacturing",
            {
                "format": "step",
                "object_names": ["Missing"],
                "output_path": str(tmp_path / "box.step"),
            },
        )
    assert exc_info.value.error_code == "INVALID_REQUEST"
