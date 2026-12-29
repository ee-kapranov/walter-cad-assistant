from __future__ import annotations

import math
import sys
from copy import copy
from types import SimpleNamespace
from typing import Any

import pytest

from walter_bridge.dfm import audit_dfm
from walter_bridge.protocol import WalterRpcError


class FakeVector:
    def __init__(self, x: float, y: float, z: float) -> None:
        self.x = x
        self.y = y
        self.z = z

    @property
    def Length(self) -> float:
        return (self.x**2 + self.y**2 + self.z**2) ** 0.5

    def __truediv__(self, scalar: float) -> FakeVector:
        return FakeVector(self.x / scalar, self.y / scalar, self.z / scalar)

    def __add__(self, other: FakeVector) -> FakeVector:
        return FakeVector(self.x + other.x, self.y + other.y, self.z + other.z)

    def __sub__(self, other: FakeVector) -> FakeVector:
        return FakeVector(self.x - other.x, self.y - other.y, self.z - other.z)

    def __mul__(self, scalar: float) -> FakeVector:
        return FakeVector(self.x * scalar, self.y * scalar, self.z * scalar)

    __rmul__ = __mul__

    def dot(self, other: FakeVector) -> float:
        return self.x * other.x + self.y * other.y + self.z * other.z


class FakeFace:
    Surface = SimpleNamespace(TypeId="Part::GeomPlane")
    ParameterRange = (0.0, 1.0, 0.0, 1.0)

    def __init__(self, normal: FakeVector, distance: float = 0.0) -> None:
        self.normal = normal
        self.distance = distance

    def normalAt(self, _u: float, _v: float) -> FakeVector:
        return self.normal

    def distToShape(self, _other: FakeFace) -> tuple[float]:
        return (self.distance,)


class FakeShape:
    def __init__(self) -> None:
        self.BoundBox = SimpleNamespace(
            XMin=0.0,
            YMin=0.0,
            ZMin=0.0,
            XMax=10.0,
            YMax=10.0,
            ZMax=0.5,
            XLength=10.0,
            YLength=10.0,
            ZLength=0.5,
        )
        self.CenterOfMass = SimpleNamespace(x=5.0, y=5.0, z=0.25)
        self.Volume = 50.0
        self.ShapeType = "Solid"
        self.Solids = [object()]
        self.Shells = [object()]
        self.Faces = [
            FakeFace(FakeVector(0.0, 0.0, -1.0), distance=0.5),
            FakeFace(FakeVector(0.0, 0.0, 1.0)),
        ]
        self.Edges: list[Any] = []
        self.Vertexes: list[Any] = []

    def isNull(self) -> bool:
        return False

    def copy(self) -> FakeShape:
        return copy(self)

    def check(self, _run_bop_check: bool) -> None:
        return None

    def isValid(self) -> bool:
        return True

    def isClosed(self) -> bool:
        return True

    def common(self, _other: FakeShape) -> SimpleNamespace:
        return SimpleNamespace(Volume=0.0)


class FakeObject:
    def __init__(self, name: str) -> None:
        self.Name = name
        self.Label = f"{name} Label"
        self.TypeId = "PartDesign::Feature"
        self.State = ["Up-to-date"]
        self.InList: list[Any] = []
        self.OutList: list[Any] = []
        self.Shape = FakeShape()

    def getStatusString(self) -> str:
        return ""


class FakeDocument:
    Name = "DfmDocument"

    def __init__(self) -> None:
        self.obj = FakeObject("ThinBox")
        self.Objects = [self.obj]

    def getObject(self, name: str) -> FakeObject | None:
        return self.obj if name == self.obj.Name else None


class FakeSelection:
    def __init__(self) -> None:
        self.selections: list[tuple[str, str, str]] = []

    def addSelection(self, doc_name: str, object_name: str, sub_element: str) -> None:
        self.selections.append((doc_name, object_name, sub_element))


class FakeCylinderFace:
    ParameterRange = (0.0, 1.0, 0.0, 1.0)

    def __init__(self, radius: float, distance: float = 10.0) -> None:
        self.Surface = SimpleNamespace(TypeId="Part::GeomCylinder", Radius=radius)
        self.distance = distance

    def distToShape(self, _other: FakeCylinderFace) -> tuple[float]:
        return (self.distance,)


class FakeSheetMetalShape(FakeShape):
    def __init__(self) -> None:
        super().__init__()
        self.Faces = [
            FakeCylinderFace(0.8, distance=0.25),
            FakeCylinderFace(0.5, distance=0.25),
        ]


class FakeSheetMetalBend(FakeObject):
    def __init__(self) -> None:
        super().__init__("Bend")
        self.TypeId = "PartDesign::FeaturePython"
        self.Proxy = SimpleNamespace(__class__=SimpleNamespace(__name__="SMBendWall"))
        self.Thickness = SimpleNamespace(Value=1.0)
        self.radius = SimpleNamespace(Value=0.8)
        self.kfactor = 1.6
        self.KFactorStandard = "din"
        self.Shape = FakeSheetMetalShape()


class FakeSheetMetalDocument(FakeDocument):
    def __init__(self) -> None:
        self.obj = FakeSheetMetalBend()
        self.Objects = [self.obj]


class FakeCncCylinderFace:
    def __init__(self, radius: float, angular_span: float) -> None:
        self.Surface = SimpleNamespace(
            TypeId="Part::GeomCylinder",
            Radius=radius,
            Axis=FakeVector(0.0, 0.0, 1.0),
            Center=FakeVector(0.0, 0.0, 0.0),
        )
        self.ParameterRange = (0.0, angular_span, 0.0, 1.0)
        self.CenterOfMass = FakeVector(radius, 0.0, 0.5)


