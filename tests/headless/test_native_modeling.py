from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import FreeCAD as App
import pytest

from walter_bridge.dispatcher import BridgeDispatcher
from walter_bridge.protocol import WalterRpcError


@pytest.fixture
def modeling_session() -> Iterator[tuple[BridgeDispatcher, Any]]:
    name = "WalterNativeModelingTest"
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


class Model:
    def __init__(self, bridge: BridgeDispatcher) -> None:
        self.bridge = bridge
        self.revision = 0

    def call(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        result = self.bridge.execute(
            method,
            {
                **params,
                "expected_revision": self.revision,
            },
        )
        self.revision = int(result["state_revision"])
        return result


def rectangle_geometry(width: float, height: float) -> list[dict[str, Any]]:
    return [
        {"type": "line", "start": [0, 0], "end": [width, 0]},
        {"type": "line", "start": [width, 0], "end": [width, height]},
        {"type": "line", "start": [width, height], "end": [0, height]},
        {"type": "line", "start": [0, height], "end": [0, 0]},
    ]


def rectangle_constraints(
    width: float, height: float, *, expressions: bool = True
) -> list[dict[str, Any]]:
    width_constraint: dict[str, Any] = {
        "type": "length",
        "geometry": 0,
        "value": width,
        "name": "Width",
    }
    height_constraint: dict[str, Any] = {
        "type": "length",
        "geometry": 1,
        "value": height,
        "name": "Height",
    }
    if expressions:
        width_constraint["expression"] = "Parameters.Width"
        height_constraint["expression"] = "Parameters.Height"
    return [
        {
            "type": "coincident",
            "first_geometry": 0,
            "first_position": 2,
            "second_geometry": 1,
            "second_position": 1,
        },
        {
            "type": "coincident",
            "first_geometry": 1,
            "first_position": 2,
            "second_geometry": 2,
            "second_position": 1,
        },
        {
            "type": "coincident",
            "first_geometry": 2,
            "first_position": 2,
            "second_geometry": 3,
            "second_position": 1,
        },
        {
            "type": "coincident",
            "first_geometry": 3,
            "first_position": 2,
            "second_geometry": 0,
            "second_position": 1,
        },
        {"type": "horizontal", "geometry": 0},
        {"type": "horizontal", "geometry": 2},
        {"type": "vertical", "geometry": 1},
        {"type": "vertical", "geometry": 3},
        {"type": "distance_x", "geometry": 0, "position": 1, "value": 0},
        {"type": "distance_y", "geometry": 0, "position": 1, "value": 0},
        width_constraint,
        height_constraint,
    ]


def build_bracket(model: Model) -> None:
    model.call("create_body", {"body_name": "Body", "label": "Bracket Body"})
    model.call(
        "create_varset",
        {
            "varset_name": "Parameters",
            "parameters": [
                {"name": "Width", "type": "length", "value": 20},
                {"name": "Height", "type": "length", "value": 10},
                {"name": "Depth", "type": "length", "value": 5},
            ],
        },
    )
    model.call(
        "create_sketch",
        {
            "body_name": "Body",
            "object_name": "BaseSketch",
            "support_name": "XY_Plane",
        },
    )
    sketch = model.call(
        "add_sketch_geometry_and_constraints",
        {
            "object_name": "BaseSketch",
            "geometry": rectangle_geometry(20, 10),
            "constraints": rectangle_constraints(20, 10),
        },
    )
    assert sketch["sketch"]["fully_constrained"] is True
    model.call(
        "add_pad",
        {
            "body_name": "Body",
            "sketch_name": "BaseSketch",
            "object_name": "BasePad",
            "length_expression": "Parameters.Depth",
        },
    )


def test_varset_driven_native_bracket_and_stress_sweep(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    build_bracket(model)

    assert document.BaseSketch.TypeId == "Sketcher::SketchObject"
    assert document.BaseSketch.FullyConstrained
    assert document.BasePad.TypeId == "PartDesign::Pad"
    assert ("Length", "Parameters.Depth") in document.BasePad.ExpressionEngine
    assert (".Constraints.Width", "Parameters.Width") in document.BaseSketch.ExpressionEngine
    assert len(document.Body.Shape.Solids) == 1
    assert document.Body.Shape.isValid()

    permutations = [
        (14.0, 7.0, 3.5),
        (26.0, 13.0, 6.5),
        (16.0, 8.0, 4.0),
        (24.0, 12.0, 6.0),
        (18.0, 9.0, 4.5),
        (22.0, 11.0, 5.5),
        (15.0, 7.5, 3.75),
        (25.0, 12.5, 6.25),
        (19.0, 9.5, 4.75),
        (21.0, 10.5, 5.25),
    ]
    for width, height, depth in permutations:
        for parameter, value in zip(
            ("Width", "Height", "Depth"),
            (width, height, depth),
            strict=True,
        ):
            model.call(
                "set_parameter",
                {
                    "container_name": "Parameters",
                    "parameter_name": parameter,
                    "value": value,
                },
            )
        assert document.BaseSketch.FullyConstrained
        assert len(document.Body.Shape.Solids) == 1
        assert document.Body.Shape.isValid()
        assert document.Body.Shape.check(True) is None
        assert document.Body.Shape.BoundBox.XLength == pytest.approx(width)
        assert document.Body.Shape.BoundBox.YLength == pytest.approx(height)
        assert document.Body.Shape.BoundBox.ZLength == pytest.approx(depth)


def test_datum_plane_sketch_and_native_pocket(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    build_bracket(model)
    face_count = len(document.BasePad.Shape.Faces)
    topology_change = model.call(
        "add_sketch_geometry_and_constraints",
        {
            "object_name": "BaseSketch",
            "geometry": [{"type": "circle", "center": [12, 5], "radius": 1}],
            "constraints": [
                {
                    "type": "distance_x",
                    "geometry": 4,
                    "position": 3,
                    "value": 12,
                    "name": "InnerCenterX",
                },
                {
                    "type": "distance_y",
                    "geometry": 4,
                    "position": 3,
                    "value": 5,
                    "name": "InnerCenterY",
                },
                {
                    "type": "radius",
                    "geometry": 4,
                    "value": 1,
                    "name": "InnerRadius",
                },
            ],
        },
    )
    assert topology_change["sketch"]["fully_constrained"] is True
    assert len(document.BasePad.Shape.Faces) != face_count
    assert document.BasePad.Shape.isValid()
    model.call(
        "create_varset",
        {
            "varset_name": "HoleParameters",
            "parameters": [
                {"name": "Radius", "type": "length", "value": 2},
                {"name": "PocketDepth", "type": "length", "value": 6},
                {"name": "PlaneOffset", "type": "length", "value": 0},
            ],
        },
    )
    model.call(
        "add_datum_plane",
        {
            "body_name": "Body",
            "object_name": "HolePlane",
            "support_name": "XY_Plane",
            "offset_expression": "HoleParameters.PlaneOffset",
        },
    )
    model.call(
        "create_sketch",
        {
            "body_name": "Body",
            "object_name": "HoleSketch",
            "support_name": "HolePlane",
        },
    )
    result = model.call(
        "add_sketch_geometry_and_constraints",
        {
            "object_name": "HoleSketch",
            "geometry": [
                {"type": "circle", "center": [5, 5], "radius": 2},
            ],
            "constraints": [
                {
                    "type": "distance_x",
                    "geometry": 0,
                    "position": 3,
                    "value": 5,
                    "name": "CenterX",
                },
                {
                    "type": "distance_y",
                    "geometry": 0,
                    "position": 3,
                    "value": 5,
                    "name": "CenterY",
                },
                {
                    "type": "radius",
                    "geometry": 0,
                    "value": 2,
                    "name": "Radius",
                    "expression": "HoleParameters.Radius",
                },
            ],
        },
    )
    assert result["sketch"]["fully_constrained"] is True
    model.call(
        "add_pocket",
        {
            "body_name": "Body",
            "sketch_name": "HoleSketch",
            "object_name": "ThroughHole",
            "length_expression": "HoleParameters.PocketDepth",
        },
    )

    assert document.HolePlane.TypeId == "PartDesign::Plane"
    assert document.HoleSketch.State == ["Up-to-date"]
    assert document.ThroughHole.TypeId == "PartDesign::Pocket"
    assert len(document.Body.Shape.Solids) == 1
    assert document.Body.Shape.isValid()
    assert document.Body.Shape.Volume < 20 * 10 * 5


def test_unsupported_support_aborts_without_revision(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    model.call("create_body", {"body_name": "Body"})
    revision = model.revision
    face = document.addObject("PartDesign::Feature", "GeneratedFace")
    document.recompute()
    human_revision = bridge.revisions.revision(document)

    with pytest.raises(WalterRpcError) as exc_info:
        bridge.execute(
            "create_sketch",
            {
                "expected_revision": revision,
                "body_name": "Body",
                "object_name": "Sketch",
                "support_name": face.Name,
            },
        )

    assert exc_info.value.error_code == "REVISION_MISMATCH"
    assert bridge.revisions.revision(document) == human_revision
    with pytest.raises(WalterRpcError) as type_error:
        bridge.execute(
            "create_sketch",
            {
                "expected_revision": human_revision,
                "body_name": "Body",
                "object_name": "Sketch",
                "support_name": face.Name,
            },
        )
    assert type_error.value.error_code == "INVALID_REQUEST"
    assert document.getObject("Sketch") is None
