from __future__ import annotations

import asyncio
import math
from copy import copy
from types import SimpleNamespace
from typing import Any

import pytest

from walter_bridge.analysis import MAX_MEASURE_PAIRS, audit_geometry
from walter_bridge.inspector import (
    face_normal,
    get_selection,
    query_document,
    query_document_batch,
    query_sub_elements,
)
from walter_bridge.protocol import WalterRpcError
from walter_mcp.server import server as mcp_server
from walter_mcp.toolsets import LOCAL


def test_spatial_sensors_keep_tool_counts_and_extend_schemas() -> None:
    tools = {tool.name: tool for tool in asyncio.run(mcp_server.list_tools())}
    assert len(tools) == 77
    assert len(LOCAL) == 16

    qd_props = tools["query_document"].input_schema["properties"]
    assert "spatial" in qd_props["fields"]["anyOf"][0]["items"]["enum"]
    assert "plane_basis" in qd_props["fields"]["anyOf"][0]["items"]["enum"]
    assert qd_props["fields"]["anyOf"][0]["maxItems"] == 9
    assert qd_props["coordinate_space"]["default"] == "object_shape"
    assert set(qd_props["coordinate_space"]["enum"]) == {
        "object_shape",
        "body_local",
        "world",
    }

    qse_props = tools["query_sub_elements"].input_schema["properties"]
    assert qse_props["coordinate_space"]["default"] == "object_shape"
    assert set(qse_props["coordinate_space"]["enum"]) == {
        "object_shape",
        "body_local",
        "world",
    }

    gs_props = tools["get_selection"].input_schema["properties"]
    assert gs_props["coordinate_space"]["default"] == "object_shape"
    assert set(gs_props["coordinate_space"]["enum"]) == {
        "object_shape",
        "body_local",
        "world",
    }

    ag_props = tools["audit_geometry"].input_schema["properties"]
    mp_schema = ag_props["measure_pairs"]["anyOf"][0]
    assert mp_schema["minItems"] == 1
    assert mp_schema["maxItems"] == 32


def test_face_normal_prefers_interior_uv_point_on_trimmed_face() -> None:
    calls: list[tuple[float, float]] = []

    class FakeTrimmedFace:
        ParameterRange = (0.0, 10.0, 0.0, 10.0)
        CenterOfMass = SimpleNamespace(x=5.0, y=5.0, z=0.0)
        Surface = SimpleNamespace(parameter=lambda _pt: (5.0, 5.0))

        def valueAt(self, u: float, v: float) -> tuple[float, float, float]:
            return (u, v, 0.0)

        def isInside(
            self,
            pt: tuple[float, float, float],
            _tol: float,
            _on_face: bool,
        ) -> bool:
            # Reject center (5, 5) and blind (0.5, 0.5); accept interior corner grid.
            u, v, _z = pt
            return abs(u - 2.5) < 1e-6 and abs(v - 2.5) < 1e-6

        def normalAt(self, u: float, v: float) -> tuple[float, float, float]:
            calls.append((u, v))
            return (0.0, 0.0, 5.0)

    normal = face_normal(FakeTrimmedFace())
    assert normal is not None
    assert calls == [(2.5, 2.5)]
    assert normal == pytest.approx([0.0, 0.0, 1.0])
    assert math.isclose(sum(c * c for c in normal), 1.0, abs_tol=1e-9)