class FakeCncShape(FakeShape):
    def __init__(self, radius: float, angular_span: float, axis_is_solid: bool) -> None:
        super().__init__()
        self.Faces = [FakeCncCylinderFace(radius, angular_span)]
        self.axis_is_solid = axis_is_solid

    def isInside(
        self,
        _point: FakeVector,
        _tolerance: float,
        _strict: bool,
    ) -> bool:
        return self.axis_is_solid


class FakeCncObject(FakeObject):
    def __init__(self, radius: float, angular_span: float, axis_is_solid: bool) -> None:
        super().__init__("MilledCorner")
        self.Shape = FakeCncShape(radius, angular_span, axis_is_solid)


class FakeCncDocument(FakeDocument):
    def __init__(self, radius: float, angular_span: float, axis_is_solid: bool) -> None:
        self.obj = FakeCncObject(radius, angular_span, axis_is_solid)
        self.Objects = [self.obj]


class FakeReachFace(FakeFace):
    def __init__(self, z: float) -> None:
        super().__init__(FakeVector(0.0, 0.0, 1.0))
        self.CenterOfMass = FakeVector(5.0, 5.0, z)


class FakeReachShape(FakeShape):
    def __init__(self, floor_z: float, obstruction_z: float | None = None) -> None:
        super().__init__()
        self.BoundBox.ZMax = 20.0
        self.BoundBox.ZLength = 20.0
        self.Faces = [FakeReachFace(floor_z)]
        self.obstruction_z = obstruction_z

    def isInside(
        self,
        point: FakeVector,
        _tolerance: float,
        _strict: bool,
    ) -> bool:
        return self.obstruction_z is not None and point.z >= self.obstruction_z


class FakeReachDocument(FakeDocument):
    def __init__(self, floor_z: float, obstruction_z: float | None = None) -> None:
        super().__init__()
        self.obj.Shape = FakeReachShape(floor_z, obstruction_z)


class FakeFixtureShape(FakeShape):
    def __init__(self, collision_volume: float) -> None:
        super().__init__()
        for face in self.Faces:
            face.distance = 0.0
        self.collision_volume = collision_volume

    def common(self, _other: Any) -> SimpleNamespace:
        return SimpleNamespace(Volume=self.collision_volume)


class FakeFixtureObject(FakeObject):
    def __init__(self) -> None:
        super().__init__("Fixture")
        self.Shape = FakeFixtureShape(0.25)


class FakeFixtureDocument(FakeReachDocument):
    def __init__(self) -> None:
        super().__init__(4.0)
        self.fixture = FakeFixtureObject()
        self.fixture.Shape.BoundBox.ZMax = 24.0
        self.fixture.Shape.BoundBox.ZLength = 24.0
        self.Objects = [self.obj, self.fixture]

    def getObject(self, name: str) -> FakeObject | None:
        if name == self.obj.Name:
            return self.obj
        if name == self.fixture.Name:
            return self.fixture
        return None


class FakeLateralEnvelope:
    def rotate(self, _center: Any, _axis: Any, _angle: float) -> None:
        return None

    def fuse(self, _other: Any) -> FakeLateralEnvelope:
        return self


class FakeLateralShape(FakeReachShape):
    def __init__(self, floor_z: float) -> None:
        super().__init__(floor_z)
        for face in self.Faces:
            face.distance = 0.0

    def common(self, _other: Any) -> SimpleNamespace:
        return SimpleNamespace(Volume=0.25)


class FakeLateralDocument(FakeReachDocument):
    def __init__(self) -> None:
        super().__init__(4.0)
        self.obj.Shape = FakeLateralShape(4.0)


class FakeStockTargetShape(FakeReachShape):
    def __init__(self, outside_volume: float) -> None:
        super().__init__(4.0)
        self.outside_volume = outside_volume

    def cut(self, _other: FakeShape) -> SimpleNamespace:
        return SimpleNamespace(Volume=self.outside_volume)


class FakeStockShape(FakeShape):
    def __init__(self) -> None:
        super().__init__()
        self.BoundBox = SimpleNamespace(
            XMin=-1.0,
            YMin=-2.0,
            ZMin=-3.0,
            XMax=11.0,
            YMax=12.0,
            ZMax=24.0,
            XLength=12.0,
            YLength=14.0,
            ZLength=27.0,
        )


class FakeStockDocument(FakeReachDocument):
    def __init__(self, outside_volume: float = 0.0) -> None:
        super().__init__(4.0)
        self.obj.Shape = FakeStockTargetShape(outside_volume)
        self.stock = FakeObject("Stock")
        self.stock.Shape = FakeStockShape()
        self.Objects = [self.obj, self.stock]

    def getObject(self, name: str) -> FakeObject | None:
        if name == self.obj.Name:
            return self.obj
        if name == self.stock.Name:
            return self.stock
        return None


