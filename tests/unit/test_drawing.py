from types import SimpleNamespace

import pytest

from walter_bridge.drawing import (
    _automatic_hole_callouts,
    _centerlines,
    _populate_title_block,
    _resolve_projection_views,
    _title_block,
    _view_layout,
)
from walter_bridge.protocol import WalterRpcError


class _ProjectionGroup:
    def __init__(self) -> None:
        self.views = {
            "Front": SimpleNamespace(Label="Front"),
            "Top": SimpleNamespace(Label="Top"),
            "Right": SimpleNamespace(Label="Right"),
        }

    def getItemByLabel(self, label: str) -> SimpleNamespace | None:
        return self.views.get(label)


def test_resolve_projection_views_all_labels() -> None:
    front, top, right = _resolve_projection_views(_ProjectionGroup())
    assert (front.Label, top.Label, right.Label) == ("Front", "Top", "Right")


def test_resolve_projection_views_missing_label() -> None:
    group = _ProjectionGroup()
    del group.views["Top"]
    with pytest.raises(WalterRpcError, match="did not expose"):
        _resolve_projection_views(group)


class _View:
    def __init__(
        self,
        label: str,
        x: float,
        y: float,
        width: float,
        height: float,
    ) -> None:
        self.Label = label
        self.X = x
        self.Y = y
        self.Width = width
        self.Height = height
        self.created_centerlines: list[tuple[list[str], int]] = []

    def makeCenterLine(self, sub_elements: list[str], mode: int) -> str:
        self.created_centerlines.append((sub_elements, mode))
        return f"{self.Label}-centerline"


def _layout_group(*views: _View) -> SimpleNamespace:
    return SimpleNamespace(Views=list(views))


def test_view_layout_detects_center_based_overlap() -> None:
    group = _layout_group(
        _View("Front", 50, 50, 40, 30),
        _View("Top", 80, 50, 30, 30),
    )

    layout = _view_layout(group)

    assert layout["valid"] is False
    assert layout["violations"] == [
        {
            "code": "VIEW_OVERLAP",
            "views": ["Front", "Top"],
            "message": "TechDraw views Front and Top overlap",
        }
    ]


def test_view_layout_detects_page_margin_clipping() -> None:
    layout = _view_layout(
        _layout_group(_View("Front", 15, 15, 20, 20))
    )

    assert layout["valid"] is False
    assert layout["violations"][0]["code"] == "PAGE_MARGIN_CLIPPING"


def test_title_block_uses_varset_metadata_and_explicit_overrides() -> None:
    parameters = SimpleNamespace(
        Name="Parameters",
        TypeId="App::VarSet",
        PropertiesList=["PartName", "Material", "Revision"],
        PartName="Bracket",
        Material="Al 6061",
        Revision="B",
    )
    part = SimpleNamespace(
        Name="Body",
        Label="Body Label",
        TypeId="PartDesign::Body",
        PropertiesList=[],
    )
    document = SimpleNamespace(Objects=[parameters, part])

    title = _title_block(
        document,
        [part],
        "WALTER Drawing",
        0.5,
        {"revision": "C", "approved_by": "QA"},
    )

    assert title == {
        "part_name": "Bracket",
        "material": "Al 6061",
        "scale": "1:2",
        "revision": "C",
        "approved_by": "QA",
    }
    assert title["revision"] == "C"


def test_populate_title_block_maps_standard_fields() -> None:
    template = SimpleNamespace(
        EditableTexts={
            "Title": "old",
            "Material": "old",
            "Scale": "old",
            "Rev": "old",
        }
    )

    _populate_title_block(
        template,
        {
            "part_name": "Bracket",
            "material": "Steel",
            "scale": "1:2",
            "revision": "C",
        },
    )

    assert template.EditableTexts == {
        "Title": "Bracket",
        "Material": "Steel",
        "Scale": "1:2",
        "Rev": "C",
    }


def test_automatic_hole_callouts_use_varset_diameter_metadata() -> None:
    parameters = SimpleNamespace(
        Name="Parameters",
        TypeId="App::VarSet",
        PropertiesList=["HoleDiameter"],
        HoleDiameter=4.0,
    )
    surface = SimpleNamespace(TypeId="Part::GeomCylinder", Radius=2.0)
    part = SimpleNamespace(
        Name="Plate",
        TypeId="PartDesign::Pocket",
        PropertiesList=[],
        Shape=SimpleNamespace(Faces=[SimpleNamespace(Surface=surface)]),
    )
    document = SimpleNamespace(Objects=[parameters, part])

    callouts = _automatic_hole_callouts(document, [part])

    assert callouts == [
        {
            "object_name": "Plate",
            "diameter_mm": 4.0,
            "type": "through",
            "metadata_source": {
                "container": "Parameters",
                "property": "HoleDiameter",
            },
        }
    ]


def test_centerline_specs_create_native_centerlines() -> None:
    front = _View("Front", 50, 50, 40, 30)

    created = _centerlines(
        {
            "centerlines": [
                {
                    "view": "Front",
                    "sub_elements": ["Edge1", "Edge2"],
                    "mode": 2,
                }
            ]
        },
        (front, _View("Top", 50, 100, 40, 20), _View("Right", 100, 50, 20, 30)),
    )

    assert front.created_centerlines == [(["Edge1", "Edge2"], 2)]
    assert created[0]["tag"] == "Front-centerline"