class _SimpleShape:
    def __init__(
        self,
        *,
        xmin: float = 0.0,
        ymin: float = 0.0,
        zmin: float = 0.0,
        xmax: float = 10.0,
        ymax: float = 10.0,
        zmax: float = 4.0,
        shape_type: str = "Solid",
        faces: list[Any] | None = None,
        distance: float = 0.25,
    ) -> None:
        self.BoundBox = SimpleNamespace(
            XMin=xmin,
            YMin=ymin,
            ZMin=zmin,
            XMax=xmax,
            YMax=ymax,
            ZMax=zmax,
            XLength=xmax - xmin,
            YLength=ymax - ymin,
            ZLength=zmax - zmin,
        )
        self.CenterOfMass = SimpleNamespace(
            x=(xmin + xmax) / 2.0,
            y=(ymin + ymax) / 2.0,
            z=(zmin + zmax) / 2.0,
        )
        self.ShapeType = shape_type
        self.Volume = max(0.0, (xmax - xmin) * (ymax - ymin) * (zmax - zmin))
        self.Solids = [object()]
        self.Shells = [object()]
        self.Faces = faces if faces is not None else []
        self.Edges = []
        self.Vertexes = []
        self._distance = distance

    def isNull(self) -> bool:
        return False

    def copy(self) -> _SimpleShape:
        return copy(self)

    def check(self, _run_bop_check: bool) -> None:
        return None

    def isValid(self) -> bool:
        return True

    def isClosed(self) -> bool:
        return True

    def common(self, _other: _SimpleShape) -> SimpleNamespace:
        return SimpleNamespace(Volume=0.0)

    def distToShape(self, _other: _SimpleShape) -> tuple[float, list[Any], list[Any]]:
        return (
            self._distance,
            [
                (
                    SimpleNamespace(x=1.0, y=2.0, z=4.0),
                    SimpleNamespace(x=1.0, y=2.0, z=4.0 + self._distance),
                )
            ],
            [],
        )


class _SimpleObj:
    def __init__(self, name: str, type_id: str, shape: _SimpleShape | None) -> None:
        self.Name = name
        self.Label = name
        self.TypeId = type_id
        self.Shape = shape
        self.InList: list[Any] = []
        self.OutList: list[Any] = []
        self.PropertiesList: list[str] = []
        self.ExpressionEngine: list[Any] = []
        self.State = ["Up-to-date"]

    def getStatusString(self) -> str:
        return ""

    def getSubObject(self, subname: str) -> Any:
        if subname.startswith("Face") and subname[4:].isdigit():
            return self.Shape.Faces[int(subname[4:]) - 1]
        return self.Shape


class _SimpleDoc:
    def __init__(self, name: str, objects: list[_SimpleObj]) -> None:
        self.Name = name
        self.Label = name
        self.FileName = ""
        self.Objects = objects
        self._map = {obj.Name: obj for obj in objects}

    def getObject(self, name: str) -> _SimpleObj | None:
        return self._map.get(name)

    def isSaved(self) -> bool:
        return False


class _SimpleApp:
    def __init__(self, doc: _SimpleDoc) -> None:
        self.ActiveDocument = doc
        self._docs = {doc.Name: doc}

    def listDocuments(self) -> dict[str, _SimpleDoc]:
        return dict(self._docs)

    def getDocument(self, name: str) -> _SimpleDoc:
        return self._docs[name]


class _FakeRevisions:
    def revision(self, _doc: Any) -> int:
        return 3


def test_query_document_coordinate_space_and_batch_validation() -> None:
    box = _SimpleObj("Box", "Part::Box", _SimpleShape())
    doc = _SimpleDoc("SpatialDoc", [box])
    app = _SimpleApp(doc)

    default_res = query_document(app, 3, fields=["spatial"])
    assert "coordinate_space" not in default_res["filters"]
    assert default_res["objects"][0]["spatial"]["coordinate_space"] == "object_shape"
    assert default_res["objects"][0]["spatial"]["owner_body"] is None

    # Standalone object with body_local falls back cleanly in query_document.
    local_res = query_document(app, 3, fields=["spatial"], coordinate_space="body_local")
    assert local_res["filters"]["coordinate_space"] == "body_local"
    assert local_res["objects"][0]["spatial"]["coordinate_space"] == "object_shape"

    with pytest.raises(WalterRpcError, match="coordinate_space"):
        query_document(app, 3, coordinate_space="mars_frame")

    with pytest.raises(WalterRpcError, match="queries cannot be combined"):
        query_document_batch(
            app,
            _FakeRevisions(),
            queries=[{"fields": ["spatial"]}],
            top_level_params={"coordinate_space": "world"},
        )

    batch = query_document_batch(
        app,
        _FakeRevisions(),
        queries=[{"fields": ["spatial"], "coordinate_space": "world"}],
        top_level_params={"compact": True},
    )
    assert batch["results"][0]["objects"][0]["spatial"]["coordinate_space"] == "world"


def test_query_sub_elements_rejects_invalid_space_and_orphan_body_local() -> None:
    orphan = _SimpleObj("Standalone", "Part::Box", _SimpleShape())
    doc = _SimpleDoc("SubDoc", [orphan])
    app = _SimpleApp(doc)

    with pytest.raises(WalterRpcError, match="coordinate_space"):
        query_sub_elements(app, 1, object_name="Standalone", coordinate_space="invalid")

    with pytest.raises(WalterRpcError, match="does not belong to a PartDesign::Body"):
        query_sub_elements(app, 1, object_name="Standalone", coordinate_space="body_local")