def test_audit_dfm_reports_planar_wall_overhang_and_highlights_exact_faces() -> None:
    document = FakeDocument()
    gui = SimpleNamespace(Selection=FakeSelection())

    result = audit_dfm(
        gui,
        document,
        7,
        {
            "object_names": ["ThinBox"],
            "highlight": True,
        },
    )

    assert result["state_revision"] == 7
    assert result["valid"] is False
    assert result["scope_limitations"] == []
    assert [
        (item["code"], item["sub_elements"], item["measured"])
        for item in result["violations"]
    ] == [
        ("MAX_OVERHANG_ANGLE", ["Face1"], 90.0),
        ("MIN_WALL_THICKNESS", ["Face1", "Face2"], 0.5),
    ]
    assert result["highlighted"] == [
        {
            "doc_name": "DfmDocument",
            "object_name": "ThinBox",
            "sub_element": "Face1",
        },
        {
            "doc_name": "DfmDocument",
            "object_name": "ThinBox",
            "sub_element": "Face2",
        },
    ]
    assert gui.Selection.selections == [
        ("DfmDocument", "ThinBox", "Face1"),
        ("DfmDocument", "ThinBox", "Face2"),
    ]


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"process": "laser"}, "process"),
        ({"min_wall_thickness": 0}, "min_wall_thickness"),
        ({"max_overhang_angle": 91}, "max_overhang_angle"),
        ({"highlight": "yes"}, "highlight"),
    ],
)
def test_audit_dfm_rejects_invalid_rules(
    params: dict[str, Any],
    message: str,
) -> None:
    with pytest.raises(WalterRpcError, match=message) as exc_info:
        audit_dfm(
            None,
            FakeDocument(),
            0,
            {"object_names": ["ThinBox"], **params},
        )

    assert exc_info.value.error_code == "INVALID_REQUEST"


def test_audit_sheetmetal_dfm_reports_radius_k_factor_and_clearance() -> None:
    document = FakeSheetMetalDocument()
    gui = SimpleNamespace(Selection=FakeSelection())

    result = audit_dfm(
        gui,
        document,
        11,
        {
            "process": "sheet_metal",
            "object_names": ["Bend"],
            "min_bend_radius_factor": 1.0,
            "min_bend_feature_clearance": 0.5,
            "max_k_factor": 0.7,
            "highlight": True,
        },
    )

    assert result["state_revision"] == 11
    assert result["rules"] == {
        "min_bend_radius_factor": 1.0,
        "min_bend_feature_clearance": 0.5,
        "min_k_factor": 0.0,
        "max_k_factor": 0.7,
        "interference_threshold": 0.05,
    }
    assert result["scope_limitations"] == []
    assert [
        (item["code"], item["sub_elements"], item["measured"])
        for item in result["violations"]
    ] == [
        ("K_FACTOR_OUT_OF_RANGE", ["Face1"], 0.8),
        ("MIN_BEND_FEATURE_CLEARANCE", ["Face1", "Face2"], 0.25),
        ("MIN_BEND_RADIUS", ["Face1"], 0.8),
    ]
    assert gui.Selection.selections == [
        ("DfmDocument", "Bend", "Face1"),
        ("DfmDocument", "Bend", "Face2"),
    ]


def test_audit_sheetmetal_dfm_reports_missing_native_metadata() -> None:
    result = audit_dfm(
        None,
        FakeDocument(),
        2,
        {
            "process": "sheet_metal",
            "object_names": ["ThinBox"],
        },
    )

    assert result["violations"] == []
    assert result["valid"] is False
    assert result["scope_limitations"] == [
        {
            "code": "SHEET_THICKNESS_NOT_AVAILABLE",
            "object_name": "ThinBox",
            "message": (
                "Object 'ThinBox' does not expose a positive native Thickness "
                "property on itself or its base-object chain."
            ),
        }
    ]


@pytest.mark.parametrize(
    "params",
    [
        {"min_bend_radius_factor": -1},
        {"min_bend_feature_clearance": -1},
        {"min_k_factor": 1.1},
        {"max_k_factor": -0.1},
        {"min_k_factor": 0.8, "max_k_factor": 0.2},
    ],
)
def test_audit_sheetmetal_dfm_rejects_invalid_rule_ranges(
    params: dict[str, Any],
) -> None:
    with pytest.raises(WalterRpcError, match="factor|clearance") as exc_info:
        audit_dfm(
            None,
            FakeSheetMetalDocument(),
            0,
            {
                "process": "sheet_metal",
                "object_names": ["Bend"],
                **params,
            },
        )

    assert exc_info.value.error_code == "INVALID_REQUEST"


def test_audit_dfm_requires_gui_only_for_highlighting() -> None:
    result = audit_dfm(None, FakeDocument(), 0, {"object_names": ["ThinBox"]})

    assert result["violation_count"] == 2
    assert result["highlighted"] == []
    with pytest.raises(WalterRpcError, match="GUI"):
        audit_dfm(
            None,
            FakeDocument(),
            0,
            {"object_names": ["ThinBox"], "highlight": True},
        )


def test_audit_dfm_allows_vertical_only_overhang_limit() -> None:
    result = audit_dfm(
        None,
        FakeDocument(),
        0,
        {"object_names": ["ThinBox"], "max_overhang_angle": 0},
    )

    overhang = next(
        item for item in result["violations"] if item["code"] == "MAX_OVERHANG_ANGLE"
    )
    assert overhang["threshold"] == 0


def test_audit_cnc_dfm_rejects_negative_internal_corner_radius() -> None:
    with pytest.raises(WalterRpcError, match="min_internal_corner_radius") as exc_info:
        audit_dfm(
            None,
            FakeDocument(),
            0,
            {
                "process": "cnc",
                "object_names": ["ThinBox"],
                "min_internal_corner_radius": -0.1,
            },
        )

    assert exc_info.value.error_code == "INVALID_REQUEST"


