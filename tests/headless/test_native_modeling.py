from __future__ import annotations

import tempfile
from collections.abc import Iterator
from math import pi
from typing import Any

import FreeCAD as App
import pytest

from walter_bridge.dispatcher import BridgeDispatcher
from walter_bridge.observer import capture_console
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


def offset_rectangle_geometry(
    x: float,
    y: float,
    width: float,
    height: float,
) -> list[dict[str, Any]]:
    return [
        {"type": "line", "start": [x, y], "end": [x + width, y]},
        {"type": "line", "start": [x + width, y], "end": [x + width, y + height]},
        {"type": "line", "start": [x + width, y + height], "end": [x, y + height]},
        {"type": "line", "start": [x, y + height], "end": [x, y]},
    ]


def offset_rectangle_constraints(
    x: float,
    y: float,
    width: float,
    height: float,
) -> list[dict[str, Any]]:
    constraints = rectangle_constraints(width, height, expressions=False)
    for constraint in constraints:
        if constraint.get("type") == "distance_x" and constraint.get("value") == 0:
            constraint["value"] = x
        elif constraint.get("type") == "distance_y" and constraint.get("value") == 0:
            constraint["value"] = y
    return constraints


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
    assert bool(document.BaseSketch.Visibility) is False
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


def test_arc_tangent_profile_uses_one_sketch_and_one_pad(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    model.call("create_body", {"body_name": "Body", "label": "Rounded Profile Body"})
    model.call(
        "create_sketch",
        {
            "body_name": "Body",
            "object_name": "Profile",
            "support_name": "XY_Plane",
        },
    )
    sketch_result = model.call(
        "add_sketch_geometry_and_constraints",
        {
            "object_name": "Profile",
            "geometry": [
                {"type": "line", "start": [0, 0], "end": [20, 0]},
                {"type": "line", "start": [20, 0], "end": [20, 10]},
                {"type": "line", "start": [20, 10], "end": [0, 10]},
                {
                    "type": "arc",
                    "center": [0, 5],
                    "radius": 5,
                    "start_angle": pi / 2,
                    "end_angle": 3 * pi / 2,
                },
            ],
            "constraints": [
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
                {"type": "horizontal", "geometry": 0},
                {"type": "vertical", "geometry": 1},
                {"type": "horizontal", "geometry": 2},
                {
                    "type": "tangent",
                    "first_geometry": 2,
                    "first_position": 2,
                    "second_geometry": 3,
                    "second_position": 1,
                },
                {
                    "type": "tangent",
                    "first_geometry": 3,
                    "first_position": 2,
                    "second_geometry": 0,
                    "second_position": 1,
                },
                {"type": "distance_x", "geometry": 0, "position": 1, "value": 0},
                {"type": "distance_y", "geometry": 0, "position": 1, "value": 0},
                {"type": "length", "geometry": 0, "value": 20},
                {"type": "length", "geometry": 1, "value": 10},
            ],
        },
    )
    pad_result = model.call(
        "add_pad",
        {
            "body_name": "Body",
            "sketch_name": "Profile",
            "object_name": "ProfilePad",
            "length": 3,
        },
    )

    assert sketch_result["sketch"]["solver_ok"] is True
    assert sketch_result["sketch"]["fully_constrained"] is True
    assert sketch_result["sketch"]["dof"] == 0
    assert pad_result["object"]["TypeId"] == "PartDesign::Pad"
    assert [
        obj.TypeId
        for obj in document.Body.Group
        if obj.TypeId == "Sketcher::SketchObject"
    ] == ["Sketcher::SketchObject"]
    assert [
        obj.TypeId for obj in document.Body.Group if obj.TypeId == "PartDesign::Pad"
    ] == ["PartDesign::Pad"]
    assert len(document.Body.Shape.Solids) == 1
    assert document.Body.Shape.isValid()
    assert document.Body.Shape.check(True) is None


def test_set_object_property_updates_expressions_values_and_profile_links(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    build_bracket(model)
    pad = document.BasePad
    body = document.Body
    original_children = list(document.BasePad.OutList)

    model.call(
        "set_object_property",
        {
            "object_name": "BasePad",
            "property_name": "Length",
            "mode": "expression",
            "expression": "Parameters.Height",
        },
    )
    assert ("Length", "Parameters.Height") in pad.ExpressionEngine
    assert body.Shape.BoundBox.ZLength == pytest.approx(10.0)

    model.call(
        "set_object_property",
        {
            "object_name": "BasePad",
            "property_name": "Length",
            "mode": "clear_expression",
        },
    )
    assert not any(item[0] == "Length" for item in pad.ExpressionEngine)

    model.call(
        "set_object_property",
        {
            "object_name": "BasePad",
            "property_name": "Length",
            "mode": "value",
            "value": 7,
        },
    )
    assert pad.Length.Value == pytest.approx(7.0)
    assert body.Shape.BoundBox.ZLength == pytest.approx(7.0)

    model.call(
        "create_sketch",
        {
            "body_name": "Body",
            "object_name": "ReplacementSketch",
            "support_name": "XY_Plane",
        },
    )
    model.call(
        "add_sketch_geometry_and_constraints",
        {
            "object_name": "ReplacementSketch",
            "geometry": rectangle_geometry(10, 5),
            "constraints": rectangle_constraints(10, 5),
        },
    )
    revision = model.revision
    model.call(
        "set_object_property",
        {
            "object_name": "BasePad",
            "property_name": "Profile",
            "mode": "reference",
            "references": [{"object_name": "ReplacementSketch"}],
        },
    )

    assert document.BasePad is pad
    assert document.Body is body
    profile = pad.Profile
    assert (profile[0] if isinstance(profile, tuple) else profile) is document.ReplacementSketch
    assert document.BaseSketch in original_children
    assert model.revision > revision
    assert body.Tip is pad
    assert len(body.Shape.Solids) == 1
    assert body.Shape.isValid()


def test_set_object_property_invalid_update_rolls_back_atomically(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    build_bracket(model)
    original_length = document.BasePad.Length.Value
    revision = model.revision

    with pytest.raises(WalterRpcError) as exc_info:
        model.call(
            "set_object_property",
            {
                "object_name": "BasePad",
                "property_name": "Length",
                "mode": "expression",
                "expression": "MissingParameters.Depth",
            },
        )

    assert exc_info.value.error_code in {"INVALID_REQUEST", "RECOMPUTE_FAILED"}
    assert document.BasePad.Length.Value == pytest.approx(original_length)
    assert document.BasePad.ExpressionEngine == [("Length", "Parameters.Depth")]
    assert model.revision == revision
    assert bridge.revisions.revision(document) == revision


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
    assert bool(document.HoleSketch.Visibility) is False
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


def test_native_revolution_from_fully_constrained_sketch(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    model.call("create_body", {"body_name": "Body", "label": "Revolved Body"})
    model.call(
        "create_sketch",
        {
            "body_name": "Body",
            "object_name": "Profile",
            "support_name": "XZ_Plane",
        },
    )
    model.call(
        "add_sketch_geometry_and_constraints",
        {
            "object_name": "Profile",
            "geometry": rectangle_geometry(6, 6),
            "constraints": [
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
                {"type": "distance_x", "geometry": 0, "position": 1, "value": 2},
                {"type": "distance_y", "geometry": 0, "position": 1, "value": 0},
                {"type": "length", "geometry": 0, "value": 6},
                {"type": "length", "geometry": 1, "value": 6},
            ],
        },
    )
    result = model.call(
        "add_revolution",
        {
            "body_name": "Body",
            "sketch_name": "Profile",
            "object_name": "Revolution",
            "axis_name": "V_Axis",
            "angle": 360,
        },
    )

    assert result["object"]["TypeId"] == "PartDesign::Revolution"
    assert document.Revolution.State == ["Up-to-date"]
    assert bool(document.Profile.Visibility) is False
    assert document.Body.Tip is document.Revolution
    assert len(document.Body.Shape.Solids) == 1
    assert document.Body.Shape.isValid()
    assert document.Body.Shape.Volume == pytest.approx(6 * 6 * 10 * 3.141592653589793)


def _add_centered_rect_sketch(
    model: Model,
    *,
    sketch_name: str,
    support_name: str,
    side: float,
) -> None:
    half = side / 2.0
    model.call(
        "create_sketch",
        {
            "body_name": "Body",
            "support_name": support_name,
            "object_name": sketch_name,
        },
    )
    model.call(
        "add_sketch_geometry_and_constraints",
        {
            "object_name": sketch_name,
            "geometry": [
                {"type": "line", "start": [-half, -half], "end": [half, -half]},
                {"type": "line", "start": [half, -half], "end": [half, half]},
                {"type": "line", "start": [half, half], "end": [-half, half]},
                {"type": "line", "start": [-half, half], "end": [-half, -half]},
            ],
            "constraints": [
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
                {"type": "distance_x", "geometry": 0, "position": 1, "value": -half},
                {"type": "distance_y", "geometry": 0, "position": 1, "value": -half},
                {"type": "length", "geometry": 0, "value": side},
                {"type": "length", "geometry": 1, "value": side},
            ],
        },
    )


def test_native_additive_and_subtractive_loft_preserve_one_solid(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    model.call("create_body", {"object_name": "Body"})
    model.call(
        "add_datum_plane",
        {
            "body_name": "Body",
            "object_name": "TopPlane",
            "support_name": "XY_Plane",
            "offset_z": 10.0,
        },
    )
    _add_centered_rect_sketch(
        model,
        sketch_name="OuterBottom",
        support_name="XY_Plane",
        side=20.0,
    )
    _add_centered_rect_sketch(
        model,
        sketch_name="OuterTop",
        support_name="TopPlane",
        side=10.0,
    )

    with pytest.raises(WalterRpcError) as empty_sections:
        model.call(
            "add_loft",
            {
                "body_name": "Body",
                "profile_sketch_name": "OuterBottom",
                "section_sketch_names": [],
                "object_name": "EmptyLoft",
            },
        )
    assert empty_sections.value.error_code == "INVALID_REQUEST"

    with pytest.raises(WalterRpcError) as duplicate_section:
        model.call(
            "add_loft",
            {
                "body_name": "Body",
                "profile_sketch_name": "OuterBottom",
                "section_sketch_names": ["OuterBottom"],
                "object_name": "DupLoft",
            },
        )
    assert duplicate_section.value.error_code == "INVALID_REQUEST"

    additive = model.call(
        "add_loft",
        {
            "body_name": "Body",
            "profile_sketch_name": "OuterBottom",
            "section_sketch_names": ["OuterTop"],
            "loft_type": "additive",
            "object_name": "OuterLoft",
            "ruled": True,
        },
    )
    assert additive["object"]["TypeId"] == "PartDesign::AdditiveLoft"
    assert document.OuterLoft.State == ["Up-to-date"]
    assert bool(document.OuterBottom.Visibility) is False
    assert bool(document.OuterTop.Visibility) is False
    assert document.Body.Tip is document.OuterLoft
    assert len(document.Body.Shape.Solids) == 1
    assert document.Body.Shape.isValid()
    expected_outer = (10.0 / 3.0) * (400.0 + 100.0 + 200.0)
    assert document.Body.Shape.Volume == pytest.approx(expected_outer, rel=1e-4)

    _add_centered_rect_sketch(
        model,
        sketch_name="InnerBottom",
        support_name="XY_Plane",
        side=6.0,
    )
    _add_centered_rect_sketch(
        model,
        sketch_name="InnerTop",
        support_name="TopPlane",
        side=4.0,
    )
    subtractive = model.call(
        "add_loft",
        {
            "body_name": "Body",
            "profile_sketch_name": "InnerBottom",
            "section_sketch_names": ["InnerTop"],
            "loft_type": "subtractive",
            "object_name": "InnerLoft",
            "ruled": True,
        },
    )
    assert subtractive["object"]["TypeId"] == "PartDesign::SubtractiveLoft"
    assert document.InnerLoft.State == ["Up-to-date"]
    assert document.Body.Tip is document.InnerLoft
    assert len(document.Body.Shape.Solids) == 1
    assert document.Body.Shape.isValid()
    expected_inner = (10.0 / 3.0) * (36.0 + 16.0 + 24.0)
    assert document.Body.Shape.Volume == pytest.approx(
        expected_outer - expected_inner,
        rel=1e-4,
    )


@pytest.mark.parametrize(
    ("dressup_type", "expected_type"),
    [("fillet", "PartDesign::Fillet"), ("chamfer", "PartDesign::Chamfer")],
)
@pytest.mark.parametrize(
    ("pattern_type", "pattern_options", "expected_pattern_type"),
    [
        (
            "linear",
            {"axis_name": "X_Axis", "occurrences": 2, "length": 10},
            "PartDesign::LinearPattern",
        ),
        (
            "polar",
            {"axis_name": "Z_Axis", "occurrences": 2, "angle": 10},
            "PartDesign::PolarPattern",
        ),
    ],
)
def test_native_pattern_and_dressup_preserve_one_solid(
    modeling_session: tuple[BridgeDispatcher, Any],
    dressup_type: str,
    expected_type: str,
    pattern_type: str,
    pattern_options: dict[str, Any],
    expected_pattern_type: str,
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    build_bracket(model)
    pattern = model.call(
        "add_pattern",
        {
            "body_name": "Body",
            "original_name": "BasePad",
            "object_name": "Pattern",
            "pattern_type": pattern_type,
            **pattern_options,
        },
    )
    assert pattern["object"]["TypeId"] == expected_pattern_type
    assert document.Body.Tip is document.Pattern
    assert len(document.Body.Shape.Solids) == 1

    edge = next(
        f"Edge{index}"
        for index, candidate in enumerate(document.Pattern.Shape.Edges, start=1)
        if candidate.Length > 0
    )
    dressup = model.call(
        "add_dressup",
        {
            "body_name": "Body",
            "base_name": "Pattern",
            "object_name": "EdgeDressup",
            "dressup_type": dressup_type,
            "sub_elements": [edge],
            "size": 0.5,
        },
    )

    assert dressup["object"]["TypeId"] == expected_type
    assert document.Body.Tip is document.EdgeDressup
    assert len(document.Body.Shape.Solids) == 1
    assert document.Body.Shape.isValid()


@pytest.mark.parametrize("dressup_type", ["fillet", "chamfer"])
def test_structural_feature_inserts_before_existing_dressup(
    modeling_session: tuple[BridgeDispatcher, Any],
    dressup_type: str,
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    build_bracket(model)
    vertical_edge = next(
        f"Edge{index}"
        for index, edge in enumerate(document.BasePad.Shape.Edges, start=1)
        if abs(edge.Length - 5.0) < 1e-7
        and abs(float(edge.CenterOfMass.x)) < 1e-7
        and abs(float(edge.CenterOfMass.y)) < 1e-7
    )
    model.call(
        "add_dressup",
        {
            "body_name": "Body",
            "base_name": "BasePad",
            "object_name": "EdgeDressup",
            "dressup_type": dressup_type,
            "sub_elements": [vertical_edge],
            "size": 0.5,
        },
    )
    model.call(
        "add_datum_plane",
        {
            "body_name": "Body",
            "object_name": "BossPlane",
            "support_name": "XY_Plane",
            "offset_z": 5.0,
        },
    )
    model.call(
        "create_sketch",
        {
            "body_name": "Body",
            "object_name": "BossSketch",
            "support_name": "BossPlane",
        },
    )
    model.call(
        "add_sketch_geometry_and_constraints",
        {
            "object_name": "BossSketch",
            "geometry": offset_rectangle_geometry(5.0, 2.0, 10.0, 6.0),
            "constraints": offset_rectangle_constraints(5.0, 2.0, 10.0, 6.0),
        },
    )

    with capture_console(App) as console:
        result = model.call(
            "add_pad",
            {
                "body_name": "Body",
                "sketch_name": "BossSketch",
                "object_name": "BossPad",
                "length": 2.0,
            },
        )

    invalid_link_messages = [
        entry["message"]
        for entry in console.entries
        if "invalid edge link" in entry["message"].casefold()
        or "missing element reference" in entry["message"].casefold()
    ]
    assert invalid_link_messages == []
    assert document.Body.Tip is document.EdgeDressup
    assert document.EdgeDressup.Base[0] is document.BossPad
    assert len(document.EdgeDressup.Base[1]) == 1
    assert document.Body.Group.index(document.BossPad) < document.Body.Group.index(
        document.EdgeDressup
    )
    assert len(document.Body.Shape.Solids) == 1
    assert document.Body.Shape.isValid()
    assert result["dressup_insertion"]["restored_tip"] == "EdgeDressup"
    assert result["dressup_insertion"]["inserted_before"] == ["EdgeDressup"]


def test_ambiguous_dressup_rebase_aborts_structural_insertion(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    build_bracket(model)
    top_edge = next(
        f"Edge{index}"
        for index, edge in enumerate(document.BasePad.Shape.Edges, start=1)
        if abs(edge.Length - 20.0) < 1e-7
        and abs(float(edge.CenterOfMass.z) - 5.0) < 1e-7
        and abs(float(edge.CenterOfMass.y)) < 1e-7
    )
    model.call(
        "add_dressup",
        {
            "body_name": "Body",
            "base_name": "BasePad",
            "object_name": "TopFillet",
            "dressup_type": "fillet",
            "sub_elements": [top_edge],
            "size": 0.5,
        },
    )
    model.call(
        "add_datum_plane",
        {
            "body_name": "Body",
            "object_name": "BossPlane",
            "support_name": "XY_Plane",
            "offset_z": 5.0,
        },
    )
    model.call(
        "create_sketch",
        {
            "body_name": "Body",
            "object_name": "BossSketch",
            "support_name": "BossPlane",
        },
    )
    model.call(
        "add_sketch_geometry_and_constraints",
        {
            "object_name": "BossSketch",
            "geometry": offset_rectangle_geometry(5.0, 0.0, 10.0, 6.0),
            "constraints": offset_rectangle_constraints(5.0, 0.0, 10.0, 6.0),
        },
    )
    revision = model.revision
    original_volume = document.Body.Shape.Volume
    original_tip = document.Body.Tip
    original_base = document.TopFillet.Base[0]
    original_sub_elements = list(document.TopFillet.Base[1])

    with pytest.raises(WalterRpcError) as rejected:
        bridge.execute(
            "add_pad",
            {
                "expected_revision": revision,
                "body_name": "Body",
                "sketch_name": "BossSketch",
                "object_name": "BossPad",
                "length": 2.0,
            },
        )

    assert rejected.value.error_code == "RECOMPUTE_FAILED"
    assert rejected.value.data["sub_element"] == top_edge
    assert bridge.revisions.revision(document) == revision
    assert document.getObject("BossPad") is None
    assert document.Body.Tip is original_tip
    assert document.TopFillet.Base[0] is original_base
    assert list(document.TopFillet.Base[1]) == original_sub_elements
    assert document.Body.Shape.Volume == pytest.approx(original_volume)


def test_generated_face_datum_plane_requires_explicit_tnp_override(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    build_bracket(model)
    top_face = next(
        f"Face{index}"
        for index, face in enumerate(document.BasePad.Shape.Faces, start=1)
        if abs(face.CenterOfMass.z - 5.0) < 1e-7
        and face.Area == pytest.approx(200.0)
    )

    revision = model.revision
    with pytest.raises(WalterRpcError) as rejected:
        bridge.execute(
            "add_datum_plane",
            {
                "expected_revision": revision,
                "body_name": "Body",
                "object_name": "RejectedPlane",
                "support_name": "BasePad",
                "support_sub_element": top_face,
            },
        )
    assert rejected.value.error_code == "INVALID_REQUEST"
    assert bridge.revisions.revision(document) == revision

    result = model.call(
        "add_datum_plane",
        {
            "body_name": "Body",
            "object_name": "FacePlane",
            "support_name": "BasePad",
            "support_sub_element": top_face,
            "allow_generated_face": True,
        },
    )
    assert result["support"]["SubElement"] == top_face
    assert "TNP_WARNING" in result["support"]
    assert document.FacePlane.TypeId == "PartDesign::Plane"
    assert document.FacePlane.State == ["Up-to-date"]


def test_controlled_python_updates_live_document_atomically(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    build_bracket(model)
    result = model.call(
        "execute_freecad_python",
        {
            "reason": "Apply a one-off native VarSet calculation",
            "code": (
                "document.getObject('Parameters').Depth = 7\n"
                "result['depth'] = document.getObject('Parameters').Depth.Value\n"
            ),
        },
    )

    assert result["result"] == {"depth": 7.0}
    assert document.Parameters.Depth.Value == 7.0
    assert document.BasePad.Shape.BoundBox.ZLength == 7.0


def test_invalid_dressup_and_unsafe_python_abort_without_revision(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    build_bracket(model)
    revision = model.revision
    original_volume = document.Body.Shape.Volume

    with pytest.raises(WalterRpcError):
        bridge.execute(
            "add_dressup",
            {
                "expected_revision": revision,
                "body_name": "Body",
                "base_name": "BasePad",
                "object_name": "InvalidFillet",
                "dressup_type": "fillet",
                "sub_elements": ["Edge1"],
                "size": 100,
            },
        )
    assert bridge.revisions.revision(document) == revision
    assert document.getObject("InvalidFillet") is None
    assert document.Body.Tip is document.BasePad
    assert document.Body.Shape.Volume == pytest.approx(original_volume)

    with pytest.raises(WalterRpcError) as rejected:
        bridge.execute(
            "execute_freecad_python",
            {
                "expected_revision": revision,
                "reason": "Unsafe import probe",
                "code": "import os\n",
            },
        )
    assert rejected.value.error_code == "INVALID_REQUEST"
    assert bridge.revisions.revision(document) == revision
    assert document.Body.Shape.Volume == pytest.approx(original_volume)


def test_geometry_audit_classifies_clear_contact_and_overlap_without_mutation(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    model.call(
        "create_box",
        {
            "body_name": "FirstBody",
            "object_name": "FirstBox",
            "length": 10,
            "width": 10,
            "height": 10,
        },
    )
    model.call(
        "create_box",
        {
            "body_name": "SecondBody",
            "object_name": "SecondBox",
            "length": 10,
            "width": 10,
            "height": 10,
        },
    )

    expected_classifications = [
        (10.2, "clear"),
        (10.0, "clear"),
        (9.5, "collision"),
    ]
    for x_position, expected in expected_classifications:
        document.SecondBody.Placement = App.Placement(
            App.Vector(x_position, 0, 0),
            App.Rotation(),
        )
        document.recompute()
        revision_before = bridge.revisions.revision(document)
        original_volume = document.SecondBox.Shape.Volume
        result = bridge.execute(
            "audit_geometry",
            {
                "doc_name": document.Name,
                "object_names": ["FirstBox", "SecondBox"],
                "interference_threshold": 0.05,
            },
        )

        assert result["state_revision"] == revision_before
        assert bridge.revisions.revision(document) == revision_before
        assert document.SecondBox.Shape.Volume == pytest.approx(original_volume)
        assert result["valid_geometry"] is True
        assert result["objects"][0]["Name"] == "FirstBox"
        assert result["objects"][0]["volume"] == pytest.approx(1000.0)
        assert result["objects"][0]["center_of_mass"] == pytest.approx([5.0, 5.0, 5.0])
        assert result["objects"][1]["bounding_box"]["x_min"] == pytest.approx(x_position)
        assert result["objects"][1]["center_of_mass"] == pytest.approx(
            [x_position + 5.0, 5.0, 5.0]
        )
        assert result["pairs"][0]["classification"] == expected
        assert result["interference"] is (expected == "collision")

    document.SecondBody.Placement = App.Placement(
        App.Vector(9.5, 0, 0),
        App.Rotation(),
    )
    document.recompute()
    strict = bridge.execute(
        "audit_geometry",
        {
            "object_names": ["FirstBox", "SecondBox"],
            "interference_threshold": 100.0,
        },
    )
    assert strict["pairs"][0]["common_volume"] == pytest.approx(50.0)
    assert strict["pairs"][0]["classification"] == "contact_or_noise"
    assert strict["interference"] is False


def test_controlled_python_proxy_rejects_cross_document_links(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    external_name = "WalterExternalDocument"
    if external_name in App.listDocuments():
        App.closeDocument(external_name)
    external = App.newDocument(external_name)
    try:
        external_object = external.addObject("PartDesign::Feature", "ExternalFeature")
        external_object.Label = "External Label"
        with tempfile.TemporaryDirectory(prefix="walter-cross-doc-") as directory:
            document.saveAs(f"{directory}/managed.FCStd")
            external.saveAs(f"{directory}/external.FCStd")
            link = document.addObject("App::Link", "ExternalLink")
            link.LinkedObject = external_object
            document.recompute()
            revision = bridge.revisions.revision(document)

            with pytest.raises(WalterRpcError) as rejected:
                bridge.execute(
                    "execute_freecad_python",
                    {
                        "expected_revision": revision,
                        "doc_name": document.Name,
                        "reason": "Cross-document mutation probe",
                        "code": (
                            "document.getObject('ExternalLink').LinkedObject."
                            "Label = 'Mutated Label'\n"
                        ),
                    },
                )

            assert rejected.value.error_code == "INVALID_REQUEST"
            assert "another document" in rejected.value.message
            assert bridge.revisions.revision(document) == revision
            assert external_object.Label == "External Label"
    finally:
        if external_name in App.listDocuments():
            App.closeDocument(external_name)


def test_countersunk_pattern_and_capability_contract(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    build_bracket(model)
    capabilities = bridge.execute("get_workbench_capabilities", {})

    sheetmetal = capabilities["workbenches"]["sheetmetal"]
    assert sheetmetal["status"] in {"available", "unavailable", "unverified"}

    model.call(
        "create_varset",
        {
            "varset_name": "Fasteners",
            "parameters": [
                {"name": "HoleDiameter", "type": "length", "value": 3.2},
                {"name": "CountersinkDiameter", "type": "length", "value": 6.4},
                {"name": "HoleDepth", "type": "length", "value": 6},
                {"name": "CountersinkDepth", "type": "length", "value": 2},
            ],
        },
    )
    top_face = next(
        f"Face{index}"
        for index, face in enumerate(document.BasePad.Shape.Faces, start=1)
        if abs(float(face.CenterOfMass.z) - 5.0) < 1e-7
        and abs(float(face.Area) - 200.0) < 1e-7
    )
    before_volume = float(document.Body.Shape.Volume)
    result = model.call(
        "add_countersunk_hole_pattern",
        {
            "body_name": "Body",
            "support_name": "BasePad",
            "support_sub_element": top_face,
            "allow_generated_face": True,
            "object_name": "Mounting",
            "centers": [[5, 2.5], [15, 2.5], [5, 7.5], [15, 7.5]],
            "hole_diameter": 3.2,
            "hole_diameter_expression": "Fasteners.HoleDiameter",
            "countersink_diameter": 6.4,
            "countersink_diameter_expression": "Fasteners.CountersinkDiameter",
            "hole_depth": 6,
            "hole_depth_expression": "Fasteners.HoleDepth",
            "countersink_depth": 2,
            "countersink_depth_expression": "Fasteners.CountersinkDepth",
        },
    )

    assert result["center_count"] == 4
    assert "TNP_WARNING" in result["support"]
    assert all(item["fully_constrained"] for item in result["sketches"])
    assert document.MountingHoleSketch.FullyConstrained
    assert document.MountingCountersinkSketch.FullyConstrained
    assert document.MountingHoles.TypeId == "PartDesign::Pocket"
    assert document.MountingCountersinks.TypeId == "PartDesign::Pocket"
    assert ("Length", "Fasteners.HoleDepth") in document.MountingHoles.ExpressionEngine
    assert (
        "Length",
        "Fasteners.CountersinkDepth",
    ) in document.MountingCountersinks.ExpressionEngine
    assert len(document.Body.Shape.Solids) == 1
    assert document.Body.Shape.isValid()
    assert float(document.Body.Shape.Volume) < before_volume

    if sheetmetal["status"] != "available":
        revision = model.revision
        with pytest.raises(WalterRpcError) as rejected:
            bridge.execute(
                "add_sheetmetal_base_wall",
                {
                    "expected_revision": revision,
                    "body_name": "Body",
                    "sketch_name": "BaseSketch",
                    "thickness": 1,
                },
            )
        assert rejected.value.error_code == "WORKBENCH_UNAVAILABLE"
        assert rejected.value.data["capability"]["status"] == sheetmetal["status"]
        assert bridge.revisions.revision(document) == revision


def test_native_sheetmetal_base_bend_unfold_and_verified_export(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    capability = bridge.execute("get_workbench_capabilities", {})["workbenches"][
        "sheetmetal"
    ]
    if capability["status"] != "available":
        pytest.skip(f"SheetMetal is {capability['status']}")

    model = Model(bridge)
    model.call(
        "create_body",
        {"body_name": "SheetBody", "label": "Sheet Metal Body"},
    )
    model.call(
        "create_varset",
        {
            "varset_name": "SheetParameters",
            "parameters": [
                {"name": "Thickness", "type": "length", "value": 1},
                {"name": "WallLength", "type": "length", "value": 20},
                {"name": "BendRadius", "type": "length", "value": 1},
                {"name": "BendAngle", "type": "angle", "value": 90},
            ],
        },
    )
    model.call(
        "create_sketch",
        {
            "body_name": "SheetBody",
            "object_name": "SheetSketch",
            "support_name": "XY_Plane",
        },
    )
    model.call(
        "add_sketch_geometry_and_constraints",
        {
            "object_name": "SheetSketch",
            "geometry": rectangle_geometry(20, 10),
            "constraints": rectangle_constraints(20, 10, expressions=False),
        },
    )
    base = model.call(
        "add_sheetmetal_base_wall",
        {
            "body_name": "SheetBody",
            "sketch_name": "SheetSketch",
            "thickness": 1,
            "thickness_expression": "SheetParameters.Thickness",
            "length": 50,
            "radius": 1,
            "radius_expression": "SheetParameters.BendRadius",
            "object_name": "BaseWall",
            "label": "Native Base Wall",
        },
    )

    assert base["source_operation"] == "base_wall"
    assert document.BaseWall.TypeId == "PartDesign::FeaturePython"
    assert document.BaseWall.Proxy.__class__.__name__ == "SMBaseBend"
    assert ("Thickness", "SheetParameters.Thickness") in document.BaseWall.ExpressionEngine
    assert len(document.BaseWall.Shape.Solids) == 1
    assert document.BaseWall.Shape.isValid()

    bend = model.call(
        "add_sheetmetal_bend",
        {
            "base_name": "BaseWall",
            "sub_element": "Edge1",
            "angle": 90,
            "angle_expression": "SheetParameters.BendAngle",
            "radius": 1,
            "radius_expression": "SheetParameters.BendRadius",
            "length": 20,
            "length_expression": "SheetParameters.WallLength",
            "object_name": "Bend",
            "label": "Native Bend",
        },
    )

    assert bend["source_operation"] == "bend"
    assert document.Bend.Proxy.__class__.__name__ == "SMBendWall"
    assert ("angle", "SheetParameters.BendAngle") in document.Bend.ExpressionEngine
    assert ("radius", "SheetParameters.BendRadius") in document.Bend.ExpressionEngine
    assert ("length", "SheetParameters.WallLength") in document.Bend.ExpressionEngine
    assert document.SheetBody.Tip is document.Bend
    assert len(document.SheetBody.Shape.Solids) == 1
    assert document.SheetBody.Shape.isValid()

    revision_before_dfm = bridge.revisions.revision(document)
    object_count_before_dfm = len(document.Objects)
    shape_before_dfm = document.Bend.Shape.copy()
    sheetmetal_dfm = bridge.execute(
        "audit_dfm",
        {
            "doc_name": document.Name,
            "process": "sheet_metal",
            "object_names": ["Bend"],
            "min_bend_radius_factor": 1.01,
            "min_bend_feature_clearance": 0.0,
        },
    )
    assert bridge.revisions.revision(document) == revision_before_dfm
    assert len(document.Objects) == object_count_before_dfm
    assert document.Bend.Shape.Volume == pytest.approx(shape_before_dfm.Volume)
    assert not sheetmetal_dfm["scope_limitations"]
    assert [
        finding["code"]
        for finding in sheetmetal_dfm["violations"]
        if finding["code"] != "INVALID_GEOMETRY"
    ] == ["MIN_BEND_RADIUS"]
    assert sheetmetal_dfm["highlighted"] == []

    model.call(
        "set_parameter",
        {
            "container_name": "SheetParameters",
            "parameter_name": "Thickness",
            "value": 1.2,
        },
    )
    assert document.BaseWall.Thickness.Value == pytest.approx(1.2)
    assert document.SheetBody.Shape.isValid()

    unfold = model.call(
        "unfold_sheetmetal",
        {
            "object_name": "Bend",
            "face_sub_element": "Face5",
            "unfold_object_name": "FlatPattern",
            "label": "Verified Flat Pattern",
        },
    )

    assert unfold["source_operation"] == "unfold"
    assert document.FlatPattern.TypeId == "Part::FeaturePython"
    assert document.FlatPattern.Proxy.__class__.__name__ == "SMUnfold"
    assert document.FlatPattern.baseObject[0] is document.SheetBody
    assert list(document.FlatPattern.baseObject[1]) == ["Bend.Face5"]
    assert len(document.FlatPattern.Shape.Solids) == 1
    assert document.FlatPattern.Shape.isValid()
    assert document.FlatPattern.Shape.Volume == pytest.approx(document.Bend.Shape.Volume)

    planar_faces = [
        (index, face)
        for index, face in enumerate(document.FlatPattern.Shape.Faces, start=1)
        if face.Surface.TypeId == "Part::GeomPlane"
        and abs(float(face.normalAt(0, 0).z)) > 0.999
    ]
    export_face_index, _export_face = max(
        planar_faces,
        key=lambda item: float(item[1].Area),
    )
    with tempfile.TemporaryDirectory(prefix="walter-sheetmetal-") as directory:
        output_path = f"{directory}/flat-pattern.dxf"
        exported = bridge.execute(
            "export_manufacturing",
            {
                "format": "dxf",
                "object_names": ["FlatPattern"],
                "face_sub_element": f"Face{export_face_index}",
                "output_path": output_path,
                "dimensional_tolerance": 0.005,
            },
        )
        assert exported["verified"] is True
        assert exported["verification"]["scale"] == 1.0
        assert exported["verification"]["max_bounding_box_delta"] <= 0.005

    names_before = {obj.Name for obj in document.Objects}
    revision_before = model.revision
    tip_before = document.SheetBody.Tip
    with pytest.raises(WalterRpcError):
        bridge.execute(
            "add_sheetmetal_bend",
            {
                "expected_revision": revision_before,
                "base_name": "Bend",
                "sub_element": "Edge1",
                "angle": 90,
                "radius": 1,
                "angle_expression": "MissingParameters.Angle",
                "object_name": "BrokenBend",
            },
        )
    assert {obj.Name for obj in document.Objects} == names_before
    assert document.SheetBody.Tip is tip_before
    assert bridge.revisions.revision(document) == revision_before


def test_set_object_property_repoints_cross_document_link_and_tracks_delta(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    left_doc_name = "WalterCrossDocLeft"
    right_doc_name = "WalterCrossDocRight"
    unsaved_doc_name = "WalterCrossDocUnsaved"
    for name in (left_doc_name, right_doc_name, unsaved_doc_name):
        if name in App.listDocuments():
            App.closeDocument(name)
    left_doc = App.newDocument(left_doc_name)
    right_doc = App.newDocument(right_doc_name)
    unsaved_doc = App.newDocument(unsaved_doc_name)
    try:
        left_body = left_doc.addObject("PartDesign::Body", "Body")
        left_box = left_body.newObject("PartDesign::AdditiveBox", "Box")
        left_box.Length = 10.0
        left_box.Width = 10.0
        left_box.Height = 10.0
        left_doc.recompute()

        right_body = right_doc.addObject("PartDesign::Body", "Body")
        right_box = right_body.newObject("PartDesign::AdditiveBox", "Box")
        right_box.Length = 10.0
        right_box.Width = 10.0
        right_box.Height = 10.0
        right_doc.recompute()

        unsaved_body = unsaved_doc.addObject("PartDesign::Body", "Body")
        unsaved_body.newObject("PartDesign::AdditiveBox", "Box")
        unsaved_doc.recompute()

        local_body = document.addObject("PartDesign::Body", "LocalBody")
        local_box = local_body.newObject("PartDesign::AdditiveBox", "LocalBox")
        local_box.Length = 10.0
        local_box.Width = 10.0
        local_box.Height = 10.0
        link = document.addObject("App::Link", "StopperLink")
        link.LinkedObject = local_body
        document.recompute()

        pad_body = document.addObject("PartDesign::Body", "PadBody")
        pad_body.newObject("PartDesign::Pad", "Pad")
        document.recompute()

        with tempfile.TemporaryDirectory(prefix="walter-cross-doc-link-") as directory:
            # Unsaved target document must fail cleanly before mutating
            rev_unsaved_target = bridge.revisions.revision(document)
            left_doc.saveAs(f"{directory}/left.FCStd")
            right_doc.saveAs(f"{directory}/right.FCStd")
            with pytest.raises(WalterRpcError) as unsaved_target_err:
                bridge.execute(
                    "set_object_property",
                    {
                        "expected_revision": rev_unsaved_target,
                        "doc_name": document.Name,
                        "object_name": "StopperLink",
                        "property_name": "LinkedObject",
                        "mode": "reference",
                        "references": [{"object_name": f"{left_doc_name}#Body"}],
                    },
                )
            assert unsaved_target_err.value.error_code == "INVALID_REQUEST"
            assert "must be saved" in unsaved_target_err.value.message
            assert link.LinkedObject is local_body
            assert bridge.revisions.revision(document) == rev_unsaved_target

            # Save target document now
            document.saveAs(f"{directory}/assembly.FCStd")
            rev_before_unsaved_src = bridge.revisions.revision(document)

            # Unsaved source document must fail cleanly
            with pytest.raises(WalterRpcError) as unsaved_src_err:
                bridge.execute(
                    "set_object_property",
                    {
                        "expected_revision": rev_before_unsaved_src,
                        "doc_name": document.Name,
                        "object_name": "StopperLink",
                        "property_name": "LinkedObject",
                        "mode": "reference",
                        "references": [
                            {
                                "object_name": "Body",
                                "source_doc_name": unsaved_doc_name,
                            }
                        ],
                    },
                )
            assert unsaved_src_err.value.error_code == "INVALID_REQUEST"
            assert "must be saved" in unsaved_src_err.value.message
            assert link.LinkedObject is local_body
            assert bridge.revisions.revision(document) == rev_before_unsaved_src

            # Non-XLink property must reject cross-document reference cleanly
            with pytest.raises(WalterRpcError) as non_xlink_err:
                bridge.execute(
                    "set_object_property",
                    {
                        "expected_revision": rev_before_unsaved_src,
                        "doc_name": document.Name,
                        "object_name": "Pad",
                        "property_name": "Profile",
                        "mode": "reference",
                        "references": [{"object_name": f"{left_doc_name}#Body"}],
                    },
                )
            assert non_xlink_err.value.error_code == "INVALID_REQUEST"
            assert "does not support cross-document" in non_xlink_err.value.message
            assert bridge.revisions.revision(document) == rev_before_unsaved_src

            # Record baseline inspect snapshot before repointing to identical external geometry
            baseline = bridge.execute(
                "inspect_document",
                {"doc_name": document.Name},
            )
            baseline_rev = baseline["state_revision"]

            # 1) Repoint local -> external via DocName#ObjectName syntax
            repointed = bridge.execute(
                "set_object_property",
                {
                    "expected_revision": baseline_rev,
                    "doc_name": document.Name,
                    "object_name": "StopperLink",
                    "property_name": "LinkedObject",
                    "mode": "reference",
                    "references": [{"object_name": f"{left_doc_name}#Body"}],
                },
            )
            assert repointed["before"] == "LocalBody"
            assert repointed["after"] == f"{left_doc_name}#Body"
            assert link.LinkedObject is left_body
            assert link.LinkedObject.Document.Name == left_doc_name
            assert float(link.Shape.Volume) == pytest.approx(1000.0)

            # query_document qualifies cross-doc LinkedObject and Children
            queried = bridge.execute(
                "query_document",
                {
                    "doc_name": document.Name,
                    "object_names": ["StopperLink"],
                    "fields": ["identity", "properties"],
                    "property_names": ["LinkedObject"],
                    "compact": False,
                },
            )
            obj_payload = queried["objects"][0]
            assert obj_payload["properties"]["LinkedObject"] == f"{left_doc_name}#Body"
            assert f"{left_doc_name}#Body" in obj_payload["Children"]

            # Delta inspect detects repointing despite identical geometry
            delta = bridge.execute(
                "inspect_document",
                {"doc_name": document.Name, "since_revision": baseline_rev},
            )
            assert delta["delta"] is True
            assert "StopperLink" in {item["Name"] for item in delta["modified"]}

            # audit_geometry succeeds on external link
            audit = bridge.execute(
                "audit_geometry",
                {"doc_name": document.Name, "object_names": ["StopperLink"]},
            )
            assert audit["valid_geometry"] is True

            # 2) Repoint to another external doc via explicit source_doc_name
            repointed_right = bridge.execute(
                "set_object_property",
                {
                    "expected_revision": repointed["state_revision"],
                    "doc_name": document.Name,
                    "object_name": "StopperLink",
                    "property_name": "LinkedObject",
                    "mode": "reference",
                    "references": [
                        {
                            "object_name": "Body",
                            "source_doc_name": right_doc_name,
                        }
                    ],
                },
            )
            assert repointed_right["before"] == f"{left_doc_name}#Body"
            assert repointed_right["after"] == f"{right_doc_name}#Body"
            assert link.LinkedObject is right_body

            # Native undo restores left external target cleanly
            document.undo()
            document.recompute()
            assert link.LinkedObject is left_body

            # Remove now-unused local body via cleanup_model_tree
            rev_after_undo = bridge.revisions.revision(document)
            cleaned = bridge.execute(
                "cleanup_model_tree",
                {
                    "expected_revision": rev_after_undo,
                    "doc_name": document.Name,
                    "delete_object_names": ["LocalBody"],
                },
            )
            assert [item["Name"] for item in cleaned["deleted_objects"]] == ["LocalBody"]
            assert document.getObject("LocalBody") is None
            assert link.LinkedObject is left_body
    finally:
        for name in (left_doc_name, right_doc_name, unsaved_doc_name):
            if name in App.listDocuments():
                App.closeDocument(name)


def _cylinder_faces(shape: Any) -> list[Any]:
    return [
        face
        for face in shape.Faces
        if face.Surface.__class__.__name__ == "Cylinder"
    ]


def _build_centered_plate(model: Model, *, half_x: float = 40.0, half_y: float = 30.0) -> None:
    model.call("create_body", {"body_name": "Body", "label": "Pattern Body"})
    model.call(
        "create_sketch",
        {
            "body_name": "Body",
            "object_name": "PlateSketch",
            "support_name": "XY_Plane",
        },
    )
    model.call(
        "add_sketch_geometry_and_constraints",
        {
            "object_name": "PlateSketch",
            "geometry": [
                {"type": "line", "start": [-half_x, -half_y], "end": [half_x, -half_y]},
                {"type": "line", "start": [half_x, -half_y], "end": [half_x, half_y]},
                {"type": "line", "start": [half_x, half_y], "end": [-half_x, half_y]},
                {"type": "line", "start": [-half_x, half_y], "end": [-half_x, -half_y]},
            ],
            "constraints": [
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
                {"type": "vertical", "geometry": 1},
                {"type": "horizontal", "geometry": 2},
                {"type": "vertical", "geometry": 3},
                {"type": "distance_x", "geometry": 0, "position": 1, "value": -half_x},
                {"type": "distance_y", "geometry": 0, "position": 1, "value": -half_y},
                {"type": "length", "geometry": 0, "value": half_x * 2},
                {"type": "length", "geometry": 1, "value": half_y * 2},
            ],
        },
    )
    model.call(
        "add_pad",
        {
            "body_name": "Body",
            "sketch_name": "PlateSketch",
            "object_name": "BasePad",
            "length": 10.0,
        },
    )


def _add_circle_feature(
    model: Model,
    *,
    feature_type: str,
    sketch_name: str,
    feature_name: str,
    cx: float,
    cy: float,
    radius: float,
    length: float,
    offset_z: float = 10.0,
) -> None:
    support_name = "XY_Plane"
    if offset_z != 0.0:
        support_name = f"{sketch_name}Plane"
        model.call(
            "add_datum_plane",
            {
                "body_name": "Body",
                "object_name": support_name,
                "support_name": "XY_Plane",
                "offset_z": offset_z,
            },
        )
    model.call(
        "create_sketch",
        {
            "body_name": "Body",
            "object_name": sketch_name,
            "support_name": support_name,
        },
    )
    model.call(
        "add_sketch_geometry_and_constraints",
        {
            "object_name": sketch_name,
            "geometry": [{"type": "circle", "center": [cx, cy], "radius": radius}],
            "constraints": [
                {"type": "radius", "geometry": 0, "value": radius},
                {"type": "distance_x", "geometry": 0, "position": 3, "value": cx},
                {"type": "distance_y", "geometry": 0, "position": 3, "value": cy},
            ],
        },
    )
    model.call(
        feature_type,
        {
            "body_name": "Body",
            "sketch_name": sketch_name,
            "object_name": feature_name,
            "length": length,
        },
    )


def test_add_pattern_mirrored_origin_and_datum_plane(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    _build_centered_plate(model)
    _add_circle_feature(
        model,
        feature_type="add_pocket",
        sketch_name="HoleSketch",
        feature_name="HolePocket",
        cx=12.0,
        cy=10.0,
        radius=2.5,
        length=10.0,
    )

    mirrored_x = model.call(
        "add_pattern",
        {
            "body_name": "Body",
            "original_name": "HolePocket",
            "pattern_type": "mirrored",
            "mirror_plane_name": "YZ_Plane",
            "object_name": "MirrorX",
        },
    )
    assert mirrored_x["object"]["TypeId"] == "PartDesign::Mirrored"
    assert mirrored_x["pattern_type"] == "mirrored"
    assert mirrored_x["mirror_plane"]["TypeId"] == "App::Plane"
    assert document.Body.Tip is document.MirrorX
    assert len(document.Body.Shape.Solids) == 1
    assert document.Body.Shape.isValid()
    assert len(_cylinder_faces(document.Body.Shape)) == 2

    model.call(
        "add_datum_plane",
        {
            "body_name": "Body",
            "object_name": "MidPlane",
            "support_name": "XZ_Plane",
        },
    )
    mirrored_y = model.call(
        "add_pattern",
        {
            "body_name": "Body",
            "original_name": "HolePocket",
            "pattern_type": "mirrored",
            "mirror_plane_name": "MidPlane",
            "object_name": "MirrorY",
        },
    )
    assert mirrored_y["object"]["TypeId"] == "PartDesign::Mirrored"
    assert mirrored_y["mirror_plane"]["Name"] == "MidPlane"
    assert document.Body.Tip is document.MirrorY
    assert len(document.Body.Shape.Solids) == 1
    assert document.Body.Shape.isValid()
    cyls_after_y = _cylinder_faces(document.Body.Shape)
    assert len(cyls_after_y) == 3
    assert min(float(face.Surface.Center.y) for face in cyls_after_y) < 0.0


def test_add_pattern_multi_originals_mirrored(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    _build_centered_plate(model)
    _add_circle_feature(
        model,
        feature_type="add_pad",
        sketch_name="BossSketch",
        feature_name="BossPad",
        cx=15.0,
        cy=0.0,
        radius=6.0,
        length=6.0,
    )
    _add_circle_feature(
        model,
        feature_type="add_pocket",
        sketch_name="BossHoleSketch",
        feature_name="BossHole",
        cx=15.0,
        cy=0.0,
        radius=2.5,
        length=6.0,
        offset_z=16.0,
    )

    result = model.call(
        "add_pattern",
        {
            "body_name": "Body",
            "original_names": ["BossPad", "BossHole"],
            "pattern_type": "mirrored",
            "mirror_plane_name": "YZ_Plane",
            "object_name": "MirroredBossPair",
        },
    )
    assert result["original"]["Name"] == "BossPad"
    assert [item["Name"] for item in result["originals"]] == ["BossPad", "BossHole"]
    assert len(document.Body.Shape.Solids) == 1
    assert document.Body.Shape.isValid()
    assert len(_cylinder_faces(document.Body.Shape)) == 4


def test_add_pattern_reversed_and_occurrences_expression(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    _build_centered_plate(model)
    model.call(
        "create_varset",
        {
            "varset_name": "Params",
            "parameters": [{"name": "CountX", "type": "integer", "value": 2}],
        },
    )
    _add_circle_feature(
        model,
        feature_type="add_pocket",
        sketch_name="HoleSketch",
        feature_name="HolePocket",
        cx=15.0,
        cy=0.0,
        radius=2.5,
        length=10.0,
    )

    result = model.call(
        "add_pattern",
        {
            "body_name": "Body",
            "original_name": "HolePocket",
            "pattern_type": "linear",
            "axis_name": "X_Axis",
            "occurrences": 2,
            "occurrences_expression": "Params.CountX",
            "length": 25.0,
            "reversed": True,
            "object_name": "RevPattern",
        },
    )
    assert result["reversed"] is True
    assert document.RevPattern.Reversed is True
    assert int(document.RevPattern.Occurrences) == 2
    cyls = _cylinder_faces(document.Body.Shape)
    assert len(cyls) == 2
    assert min(float(face.Surface.Center.x) for face in cyls) < 0.0

    model.call(
        "set_parameter",
        {
            "container_name": "Params",
            "parameter_name": "CountX",
            "value": 3,
        },
    )
    assert int(document.RevPattern.Occurrences) == 3
    assert len(_cylinder_faces(document.Body.Shape)) == 3
    assert document.Body.Shape.isValid()


def test_add_pattern_multitransform_grid_and_linear_mirrored_before_dressup(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    _build_centered_plate(model)
    _add_circle_feature(
        model,
        feature_type="add_pocket",
        sketch_name="HoleSketch",
        feature_name="HolePocket",
        cx=-20.0,
        cy=-10.0,
        radius=2.5,
        length=10.0,
    )

    grid = model.call(
        "add_pattern",
        {
            "body_name": "Body",
            "original_name": "HolePocket",
            "pattern_type": "linear",
            "axis_name": "X_Axis",
            "occurrences": 3,
            "length": 40.0,
            "object_name": "HoleGrid",
            "secondary_pattern": {
                "pattern_type": "linear",
                "axis_name": "Y_Axis",
                "occurrences": 2,
                "length": 20.0,
            },
        },
    )
    assert grid["object"]["TypeId"] == "PartDesign::MultiTransform"
    assert grid["pattern_type"] == "multi_transform"
    assert grid["transformations"] == ["HoleGridPrimary", "HoleGridSecondary"]
    group_names = {obj.Name for obj in document.Body.Group}
    assert {"HoleGrid", "HoleGridPrimary", "HoleGridSecondary"}.issubset(group_names)
    assert len(document.Body.Shape.Solids) == 1
    assert document.Body.Shape.isValid()
    assert len(_cylinder_faces(document.Body.Shape)) == 6

    # Verify linear + mirrored MultiTransform inserted before a trailing Fillet dress-up
    name2 = "WalterMultiTransformDressupTest"
    if name2 in App.listDocuments():
        App.closeDocument(name2)
    doc2 = App.newDocument(name2)
    try:
        App.setActiveDocument(name2)
        m2 = Model(bridge)
        _build_centered_plate(m2)
        m2.call(
            "add_datum_plane",
            {
                "body_name": "Body",
                "object_name": "MidPlane",
                "support_name": "XZ_Plane",
            },
        )
        _add_circle_feature(
            m2,
            feature_type="add_pocket",
            sketch_name="HoleSketch",
            feature_name="HolePocket",
            cx=-20.0,
            cy=10.0,
            radius=2.5,
            length=10.0,
        )
        corner_edge = next(
            f"Edge{idx}"
            for idx, edge in enumerate(doc2.HolePocket.Shape.Edges, start=1)
            if abs(edge.Length - 10.0) < 1e-6
            and abs(float(edge.CenterOfMass.x) + 40.0) < 1e-6
            and abs(float(edge.CenterOfMass.y) + 30.0) < 1e-6
        )
        m2.call(
            "add_dressup",
            {
                "body_name": "Body",
                "base_name": "HolePocket",
                "object_name": "EdgeFillet",
                "dressup_type": "fillet",
                "sub_elements": [corner_edge],
                "size": 1.0,
            },
        )
        mt = m2.call(
            "add_pattern",
            {
                "body_name": "Body",
                "original_name": "HolePocket",
                "pattern_type": "linear",
                "axis_name": "X_Axis",
                "occurrences": 3,
                "length": 40.0,
                "object_name": "HoleLinMir",
                "secondary_pattern": {
                    "pattern_type": "mirrored",
                    "mirror_plane_name": "MidPlane",
                },
            },
        )
        assert mt["object"]["TypeId"] == "PartDesign::MultiTransform"
        assert mt["dressup_insertion"] is not None
        assert mt["dressup_insertion"]["restored_tip"] == "EdgeFillet"
        assert doc2.Body.Tip is doc2.EdgeFillet
        assert len(doc2.Body.Shape.Solids) == 1
        assert doc2.Body.Shape.isValid()
        hole_cyls = [
            face
            for face in _cylinder_faces(doc2.Body.Shape)
            if abs(float(face.Surface.Radius) - 2.5) < 1e-6
        ]
        assert len(hole_cyls) == 6
        assert len(_cylinder_faces(doc2.Body.Shape)) == 7
    finally:
        if name2 in App.listDocuments():
            App.closeDocument(name2)
        if document.Name in App.listDocuments():
            App.setActiveDocument(document.Name)


def test_add_pattern_multitransform_atomic_rollback_and_revision_mismatch(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    bridge, document = modeling_session
    model = Model(bridge)
    _build_centered_plate(model, half_x=20.0, half_y=20.0)
    _add_circle_feature(
        model,
        feature_type="add_pad",
        sketch_name="BossSketch",
        feature_name="BossPad",
        cx=10.0,
        cy=0.0,
        radius=3.0,
        length=5.0,
    )

    objs_before = {obj.Name for obj in document.Objects}
    group_before = {obj.Name for obj in document.Body.Group}
    tip_before = document.Body.Tip.Name
    rev_before = model.revision

    with pytest.raises(WalterRpcError) as exc_info:
        bridge.execute(
            "add_pattern",
            {
                "body_name": "Body",
                "original_name": "BossPad",
                "pattern_type": "linear",
                "axis_name": "X_Axis",
                "occurrences": 2,
                "length": 60.0,
                "object_name": "BadGrid",
                "secondary_pattern": {
                    "pattern_type": "linear",
                    "axis_name": "Y_Axis",
                    "occurrences": 2,
                    "length": 60.0,
                },
                "expected_revision": rev_before,
            },
        )
    assert exc_info.value.error_code == "RECOMPUTE_FAILED"
    assert {obj.Name for obj in document.Objects} == objs_before
    assert {obj.Name for obj in document.Body.Group} == group_before
    assert document.Body.Tip.Name == tip_before
    assert bridge.revisions.revision(document) == rev_before

    with pytest.raises(WalterRpcError) as rev_exc:
        bridge.execute(
            "add_pattern",
            {
                "body_name": "Body",
                "original_name": "BossPad",
                "pattern_type": "mirrored",
                "mirror_plane_name": "YZ_Plane",
                "object_name": "StaleMirror",
                "expected_revision": rev_before + 99,
            },
        )
    assert rev_exc.value.error_code == "REVISION_MISMATCH"
    assert {obj.Name for obj in document.Objects} == objs_before


def _cone_faces(shape: Any) -> list[Any]:
    import Part

    return [face for face in shape.Faces if isinstance(face.Surface, Part.Cone)]


def test_countersunk_hole_pattern_conical_countersink_and_varset_sweep(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    import math

    bridge, document = modeling_session
    model = Model(bridge)
    _build_centered_plate(model, half_x=30.0, half_y=20.0)
    model.call(
        "create_varset",
        {
            "varset_name": "Fasteners",
            "parameters": [
                {"name": "HoleDiameter", "value": 4.3, "type": "length"},
                {
                    "name": "CountersinkDiameter",
                    "value": 8.4,
                    "type": "length",
                },
                {"name": "HoleDepth", "value": 8.0, "type": "length"},
                {
                    "name": "CountersinkAngle",
                    "value": 90.0,
                    "type": "angle",
                },
            ],
        },
    )
    model.call(
        "add_datum_plane",
        {
            "body_name": "Body",
            "object_name": "TopPlane",
            "support_name": "XY_Plane",
            "offset_z": 10.0,
        },
    )
    before_volume = float(document.Body.Shape.Volume)
    result = model.call(
        "add_countersunk_hole_pattern",
        {
            "body_name": "Body",
            "support_name": "TopPlane",
            "object_name": "CSMount",
            "hole_cut_type": "countersink",
            "centers": [[-15.0, -8.0], [15.0, -8.0], [-15.0, 8.0], [15.0, 8.0]],
            "hole_diameter": 4.3,
            "hole_diameter_expression": "Fasteners.HoleDiameter",
            "countersink_diameter": 8.4,
            "countersink_diameter_expression": "Fasteners.CountersinkDiameter",
            "hole_depth": 8.0,
            "hole_depth_expression": "Fasteners.HoleDepth",
            "countersink_angle_deg": 90.0,
            "countersink_angle_expression": "Fasteners.CountersinkAngle",
        },
    )

    assert result["hole_cut_type"] == "countersink"
    assert result["center_count"] == 4
    assert result["hole_feature"]["TypeId"] == "PartDesign::Hole"
    assert len(result["sketches"]) == 1
    assert result["sketches"][0]["fully_constrained"] is True
    assert result["sketches"][0]["dof"] == 0
    assert document.CSMountHoles.TypeId == "PartDesign::Hole"
    assert document.CSMountHoles.HoleCutType == "Countersink"
    assert document.CSMountHoles.DrillPoint == "Flat"
    assert document.CSMountHoles.DepthType == "Dimension"
    assert ("Diameter", "Fasteners.HoleDiameter") in document.CSMountHoles.ExpressionEngine
    assert (
        "HoleCutDiameter",
        "Fasteners.CountersinkDiameter",
    ) in document.CSMountHoles.ExpressionEngine
    assert (
        "HoleCutCountersinkAngle",
        "Fasteners.CountersinkAngle",
    ) in document.CSMountHoles.ExpressionEngine
    assert ("Depth", "Fasteners.HoleDepth") in document.CSMountHoles.ExpressionEngine
    assert document.Body.Shape.isValid()
    assert len(document.Body.Shape.Solids) == 1
    assert float(document.Body.Shape.Volume) < before_volume

    cones = _cone_faces(document.Body.Shape)
    assert len(cones) == 4
    for cone in cones:
        half_angle_deg = math.degrees(abs(float(cone.Surface.SemiAngle)))
        assert half_angle_deg == pytest.approx(45.0, abs=0.5)

    audit = bridge.execute(
        "audit_geometry",
        {
            "doc_name": document.Name,
            "object_names": ["Body"],
            "force_bop_check": True,
        },
    )
    assert audit["valid_geometry"] is True
    assert audit["objects"][0]["bop_check"]["valid"] is True

    # VarSet sweep: verify zero recompute errors and updated cone angle (82 -> 41 deg half-angle)
    model.call(
        "set_parameter",
        {"container_name": "Fasteners", "parameter_name": "HoleDiameter", "value": 4.5},
    )
    model.call(
        "set_parameter",
        {
            "container_name": "Fasteners",
            "parameter_name": "CountersinkDiameter",
            "value": 9.0,
        },
    )
    model.call(
        "set_parameter",
        {
            "container_name": "Fasteners",
            "parameter_name": "CountersinkAngle",
            "value": 82.0,
        },
    )
    assert "Error" not in getattr(document.CSMountHoles, "State", [])
    assert document.Body.Shape.isValid()
    assert len(document.Body.Shape.Solids) == 1
    cones_after = _cone_faces(document.Body.Shape)
    assert len(cones_after) == 4
    for cone in cones_after:
        half_angle_deg = math.degrees(abs(float(cone.Surface.SemiAngle)))
        assert half_angle_deg == pytest.approx(41.0, abs=0.5)


def test_countersunk_hole_pattern_through_all_reversed_dressup_and_rollback(
    modeling_session: tuple[BridgeDispatcher, Any],
) -> None:
    import math

    import FreeCAD as App

    bridge, document = modeling_session
    model = Model(bridge)
    _build_centered_plate(model, half_x=30.0, half_y=20.0)
    # Attach to XY_Plane (z=0, normal +Z): reversed=True cuts +Z into the plate.
    before_volume = float(document.Body.Shape.Volume)
    cs_result = model.call(
        "add_countersunk_hole_pattern",
        {
            "body_name": "Body",
            "support_name": "XY_Plane",
            "object_name": "BottomCS",
            "hole_cut_type": "countersink",
            "centers": [[-15.0, 0.0], [15.0, 0.0]],
            "hole_diameter": 4.0,
            "countersink_diameter": 8.0,
            "through_all": True,
            "reversed": True,
        },
    )
    assert cs_result["through_all"] is True
    assert cs_result["reversed"] is True
    assert document.BottomCSHoles.DepthType == "ThroughAll"
    assert document.BottomCSHoles.Reversed is True
    assert len(document.Body.Shape.Solids) == 1
    assert document.Body.Shape.isValid()
    assert float(document.Body.Shape.Volume) < before_volume
    cones = _cone_faces(document.Body.Shape)
    assert len(cones) == 2
    for cone in cones:
        assert math.degrees(abs(float(cone.Surface.SemiAngle))) == pytest.approx(
            45.0, abs=0.5
        )

    # Test counterbore with through_all=True and reversed=True
    volume_after_cs = float(document.Body.Shape.Volume)
    cb_result = model.call(
        "add_countersunk_hole_pattern",
        {
            "body_name": "Body",
            "support_name": "XY_Plane",
            "object_name": "BottomCB",
            "hole_cut_type": "counterbore",
            "centers": [[0.0, -10.0]],
            "hole_diameter": 3.4,
            "countersink_diameter": 6.2,
            "countersink_depth": 3.0,
            "through_all": True,
            "reversed": True,
        },
    )
    assert cb_result["hole_cut_type"] == "counterbore"
    assert cb_result["through_all"] is True
    assert cb_result["reversed"] is True
    assert document.BottomCBHoles.Type == "ThroughAll"
    assert document.BottomCBHoles.Reversed is True
    assert document.BottomCBCountersinks.Reversed is True
    assert len(document.Body.Shape.Solids) == 1
    assert document.Body.Shape.isValid()
    assert float(document.Body.Shape.Volume) < volume_after_cs

    # Test dress-up rebase (ADR-0019) with hole_cut_type="countersink"
    name2 = "CountersinkDressupDoc"
    if name2 in App.listDocuments():
        App.closeDocument(name2)
    doc2 = App.newDocument(name2)
    try:
        App.setActiveDocument(name2)
        m2 = Model(bridge)
        _build_centered_plate(m2, half_x=30.0, half_y=20.0)
        edge_name = next(
            f"Edge{i}"
            for i, edge in enumerate(doc2.BasePad.Shape.Edges, start=1)
            if abs(float(edge.BoundBox.ZLength) - 10.0) < 1e-6
            and float(edge.CenterOfMass.x) > 29.0
            and float(edge.CenterOfMass.y) > 19.0
        )
        m2.call(
            "add_dressup",
            {
                "body_name": "Body",
                "base_name": "BasePad",
                "dressup_type": "fillet",
                "object_name": "CornerFillet",
                "sub_elements": [edge_name],
                "size": 2.0,
            },
        )
        m2.call(
            "add_datum_plane",
            {
                "body_name": "Body",
                "object_name": "TopPlane",
                "support_name": "XY_Plane",
                "offset_z": 10.0,
            },
        )
        inserted = m2.call(
            "add_countersunk_hole_pattern",
            {
                "body_name": "Body",
                "support_name": "TopPlane",
                "object_name": "RebasedCS",
                "hole_cut_type": "countersink",
                "centers": [[-10.0, 0.0], [10.0, 0.0]],
                "hole_diameter": 4.0,
                "countersink_diameter": 8.0,
                "hole_depth": 6.0,
            },
        )
        assert inserted["dressup_insertion"] is not None
        assert "CornerFillet" in inserted["dressup_insertion"]["inserted_before"]
        assert inserted["dressup_insertion"]["restored_tip"] == "CornerFillet"
        assert doc2.Body.Tip is doc2.CornerFillet
        assert doc2.Body.Shape.isValid()
        assert len(doc2.Body.Shape.Solids) == 1
        assert len(_cone_faces(doc2.Body.Shape)) == 2
    finally:
        if name2 in App.listDocuments():
            App.closeDocument(name2)
        if document.Name in App.listDocuments():
            App.setActiveDocument(document.Name)

    # Validation errors, atomic rollback, and REVISION_MISMATCH
    objs_before = {obj.Name for obj in document.Objects}
    group_before = {obj.Name for obj in document.Body.Group}
    tip_before = document.Body.Tip.Name
    rev_before = model.revision

    with pytest.raises(WalterRpcError) as bad_depth:
        bridge.execute(
            "add_countersunk_hole_pattern",
            {
                "body_name": "Body",
                "support_name": "XY_Plane",
                "object_name": "BadCSDepth",
                "hole_cut_type": "countersink",
                "centers": [[0.0, 10.0]],
                "hole_diameter": 4.0,
                "countersink_diameter": 8.0,
                "hole_depth": 5.0,
                "countersink_depth": 2.0,
                "expected_revision": rev_before,
            },
        )
    assert bad_depth.value.error_code == "INVALID_REQUEST"
    assert {obj.Name for obj in document.Objects} == objs_before
    assert {obj.Name for obj in document.Body.Group} == group_before
    assert document.Body.Tip.Name == tip_before

    with pytest.raises(WalterRpcError) as bad_through_expr:
        bridge.execute(
            "add_countersunk_hole_pattern",
            {
                "body_name": "Body",
                "support_name": "XY_Plane",
                "object_name": "BadThroughExpr",
                "hole_cut_type": "countersink",
                "centers": [[0.0, 10.0]],
                "hole_diameter": 4.0,
                "countersink_diameter": 8.0,
                "through_all": True,
                "hole_depth_expression": "Fasteners.HoleDepth",
                "expected_revision": rev_before,
            },
        )
    assert bad_through_expr.value.error_code == "INVALID_REQUEST"
    assert {obj.Name for obj in document.Objects} == objs_before

    with pytest.raises(WalterRpcError) as rev_exc:
        bridge.execute(
            "add_countersunk_hole_pattern",
            {
                "body_name": "Body",
                "support_name": "XY_Plane",
                "object_name": "StaleCS",
                "hole_cut_type": "countersink",
                "centers": [[0.0, 10.0]],
                "hole_diameter": 4.0,
                "countersink_diameter": 8.0,
                "through_all": True,
                "expected_revision": rev_before + 99,
            },
        )
    assert rev_exc.value.error_code == "REVISION_MISMATCH"
    assert {obj.Name for obj in document.Objects} == objs_before