def test_audit_geometry_measure_pairs_validation_and_payload() -> None:
    f1 = _SimpleShape(shape_type="Face", distance=0.25)
    f1.normalAt = lambda _u, _v: (0.0, 0.0, 1.0)
    f2 = _SimpleShape(shape_type="Face", distance=0.25)
    f2.normalAt = lambda _u, _v: (0.0, 0.0, -1.0)
    obj_a = _SimpleObj("ObjA", "Part::Box", _SimpleShape(faces=[f1]))
    obj_b = _SimpleObj("ObjB", "Part::Box", _SimpleShape(faces=[f2]))
    doc = _SimpleDoc("MeasureDoc", [obj_a, obj_b])

    plain = audit_geometry(doc, 2, {"object_names": ["ObjA", "ObjB"]})
    assert "distance_measurements" not in plain

    measured = audit_geometry(
        doc,
        2,
        {
            "object_names": ["ObjA", "ObjB"],
            "measure_pairs": [
                {
                    "first": {"object_name": "ObjA", "sub_element": "Face1"},
                    "second": {"object_name": "ObjB", "sub_element": "Face1"},
                }
            ],
        },
    )
    assert measured["distance_measurements"] == [
        {
            "first": "ObjA.Face1",
            "second": "ObjB.Face1",
            "distance_mm": 0.25,
            "point_first_world": [1.0, 2.0, 4.0],
            "point_second_world": [1.0, 2.0, 4.25],
            "normal_angle_deg": 180.0,
            "parallel": True,
        }
    ]

    with pytest.raises(WalterRpcError, match="measure_pairs"):
        audit_geometry(doc, 2, {"object_names": ["ObjA"], "measure_pairs": []})

    too_many = [
        {"first": {"object_name": "ObjA"}, "second": {"object_name": "ObjB"}}
        for _ in range(MAX_MEASURE_PAIRS + 1)
    ]
    with pytest.raises(WalterRpcError, match="measure_pairs"):
        audit_geometry(doc, 2, {"object_names": ["ObjA"], "measure_pairs": too_many})

    with pytest.raises(WalterRpcError, match="Missing"):
        audit_geometry(
            doc,
            2,
            {
                "object_names": ["ObjA"],
                "measure_pairs": [
                    {"first": {"object_name": "Missing"}, "second": {"object_name": "ObjB"}}
                ],
            },
        )

    with pytest.raises(WalterRpcError, match="Face99"):
        audit_geometry(
            doc,
            2,
            {
                "object_names": ["ObjA"],
                "measure_pairs": [
                    {
                        "first": {"object_name": "ObjA", "sub_element": "Face99"},
                        "second": {"object_name": "ObjB"},
                    }
                ],
            },
        )


def test_get_selection_includes_distance_only_for_two_items() -> None:
    obj1 = _SimpleObj("A", "Part::Box", _SimpleShape(distance=1.5))
    obj2 = _SimpleObj("B", "Part::Box", _SimpleShape(distance=1.5))
    obj3 = _SimpleObj("C", "Part::Box", _SimpleShape(distance=1.5))
    doc = _SimpleDoc("SelDoc", [obj1, obj2, obj3])

    def make_gui(objs: list[_SimpleObj]) -> Any:
        selected = [SimpleNamespace(Object=o, SubElementNames=[]) for o in objs]
        return SimpleNamespace(
            ActiveDocument=SimpleNamespace(Document=doc),
            Selection=SimpleNamespace(getSelectionEx=lambda _name: selected),
        )

    one = get_selection(make_gui([obj1]))
    assert "selection_distance" not in one
    assert one["coordinate_space"] == "object_shape"

    two = get_selection(make_gui([obj1, obj2]), coordinate_space="world")
    assert two["coordinate_space"] == "world"
    assert two["selection_distance"]["first"] == "A"
    assert two["selection_distance"]["second"] == "B"
    assert two["selection_distance"]["distance_mm"] == 1.5

    three = get_selection(make_gui([obj1, obj2, obj3]))
    assert "selection_distance" not in three