@pytest.mark.parametrize(
    ("angular_span", "axis_is_solid", "expected_count"),
    [
        (1.5, False, 1),
        (1.5, True, 0),
        (2.0 * 3.141592653589793, False, 0),
    ],
)
def test_audit_cnc_dfm_classifies_partial_concave_cylinders_only(
    angular_span: float,
    axis_is_solid: bool,
    expected_count: int,
) -> None:
    result = audit_dfm(
        None,
        FakeCncDocument(0.5, angular_span, axis_is_solid),
        5,
        {
            "process": "cnc",
            "object_names": ["MilledCorner"],
            "min_internal_corner_radius": 1.0,
        },
    )

    assert result["violation_count"] == expected_count
    if expected_count:
        assert result["violations"][0]["sub_elements"] == ["Face1"]
        assert result["violations"][0]["measured"] == 0.5
        assert result["violations"][0]["corner_type"] == "filleted_cylindrical"


def test_audit_cnc_dfm_reports_tool_reach_and_axis_obstruction() -> None:
    document = FakeReachDocument(4.0, obstruction_z=8.0)
    gui = SimpleNamespace(Selection=FakeSelection())

    result = audit_dfm(
        gui,
        document,
        9,
        {
            "process": "cnc",
            "object_names": ["ThinBox"],
            "min_internal_corner_radius": 0,
            "max_tool_reach": 12.0,
            "highlight": True,
        },
    )

    assert result["rules"] == {
        "min_internal_corner_radius": 0.0,
        "max_tool_reach": 12.0,
        "interference_threshold": 0.05,
    }
    assert [
        (item["code"], item["sub_elements"], item["tool_axis"])
        for item in result["violations"]
    ] == [
        ("MAX_TOOL_REACH", ["Face1"], [0.0, 0.0, 1.0]),
        ("TOOL_AXIS_OBSTRUCTION", ["Face1"], [0.0, 0.0, 1.0]),
    ]
    assert result["violations"][0]["measured"] == 16.0
    assert result["violations"][1]["measured"] == pytest.approx(4.0, abs=0.5)
    assert result["highlighted"] == [
        {
            "doc_name": "DfmDocument",
            "object_name": "ThinBox",
            "sub_element": "Face1",
        }
    ]


def test_audit_cnc_dfm_rejects_negative_tool_reach() -> None:
    with pytest.raises(WalterRpcError, match="max_tool_reach"):
        audit_dfm(
            None,
            FakeReachDocument(10.0),
            0,
            {
                "process": "cnc",
                "object_names": ["ThinBox"],
                "max_tool_reach": -1.0,
            },
        )


def test_audit_cnc_dfm_reports_bounded_stock_allowance() -> None:
    result = audit_dfm(
        None,
        FakeStockDocument(0.25),
        11,
        {
            "process": "cnc",
            "object_names": ["ThinBox"],
            "stock_object_name": "Stock",
            "stock_allowance": 1.5,
            "min_internal_corner_radius": 0.0,
            "max_tool_reach": 0.0,
        },
    )

    stock_findings = [
        item for item in result["violations"] if item["code"].startswith("STOCK_")
        or item["code"] == "MIN_STOCK_ALLOWANCE"
    ]
    assert stock_findings == [
        {
            "code": "MIN_STOCK_ALLOWANCE",
            "object_name": "ThinBox",
            "sub_elements": [],
            "related_object_name": "Stock",
            "measured": 1.0,
            "threshold": 1.5,
            "unit": "mm",
            "minimum_side": "-x",
            "margins": {
                "-x": 1.0,
                "+x": 1.0,
                "-y": 2.0,
                "+y": 2.0,
                "-z": 3.0,
                "+z": 4.0,
            },
            "message": (
                "Axis-aligned stock margin on side -x is 1 mm, below the "
                "1.5 mm minimum around 'ThinBox'."
            ),
        },
        {
            "code": "STOCK_CONTAINS_PART",
            "object_name": "ThinBox",
            "sub_elements": [],
            "related_object_name": "Stock",
            "measured": 0.25,
            "threshold": 0.05,
            "unit": "mm^3",
            "message": (
                "0.25 mm^3 of 'ThinBox' lies outside stock object 'Stock'."
            ),
        },
    ]
    assert result["rules"]["stock_object_name"] == "Stock"
    assert result["rules"]["stock_allowance"] == 1.5
    assert result["stock"]["object_name"] == "Stock"
    assert result["stock"]["geometry"]["valid_geometry"] is True
    assert result["state_revision"] == 11
    assert result["valid"] is False


def test_audit_cnc_dfm_accepts_exact_stock_allowance() -> None:
    result = audit_dfm(
        None,
        FakeStockDocument(),
        3,
        {
            "process": "cnc",
            "object_names": ["ThinBox"],
            "stock_object_name": "Stock",
            "stock_allowance": 1.0,
            "min_internal_corner_radius": 0.0,
            "max_tool_reach": 0.0,
        },
    )

    assert result["violation_count"] == 0
    assert result["valid"] is True


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"stock_allowance": 1.0}, "stock_object_name"),
        ({"stock_object_name": "Stock"}, "stock_allowance"),
        (
            {
                "stock_object_name": "Stock",
                "stock_allowance": -1.0,
            },
            "stock_allowance",
        ),
        (
            {
                "stock_object_name": "ThinBox",
                "stock_allowance": 1.0,
            },
            "disjoint",
        ),
    ],
)
def test_audit_cnc_dfm_rejects_invalid_stock_parameters(
    params: dict[str, Any],
    message: str,
) -> None:
    with pytest.raises(WalterRpcError, match=message) as exc_info:
        audit_dfm(
            None,
            FakeStockDocument(),
            0,
            {
                "process": "cnc",
                "object_names": ["ThinBox"],
                **params,
            },
        )

    assert exc_info.value.error_code == "INVALID_REQUEST"


