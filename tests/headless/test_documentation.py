from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import FreeCAD as App
import pytest

from walter_bridge.dispatcher import BridgeDispatcher
from walter_bridge.protocol import WalterRpcError


@pytest.fixture
def documentation_session() -> Iterator[tuple[BridgeDispatcher, Any]]:
    name = "WalterDocumentationTest"
    if name in App.listDocuments():
        App.closeDocument(name)
    document = App.newDocument(name)
    document.UndoMode = 1
    dispatcher = BridgeDispatcher(App, gui=None)
    dispatcher.revisions.attach(App)
    try:
        yield dispatcher, document
    finally:
        dispatcher.revisions.detach(App)
        if name in App.listDocuments():
            App.closeDocument(name)


def _create_box(bridge: BridgeDispatcher) -> dict[str, Any]:
    return bridge.execute(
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


def test_semantic_snapshot_is_deterministic_and_read_only(
    documentation_session: tuple[BridgeDispatcher, Any],
    tmp_path: Path,
) -> None:
    bridge, document = documentation_session
    created = _create_box(bridge)
    parameters = bridge.execute(
        "create_varset",
        {
            "expected_revision": int(created["state_revision"]),
            "parameters": [{"name": "Gauge", "type": "length", "value": 2.5}],
        },
    )
    sketch_created = bridge.execute(
        "create_sketch",
        {
            "expected_revision": int(parameters["state_revision"]),
            "body_name": "Body",
            "object_name": "SnapshotSketch",
        },
    )
    sketch_constrained = bridge.execute(
        "add_sketch_geometry_and_constraints",
        {
            "expected_revision": int(sketch_created["state_revision"]),
            "object_name": "SnapshotSketch",
            "geometry": [
                {
                    "type": "circle",
                    "center": [5, 5],
                    "radius": 2.5,
                }
            ],
            "constraints": [
                {"type": "distance_x", "geometry": 0, "position": 3, "value": 5},
                {"type": "distance_y", "geometry": 0, "position": 3, "value": 5},
                {"type": "radius", "geometry": 0, "value": 2.5},
            ],
        },
    )
    source_revision = int(sketch_constrained["state_revision"])
    output_path = tmp_path / "bracket.fcstd.snapshot.json"

    first = bridge.execute(
        "export_semantic_snapshot",
        {"output_path": str(output_path)},
    )
    first_bytes = output_path.read_bytes()
    second = bridge.execute(
        "export_semantic_snapshot",
        {"output_path": str(output_path), "overwrite": True},
    )

    assert first["state_revision"] == second["state_revision"] == source_revision
    assert bridge.revisions.revision(document) == source_revision
    assert first["sha256"] == second["sha256"]
    assert output_path.read_bytes() == first_bytes
    snapshot = json.loads(first_bytes)
    assert snapshot["schema_version"] == 1
    assert snapshot["document"]["state_revision"] == source_revision
    assert next(item for item in snapshot["objects"] if item["Name"] == "Box")[
        "shape"
    ]["bounding_box"]["x_length"] == pytest.approx(20.0)
    parameter_set = next(
        item for item in snapshot["objects"] if item["Name"] == "Parameters"
    )
    assert parameter_set["properties"]["Gauge"]["value"] == pytest.approx(2.5)
    sketch = next(
        item for item in snapshot["objects"] if item["Name"] == "SnapshotSketch"
    )
    assert sketch["sketch"]["fully_constrained"] is True
    assert [constraint["type"] for constraint in sketch["sketch"]["constraints"]] == [
        "DistanceX",
        "DistanceY",
        "Radius",
    ]
    assert first["object_count"] == len(document.Objects)


def test_semantic_snapshot_tracks_model_change_and_saved_default(
    documentation_session: tuple[BridgeDispatcher, Any],
    tmp_path: Path,
) -> None:
    bridge, document = documentation_session
    created = _create_box(bridge)
    source_path = tmp_path / "drawing.FCStd"
    document.saveAs(str(source_path))
    output_path = tmp_path / "drawing.fcstd.snapshot.json"

    first = bridge.execute("export_semantic_snapshot", {})
    resized = bridge.execute(
        "resize_box",
        {
            "expected_revision": int(created["state_revision"]),
            "object_name": "Box",
            "length": 25,
        },
    )
    second = bridge.execute(
        "export_semantic_snapshot",
        {"overwrite": True},
    )

    assert first["output_path"] == str(output_path)
    assert first["sha256"] != second["sha256"]
    assert second["state_revision"] == resized["state_revision"]
    snapshot = json.loads(output_path.read_text(encoding="utf-8"))
    box = next(item for item in snapshot["objects"] if item["Name"] == "Box")
    assert box["properties"]["Length"]["value"] == pytest.approx(25.0)


def test_unsaved_snapshot_requires_explicit_output_path(
    documentation_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, _document = documentation_session

    with pytest.raises(WalterRpcError, match="Unsaved") as exc_info:
        bridge.execute("export_semantic_snapshot", {})

    assert exc_info.value.error_code == "INVALID_REQUEST"


def test_native_techdraw_page_is_linked_and_one_step_undoable(
    documentation_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = documentation_session
    created = _create_box(bridge)
    source_object_names = [obj.Name for obj in document.Objects]

    drawing = bridge.execute(
        "create_techdraw_page",
        {
            "expected_revision": int(created["state_revision"]),
            "object_names": ["Box"],
        },
    )

    assert drawing["page"]["TypeId"] == "TechDraw::DrawPage"
    assert drawing["template"]["TypeId"] == "TechDraw::DrawSVGTemplate"
    assert [view["Label"] for view in drawing["projection_group"]["views"]] == [
        "Front",
        "Top",
        "Right",
    ]
    assert [item["expected_value"] for item in drawing["dimensions"]] == [
        20.0,
        5.0,
        10.0,
    ]
    for item in drawing["dimensions"]:
        dimension = document.getObject(item["Name"])
        assert dimension.TypeId == "TechDraw::DrawViewDimension"
        assert dimension.References2D

    document.undo()
    assert all(document.getObject(name) is not None for name in source_object_names)
    assert document.getObject(drawing["page"]["Name"]) is None
    assert document.Box.Shape.BoundBox.XLength == pytest.approx(20.0)


def test_native_techdraw_metadata_and_layout_are_export_ready(
    documentation_session: tuple[BridgeDispatcher, Any],
    tmp_path: Path,
) -> None:
    bridge, document = documentation_session
    created = _create_box(bridge)
    parameters = bridge.execute(
        "create_varset",
        {
            "expected_revision": int(created["state_revision"]),
            "parameters": [
                {"name": "PartName", "type": "string", "value": "Machined Bracket"},
                {"name": "Material", "type": "string", "value": "Al 6061"},
                {"name": "Revision", "type": "string", "value": "A"},
                {"name": "HoleDiameter", "type": "length", "value": 4},
            ],
        },
    )

    drawing = bridge.execute(
        "create_techdraw_page",
        {
            "expected_revision": int(parameters["state_revision"]),
            "object_names": ["Box"],
            "scale": 0.5,
            "hole_callouts": [
                {
                    "object_name": "Box",
                    "diameter_mm": document.Parameters.HoleDiameter.Value,
                    "type": "through",
                }
            ],
        },
    )

    assert drawing["hidden_lines"] == "HardHidden"
    assert drawing["title_block"] == {
        "part_name": "Machined Bracket",
        "material": "Al 6061",
        "scale": "1:2",
        "revision": "A",
    }
    assert drawing["hole_callouts"][0]["diameter_mm"] == pytest.approx(4.0)
    assert drawing["layout"]["valid"] is True
    assert document.getObject(drawing["page"]["Name"]).Scale == pytest.approx(
        drawing["scale"]
    )

    output = tmp_path / "bracket.pdf"
    with pytest.raises(WalterRpcError) as exc_info:
        bridge.execute(
            "export_techdraw_pdf",
            {
                "output_path": str(output),
                "overwrite": True,
                "page_name": drawing["page"]["Name"],
            },
        )
    assert exc_info.value.error_code == "WORKBENCH_UNAVAILABLE"
    assert not output.exists()