def test_audit_cnc_dfm_normalizes_oriented_tool_axis_for_reach() -> None:
    result = audit_dfm(
        None,
        FakeReachDocument(4.0),
        3,
        {
            "process": "cnc",
            "object_names": ["ThinBox"],
            "min_internal_corner_radius": 0.0,
            "max_tool_reach": 20.0,
            "tool_axis": [1.0, 0.0, 1.0],
        },
    )

    finding = next(
        item for item in result["violations"] if item["code"] == "MAX_TOOL_REACH"
    )
    normalized = 2.0**-0.5
    assert finding["measured"] == pytest.approx(16.0 / normalized)
    assert finding["tool_axis"] == pytest.approx([normalized, 0.0, normalized])
    assert result["rules"]["tool_axis"] == pytest.approx(
        [normalized, 0.0, normalized]
    )


@pytest.mark.parametrize(
    ("tool_axis", "extra", "message"),
    [
        ([0.0, 0.0, 0.0], {}, "non-zero"),
        ([0.0, 0.0, -1.0], {}, "positive Z"),
        ([1.0, 0.0], {}, "exactly X, Y, and Z"),
        ([1.0, 0.0, float("inf")], {}, "finite"),
    ],
)
def test_audit_cnc_dfm_rejects_invalid_tool_axis(
    tool_axis: list[float],
    extra: dict[str, Any],
    message: str,
) -> None:
    with pytest.raises(WalterRpcError, match=message) as exc_info:
        audit_dfm(
            None,
            FakeReachDocument(4.0),
            0,
            {
                "process": "cnc",
                "object_names": ["ThinBox"],
                "tool_axis": tool_axis,
                **extra,
            },
        )

    assert exc_info.value.error_code == "INVALID_REQUEST"


def test_audit_cnc_dfm_reports_fixture_cutter_and_holder_envelope_collisions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cylinders: list[tuple[float, float, Any, Any]] = []
    monkeypatch.setitem(
        sys.modules,
        "Part",
        SimpleNamespace(
            makeCylinder=lambda radius, height, base, direction: (
                cylinders.append((radius, height, base, direction)) or object()
            )
        ),
    )
    gui = SimpleNamespace(Selection=FakeSelection())

    result = audit_dfm(
        gui,
        FakeFixtureDocument(),
        13,
        {
            "process": "cnc",
            "object_names": ["ThinBox"],
            "fixture_object_names": ["Fixture"],
            "tool_diameter": 2.0,
            "holder_diameter": 6.0,
            "tool_stickout": 5.0,
            "tool_taper_angle": 0.0,
            "min_internal_corner_radius": 0.0,
            "max_tool_reach": 0.0,
            "highlight": True,
        },
    )

    envelope_violations = [
        item
        for item in result["violations"]
        if item["code"].startswith("TOOL_")
    ]
    assert [
        (
            item["code"],
            item["component"],
            item["component_diameter"],
            item["measured"],
            item["related_object_name"],
            item["related_sub_elements"],
        )
        for item in envelope_violations
    ] == [
        ("TOOL_CUTTER_COLLISION", "cutter", 2.0, 0.25, "Fixture", ["Face1", "Face2"]),
        ("TOOL_HOLDER_COLLISION", "holder", 6.0, 0.25, "Fixture", ["Face1", "Face2"]),
    ]
    assert result["rules"] == {
        "min_internal_corner_radius": 0.0,
        "max_tool_reach": 0.0,
        "interference_threshold": 0.05,
        "fixture_object_names": ["Fixture"],
        "tool_diameter": 2.0,
        "holder_diameter": 6.0,
        "tool_stickout": 5.0,
        "tool_taper_angle": 0.0,
    }
    assert len(cylinders) == 2
    assert cylinders[0][0:2] == (1.0, 5.0)
    assert cylinders[1][0:2] == (3.0, 15.0)
    assert result["state_revision"] == 13
    assert result["highlighted"] == [
        {
            "doc_name": "DfmDocument",
            "object_name": "ThinBox",
            "sub_element": "Face1",
        }
    ]


def test_audit_cnc_dfm_builds_tapered_stationary_cutter_envelope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cones: list[tuple[float, float, float, Any, Any]] = []
    cylinders: list[tuple[float, float, Any, Any]] = []
    monkeypatch.setitem(
        sys.modules,
        "Part",
        SimpleNamespace(
            makeCone=lambda radius1, radius2, height, base, direction: (
                cones.append((radius1, radius2, height, base, direction)) or object()
            ),
            makeCylinder=lambda radius, height, base, direction: (
                cylinders.append((radius, height, base, direction)) or object()
            ),
        ),
    )

    result = audit_dfm(
        None,
        FakeFixtureDocument(),
        17,
        {
            "process": "cnc",
            "object_names": ["ThinBox"],
            "fixture_object_names": ["Fixture"],
            "tool_diameter": 2.0,
            "holder_diameter": 6.0,
            "tool_stickout": 5.0,
            "tool_taper_angle": 30.0,
            "min_internal_corner_radius": 0.0,
            "max_tool_reach": 0.0,
        },
    )

    expected_upper_radius = 1.0 + 5.0 / 3.0**0.5
    assert len(cones) == 1
    assert cones[0][0:3] == pytest.approx((1.0, expected_upper_radius, 5.0))
    assert len(cylinders) == 1
    cutter = next(
        item
        for item in result["violations"]
        if item["code"] == "TOOL_CUTTER_COLLISION"
    )
    assert cutter["component_diameter_min"] == pytest.approx(2.0)
    assert cutter["component_diameter_max"] == pytest.approx(
        expected_upper_radius * 2.0
    )
    assert cutter["component_taper_angle"] == 30.0
    assert result["rules"]["tool_taper_angle"] == 30.0


def test_audit_cnc_dfm_orients_stationary_fixture_envelopes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cylinders: list[tuple[float, float, Any, Any]] = []
    monkeypatch.setitem(
        sys.modules,
        "Part",
        SimpleNamespace(
            makeCylinder=lambda radius, height, base, direction: (
                cylinders.append((radius, height, base, direction)) or object()
            )
        ),
    )

    result = audit_dfm(
        None,
        FakeFixtureDocument(),
        5,
        {
            "process": "cnc",
            "object_names": ["ThinBox"],
            "fixture_object_names": ["Fixture"],
            "tool_diameter": 2.0,
            "holder_diameter": 6.0,
            "tool_stickout": 5.0,
            "tool_axis": [1.0, 0.0, 1.0],
            "min_internal_corner_radius": 0.0,
            "max_tool_reach": 0.0,
        },
    )

    normalized = 2.0**-0.5
    assert len(cylinders) == 2
    assert [item[1] for item in cylinders] == pytest.approx(
        [5.0, 20.0 / normalized - 5.0]
    )
    assert all(
        (direction.x, direction.y, direction.z)
        == pytest.approx((normalized, 0.0, normalized))
        for _radius, _height, _base, direction in cylinders
    )
    oriented = [
        item for item in result["violations"] if item["code"].startswith("TOOL_")
    ]
    assert all(
        item["tool_axis"] == pytest.approx([normalized, 0.0, normalized])
        for item in oriented
    )


@pytest.mark.parametrize(
    ("params", "message"),
    [
        (
            {
                "fixture_object_names": ["Fixture"],
                "tool_diameter": 2.0,
                "holder_diameter": 6.0,
            },
            "tool_stickout",
        ),
        (
            {
                "fixture_object_names": ["Fixture"],
                "tool_diameter": 0.0,
                "holder_diameter": 6.0,
                "tool_stickout": 5.0,
            },
            "tool_diameter",
        ),
        (
            {
                "fixture_object_names": ["ThinBox"],
                "tool_diameter": 2.0,
                "holder_diameter": 6.0,
                "tool_stickout": 5.0,
            },
            "disjoint",
        ),
    ],
)
def test_audit_cnc_dfm_rejects_invalid_fixture_envelopes(
    params: dict[str, Any],
    message: str,
) -> None:
    with pytest.raises(WalterRpcError, match=message) as exc_info:
        audit_dfm(
            None,
            FakeFixtureDocument(),
            0,
            {
                "process": "cnc",
                "object_names": ["ThinBox"],
                **params,
            },
        )

    assert exc_info.value.error_code == "INVALID_REQUEST"


@pytest.mark.parametrize("angle", [-1.0, 90.0, float("inf")])
def test_audit_cnc_dfm_rejects_invalid_tool_taper_angle(angle: float) -> None:
    with pytest.raises(WalterRpcError, match="tool_taper_angle") as exc_info:
        audit_dfm(
            None,
            FakeFixtureDocument(),
            0,
            {
                "process": "cnc",
                "object_names": ["ThinBox"],
                "fixture_object_names": ["Fixture"],
                "tool_diameter": 2.0,
                "holder_diameter": 6.0,
                "tool_stickout": 5.0,
                "tool_taper_angle": angle,
            },
        )

    assert exc_info.value.error_code == "INVALID_REQUEST"


def test_audit_cnc_dfm_reports_lateral_path_cutter_and_holder_collisions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cylinders: list[tuple[float, float, Any, Any]] = []
    boxes: list[tuple[float, float, float, Any]] = []

    def make_cylinder(
        radius: float,
        height: float,
        base: Any,
        direction: Any,
    ) -> FakeLateralEnvelope:
        cylinders.append((radius, height, base, direction))
        return FakeLateralEnvelope()

    def make_box(
        length: float,
        width: float,
        height: float,
        base: Any,
    ) -> FakeLateralEnvelope:
        boxes.append((length, width, height, base))
        return FakeLateralEnvelope()

    monkeypatch.setitem(
        sys.modules,
        "Part",
        SimpleNamespace(makeCylinder=make_cylinder, makeBox=make_box),
    )

    result = audit_dfm(
        None,
        FakeLateralDocument(),
        21,
        {
            "process": "cnc",
            "object_names": ["ThinBox"],
            "tool_diameter": 2.0,
            "holder_diameter": 6.0,
            "tool_stickout": 5.0,
            "lateral_toolpath_points": [[5.0, 5.0], [15.0, 5.0]],
            "min_internal_corner_radius": 0.0,
            "max_tool_reach": 0.0,
        },
    )

    path_violations = [
        item for item in result["violations"] if item["code"].startswith("TOOLPATH_")
    ]
    assert [
        (
            item["code"],
            item["component_diameter"],
            item["path_segment"],
            item["path_points"],
            item["collision_object_name"],
            item["collision_sub_elements"],
        )
        for item in path_violations
    ] == [
        (
            "TOOLPATH_CUTTER_COLLISION",
            2.0,
            1,
            [[5.0, 5.0], [15.0, 5.0]],
            "ThinBox",
            ["Face1"],
        ),
        (
            "TOOLPATH_HOLDER_COLLISION",
            6.0,
            1,
            [[5.0, 5.0], [15.0, 5.0]],
            "ThinBox",
            ["Face1"],
        ),
    ]
    assert result["rules"]["lateral_toolpath_points"] == [[5.0, 5.0], [15.0, 5.0]]
    assert result["state_revision"] == 21
    assert [item[0:2] for item in cylinders] == [(1.0, 5.0), (1.0, 5.0), (3.0, 11.0), (3.0, 11.0)]
    assert [item[0:3] for item in boxes] == [(10.0, 2.0, 5.0), (10.0, 6.0, 11.0)]


def test_audit_cnc_dfm_builds_tapered_lateral_cutter_envelope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cones: list[tuple[float, float, float, Any, Any]] = []
    lofts: list[tuple[list[Any], bool, bool]] = []
    cylinders: list[tuple[float, float, Any, Any]] = []

    def make_cone(
        radius1: float,
        radius2: float,
        height: float,
        base: Any,
        direction: Any,
    ) -> FakeLateralEnvelope:
        cones.append((radius1, radius2, height, base, direction))
        return FakeLateralEnvelope()

    def make_loft(
        profiles: list[Any],
        solid: bool,
        ruled: bool,
    ) -> FakeLateralEnvelope:
        lofts.append((profiles, solid, ruled))
        return FakeLateralEnvelope()

    def make_cylinder(
        radius: float,
        height: float,
        base: Any,
        direction: Any,
    ) -> FakeLateralEnvelope:
        cylinders.append((radius, height, base, direction))
        return FakeLateralEnvelope()

    monkeypatch.setitem(
        sys.modules,
        "Part",
        SimpleNamespace(
            makeCone=make_cone,
            makeLoft=make_loft,
            makeCylinder=make_cylinder,
            makePolygon=lambda points: points,
            makeBox=lambda *_args: FakeLateralEnvelope(),
        ),
    )

    result = audit_dfm(
        None,
        FakeLateralDocument(),
        23,
        {
            "process": "cnc",
            "object_names": ["ThinBox"],
            "tool_diameter": 2.0,
            "holder_diameter": 6.0,
            "tool_stickout": 5.0,
            "tool_taper_angle": 15.0,
            "lateral_toolpath_points": [[5.0, 5.0], [15.0, 5.0]],
            "min_internal_corner_radius": 0.0,
            "max_tool_reach": 0.0,
        },
    )

    expected_upper_radius = 1.0 + 5.0 * math.tan(math.radians(15.0))
    assert len(cones) == 2
    assert all(
        item[0:3] == pytest.approx((1.0, expected_upper_radius, 5.0))
        for item in cones
    )
    assert len(lofts) == 1
    assert len(lofts[0][0]) == 2
    assert lofts[0][1:] == (True, True)
    assert len(cylinders) == 2
    cutter = next(
        item
        for item in result["violations"]
        if item["code"] == "TOOLPATH_CUTTER_COLLISION"
    )
    assert cutter["component_diameter_max"] == pytest.approx(
        expected_upper_radius * 2.0
    )
    assert cutter["component_taper_angle"] == 15.0
    assert result["rules"]["tool_taper_angle"] == 15.0


def test_audit_cnc_dfm_orients_lateral_path_envelopes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cylinders: list[tuple[float, float, Any, Any]] = []
    polygons: list[list[Any]] = []
    extrusions: list[Any] = []

    def make_cylinder(
        radius: float,
        height: float,
        base: Any,
        direction: Any,
    ) -> FakeLateralEnvelope:
        cylinders.append((radius, height, base, direction))
        return FakeLateralEnvelope()

    class FakeProfile:
        def extrude(self, direction: Any) -> FakeLateralEnvelope:
            extrusions.append(direction)
            return FakeLateralEnvelope()

    def make_polygon(points: list[Any]) -> list[Any]:
        polygons.append(points)
        return points

    monkeypatch.setitem(
        sys.modules,
        "Part",
        SimpleNamespace(
            makeCylinder=make_cylinder,
            makePolygon=make_polygon,
            Face=lambda _wire: FakeProfile(),
        ),
    )

    normalized = (1.0 / 5.0**0.5, 0.0, 2.0 / 5.0**0.5)
    holder_height = 16.0 / normalized[2] - 5.0
    result = audit_dfm(
        None,
        FakeLateralDocument(),
        29,
        {
            "process": "cnc",
            "object_names": ["ThinBox"],
            "tool_diameter": 2.0,
            "holder_diameter": 6.0,
            "tool_stickout": 5.0,
            "tool_axis": [1.0, 0.0, 2.0],
            "lateral_toolpath_points": [[5.0, 5.0], [15.0, 5.0]],
            "min_internal_corner_radius": 0.0,
            "max_tool_reach": 0.0,
        },
    )

    path_violations = [
        item for item in result["violations"] if item["code"].startswith("TOOLPATH_")
    ]
    assert [item["component"] for item in path_violations] == ["cutter", "holder"]
    assert all(
        item["tool_axis"] == pytest.approx(list(normalized))
        for item in path_violations
    )
    assert len(cylinders) == 4
    assert all(
        (direction.x, direction.y, direction.z) == pytest.approx(normalized)
        for _radius, _height, _base, direction in cylinders
    )
    assert [height for _radius, height, _base, _direction in cylinders] == pytest.approx(
        [5.0, 5.0, holder_height, holder_height]
    )
    assert len(polygons) == 2
    assert [item.Length for item in extrusions] == pytest.approx(
        [5.0, holder_height]
    )
    assert path_violations[0]["envelope_z_min"] < path_violations[0][
        "envelope_z_max"
    ]
    assert result["rules"]["tool_axis"] == pytest.approx(list(normalized))
    assert result["state_revision"] == 29


@pytest.mark.parametrize(
    ("points", "extra", "message"),
    [
        ([[1.0, 2.0]], {}, "at least two"),
        ([[1.0, 2.0], [1.0, 2.0]], {}, "duplicate"),
        ([[1.0, 2.0, 3.0], [2.0, 3.0, 4.0]], {}, "exactly X and Y"),
        ([[1.0, float("inf")], [2.0, 3.0]], {}, "finite"),
        (
            [[1.0, 2.0], [2.0, 3.0]],
            {"tool_diameter": 2.0},
            "holder_diameter",
        ),
    ],
)
def test_audit_cnc_dfm_rejects_invalid_lateral_paths(
    points: list[list[float]],
    extra: dict[str, float],
    message: str,
) -> None:
    with pytest.raises(WalterRpcError, match=message) as exc_info:
        audit_dfm(
            None,
            FakeReachDocument(4.0),
            0,
            {
                "process": "cnc",
                "object_names": ["ThinBox"],
                "lateral_toolpath_points": points,
                **extra,
            },
        )

    assert exc_info.value.error_code == "INVALID_REQUEST"


def test_audit_dfm_propagates_collision_findings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def collision_audit(
        _document: Any,
        state_revision: int,
        _params: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "interference_threshold": 0.05,
            "objects": [],
            "pairs": [
                {
                    "first": "ThinBox",
                    "second": "Other",
                    "common_volume": 0.5,
                    "interference_threshold": 0.05,
                    "classification": "collision",
                    "interference": True,
                }
            ],
            "valid_geometry": True,
            "interference": True,
            "state_revision": state_revision,
        }

    monkeypatch.setattr("walter_bridge.dfm.audit_geometry", collision_audit)

    result = audit_dfm(None, FakeDocument(), 4, {"object_names": ["ThinBox"]})

    collision = next(
        item for item in result["violations"] if item["code"] == "ASSEMBLY_INTERFERENCE"
    )
    assert collision["related_object_name"] == "Other"
    assert collision["measured"] == 0.5
    assert result["state_revision"] == 4


@pytest.mark.parametrize(
    ("face_count", "expected_planar_count"),
    [
        (501, 501),
        (2001, None),
    ],
)
def test_audit_dfm_skips_pairwise_checks_for_high_face_count_shapes(
    monkeypatch: pytest.MonkeyPatch,
    face_count: int,
    expected_planar_count: int | None,
) -> None:
    def fail_dist(_self: Any, _other: Any) -> tuple[float]:
        raise AssertionError("distToShape must not run on high-face shapes")

    shape = FakeShape()
    faces = [FakeFace(FakeVector(0.0, 0.0, 1.0)) for _ in range(face_count)]
    for face in faces:
        face.distToShape = fail_dist.__get__(face, FakeFace)  # type: ignore[method-assign]
    shape.Faces = faces
    document = FakeDocument()
    document.obj.Shape = shape

    monkeypatch.setattr(
        "walter_bridge.dfm.audit_geometry",
        lambda _doc, rev, _params: {
            "interference_threshold": 0.05,
            "objects": [],
            "pairs": [],
            "valid_geometry": True,
            "interference": False,
            "state_revision": rev,
        },
    )

    result = audit_dfm(
        None,
        document,
        12,
        {"process": "fdm", "object_names": ["ThinBox"]},
    )

    limitations = [
        item
        for item in result["scope_limitations"]
        if item["code"] == "HIGH_FACE_COUNT_TESSELLATED_SHAPE"
    ]
    assert len(limitations) == 1
    assert limitations[0]["face_count"] == face_count
    assert limitations[0]["planar_face_count"] == expected_planar_count
    assert result["valid"] is False


def test_audit_dfm_compact_groups_violations_by_rule() -> None:
    from walter_bridge.dfm import compact_dfm_violations

    raw = [
        {
            "code": "MAX_OVERHANG_ANGLE",
            "severity": "error",
            "object_name": "Body",
            "sub_elements": [f"Face{i}"],
            "measured": 48.123456,
        }
        for i in range(4)
    ] + [
        {
            "code": "MIN_WALL_THICKNESS",
            "severity": "warning",
            "object_name": "Rib",
            "sub_elements": ["Face9"],
            "measured": 0.5,
        }
    ]
    grouped = compact_dfm_violations(raw, max_examples=3)
    assert len(grouped) == 2
    assert grouped[0]["code"] == "MAX_OVERHANG_ANGLE"
    assert grouped[0]["count"] == 4
    assert len(grouped[0]["examples"]) == 3
    assert grouped[0]["examples"][0]["measured"] == 48.1235
    assert grouped[1]["code"] == "MIN_WALL_THICKNESS"
    assert grouped[1]["count"] == 1

    with pytest.raises(WalterRpcError, match="compact"):
        audit_dfm(None, FakeDocument(), 0, {"object_names": ["ThinBox"], "compact": "yes"})
