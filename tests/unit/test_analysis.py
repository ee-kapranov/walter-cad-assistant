from __future__ import annotations

from copy import copy
from types import SimpleNamespace
from typing import Any

import pytest

from walter_bridge.analysis import audit_geometry
from walter_bridge.inspector import tree_hygiene_warnings
from walter_bridge.protocol import WalterRpcError


class FakeShape:
    def __init__(self, name: str, *, common_volume: float = 0.0) -> None:
        self.name = name
        self.common_volume = common_volume
        self.BoundBox = SimpleNamespace(
            XMin=0.0,
            YMin=0.0,
            ZMin=0.0,
            XMax=10.0,
            YMax=10.0,
            ZMax=10.0,
            XLength=10.0,
            YLength=10.0,
            ZLength=10.0,
        )
        self.CenterOfMass = SimpleNamespace(x=5.0, y=5.0, z=5.0)
        self.Volume = 1000.0
        self.ShapeType = "Solid"
        self.Solids = [object()]
        self.Shells = [object()]
        self.Faces = [object()] * 6
        self.Edges = [object()] * 12
        self.Vertexes = [object()] * 8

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
        return SimpleNamespace(Volume=self.common_volume)


class FakeObject:
    def __init__(self, name: str, shape: FakeShape | None) -> None:
        self.Name = name
        self.Label = f"{name} Label"
        self.TypeId = "PartDesign::Feature"
        self.State = ["Up-to-date"]
        self.InList: list[Any] = []
        self.OutList: list[Any] = []
        self.Shape = shape

    def getStatusString(self) -> str:
        return ""


class FakeDocument:
    Name = "AuditDocument"

    def __init__(self, objects: list[FakeObject]) -> None:
        self.objects = {obj.Name: obj for obj in objects}
        self.Objects = objects
        self.mutation_count = 0

    def getObject(self, name: str) -> FakeObject | None:
        return self.objects.get(name)


@pytest.mark.parametrize(
    ("common_volume", "classification", "interference"),
    [
        (0.0, "clear", False),
        (0.02, "contact_or_noise", False),
        (0.5, "collision", True),
    ],
)
def test_audit_geometry_classifies_common_volume(
    common_volume: float,
    classification: str,
    interference: bool,
) -> None:
    first = FakeObject("First", FakeShape("First", common_volume=common_volume))
    second = FakeObject("Second", FakeShape("Second"))
    document = FakeDocument([first, second])

    result = audit_geometry(
        document,
        7,
        {
            "object_names": ["First", "Second"],
            "interference_threshold": 0.05,
        },
    )

    assert result["state_revision"] == 7
    assert result["objects"][0]["Name"] == "First"
    assert result["objects"][0]["volume"] == 1000.0
    assert result["objects"][0]["center_of_mass"] == [5.0, 5.0, 5.0]
    assert result["objects"][0]["bop_check"] == {"valid": True, "messages": []}
    assert result["pairs"] == [
        {
            "first": "First",
            "second": "Second",
            "common_volume": common_volume,
            "interference_threshold": 0.05,
            "classification": classification,
            "interference": interference,
        }
    ]
    assert result["valid_geometry"] is True
    assert result["interference"] is interference
    assert document.mutation_count == 0


def test_audit_geometry_computes_compound_center_of_mass_from_solids() -> None:
    shape = FakeShape("Compound")
    del shape.CenterOfMass
    shape.ShapeType = "CompSolid"
    shape.Volume = 300.0
    shape.Solids = [
        SimpleNamespace(
            Volume=100.0,
            CenterOfMass=SimpleNamespace(x=0.0, y=0.0, z=0.0),
        ),
        SimpleNamespace(
            Volume=200.0,
            CenterOfMass=SimpleNamespace(x=9.0, y=6.0, z=3.0),
        ),
    ]
    document = FakeDocument([FakeObject("Compound", shape)])

    result = audit_geometry(
        document,
        9,
        {"object_names": ["Compound"], "interference_threshold": 0.05},
    )

    assert result["objects"][0]["center_of_mass"] == [6.0, 4.0, 2.0]
    assert result["objects"][0]["solid_count"] == 2
    assert result["state_revision"] == 9


def test_audit_geometry_uses_body_tip_for_sequential_history() -> None:
    sketch = FakeObject("PadSketch", FakeShape("PadSketch", common_volume=40.0))
    pad = FakeObject("Pad", FakeShape("Pad", common_volume=40.0))
    pocket = FakeObject("Pocket", FakeShape("Pocket", common_volume=0.0))
    body = FakeObject("Body", pocket.Shape)
    body.TypeId = "PartDesign::Body"
    body.Group = [sketch, pad, pocket]
    body.OutList = [sketch, pad, pocket]
    body.Tip = pocket
    sketch.InList = [body]
    pad.InList = [body]
    pocket.InList = [body]
    document = FakeDocument([body, sketch, pad, pocket])

    result = audit_geometry(
        document,
        11,
        {"object_names": ["Pad", "Pocket"], "interference_threshold": 0.05},
    )

    assert [item["Name"] for item in result["objects"]] == ["Pad", "Pocket"]
    assert result["pairs"] == []
    assert result["warnings"] == [
        {
            "code": "SAME_BODY_HISTORY_SKIPPED",
            "body_name": "Body",
            "tip_name": "Pocket",
            "requested_object_names": ["Pad", "Pocket"],
            "skipped_object_names": ["Pad"],
            "message": (
                "PartDesign feature history in one Body is represented by its "
                "Tip for collision checks"
            ),
        }
    ]


@pytest.mark.parametrize("threshold", [-1, True, float("inf"), float("nan"), "0.05"])
def test_audit_geometry_rejects_invalid_threshold(threshold: Any) -> None:
    document = FakeDocument([FakeObject("First", FakeShape("First"))])

    with pytest.raises(WalterRpcError, match="threshold") as exc_info:
        audit_geometry(
            document,
            0,
            {"object_names": ["First"], "interference_threshold": threshold},
        )

    assert exc_info.value.error_code == "INVALID_REQUEST"


def test_audit_geometry_requires_unique_existing_shapes() -> None:
    document = FakeDocument(
        [
            FakeObject("First", FakeShape("First")),
            FakeObject("Empty", None),
        ]
    )

    with pytest.raises(WalterRpcError, match="duplicates"):
        audit_geometry(document, 0, {"object_names": ["First", "First"]})
    with pytest.raises(WalterRpcError, match="not found"):
        audit_geometry(document, 0, {"object_names": ["Missing"]})
    with pytest.raises(WalterRpcError, match="no auditable shape"):
        audit_geometry(document, 0, {"object_names": ["Empty"]})


def test_tree_hygiene_detects_duplicate_bodies_without_false_positives() -> None:
    first = FakeObject("Body", FakeShape("First"))
    first.TypeId = "PartDesign::Body"
    duplicate = FakeObject("Body001", FakeShape("Duplicate"))
    duplicate.TypeId = "PartDesign::Body"
    distinct = FakeObject("Body002", FakeShape("Distinct"))
    distinct.TypeId = "PartDesign::Body"
    distinct.Shape.Volume = 1010.0
    distinct.Shape.BoundBox.XMin = 0.2
    document = FakeDocument([first, duplicate, distinct])

    warnings = tree_hygiene_warnings(document)
    duplicate_warnings = [
        warning
        for warning in warnings
        if warning["code"] == "DUPLICATE_BODY_GEOMETRY"
    ]

    assert len(duplicate_warnings) == 1
    assert duplicate_warnings[0]["object_names"] == ["Body", "Body001"]
    assert duplicate_warnings == sorted(
        duplicate_warnings,
        key=lambda warning: warning["object_names"],
    )
    assert all(
        warning["recommended_delete_object_names"][-1] != "Body"
        for warning in duplicate_warnings
    )
    assert all(
        warning["metrics"]["volume_ratio"] <= 0.001
        and warning["metrics"]["max_bounding_box_delta_mm"] <= 0.1
        for warning in duplicate_warnings
    )


def test_tree_hygiene_detects_empty_bodies_and_duplicate_varsets() -> None:
    empty = FakeObject("Body", None)
    empty.TypeId = "PartDesign::Body"
    first_varset = SimpleNamespace(
        Name="Parameters",
        Label="Parameters",
        TypeId="App::VarSet",
        PropertiesList=["Wall", "Label", "Shape"],
        Wall=1.5,
    )
    first_varset.getExpression = lambda _name: None
    second_varset = SimpleNamespace(
        Name="Parameters001",
        Label="Parameters",
        TypeId="App::VarSet",
        PropertiesList=["Wall", "Label", "Shape"],
        Wall=1.5,
    )
    second_varset.getExpression = lambda _name: None
    document = FakeDocument([empty, first_varset, second_varset])  # type: ignore[list-item]

    warnings = tree_hygiene_warnings(document)

    assert {"EMPTY_BODY", "ORPHANED_BODY", "DUPLICATE_VARSET"} <= {
        warning["code"] for warning in warnings
    }


def test_audit_geometry_skips_bop_check_for_high_face_count_shapes() -> None:
    shape = FakeShape("Tessellated")
    shape.Faces = [object()] * 1501

    def fail_check(_run_bop_check: bool) -> None:
        raise AssertionError("shape.check must be skipped for high-face shapes")

    def fail_valid() -> bool:
        raise AssertionError("shape.isValid must be skipped for high-face shapes")

    shape.check = fail_check  # type: ignore[method-assign]
    shape.isValid = fail_valid  # type: ignore[method-assign]
    document = FakeDocument([FakeObject("Tessellated", shape)])

    result = audit_geometry(
        document,
        3,
        {"object_names": ["Tessellated"], "interference_threshold": 0.05},
    )

    item = result["objects"][0]
    assert item["bop_check"]["skipped"] is True
    assert item["bop_check"]["valid"] is False
    assert item["is_valid"] is None
    assert item["valid_geometry"] is False
    assert result["valid_geometry"] is False
    assert any(
        warning["code"] == "BOP_CHECK_SKIPPED_HIGH_FACE_COUNT"
        and warning["object_name"] == "Tessellated"
        for warning in result["warnings"]
    )


def test_semantic_object_skips_is_valid_for_high_face_count_shapes() -> None:
    from walter_bridge.snapshot import semantic_object

    shape = FakeShape("Tessellated")
    shape.Faces = [object()] * 1501
    shape.Area = 123.0

    def fail_valid() -> bool:
        raise AssertionError("shape.isValid must be skipped for high-face shapes")

    shape.isValid = fail_valid  # type: ignore[method-assign]
    obj = FakeObject("Tessellated", shape)

    item = semantic_object(obj, fields={"shape"})

    assert item["shape"]["is_valid"] is None
    assert item["shape"]["validity_check_skipped"] is True
    assert item["shape"]["face_count"] == 1501


def test_query_sub_elements_truncates_scan_for_high_face_count_shapes() -> None:
    from walter_bridge.inspector import query_sub_elements

    class FakeFaceElement:
        ShapeType = "Face"
        Area = 1.0
        BoundBox = SimpleNamespace(
            XMin=0.0,
            YMin=0.0,
            ZMin=0.0,
            XMax=1.0,
            YMax=1.0,
            ZMax=0.0,
        )
        CenterOfMass = SimpleNamespace(x=0.5, y=0.5, z=0.0)
        Surface = None

    shape = FakeShape("Tessellated")
    shape.Faces = [FakeFaceElement() for _ in range(2001)]
    obj = FakeObject("Tessellated", shape)
    document = FakeDocument([obj])
    document.Label = "AuditDocument"  # type: ignore[attr-defined]
    app = SimpleNamespace(
        ActiveDocument=document,
        listDocuments=lambda: [document.Name],
        getDocument=lambda name: document if name == document.Name else None,
    )

    result = query_sub_elements(
        app,
        5,
        object_name="Tessellated",
        sub_element_types=["face"],
        limit=1,
    )

    assert result["returned_count"] == 1
    assert result["truncated_scan"] is True
    assert result["scanned_count"] == 1
    assert result["total_elements_in_shape"] == 2001
    assert result["total_count"] == 2001
    assert result["sub_elements"][0]["sub_element"] == "Face1"


def test_audit_geometry_scope_and_skip_cots_step() -> None:
    shape_a = FakeShape("PartA")
    shape_b = FakeShape("PartB")
    shape_b.BoundBox = SimpleNamespace(
        XMin=100.0,
        YMin=0.0,
        ZMin=0.0,
        XMax=110.0,
        YMax=10.0,
        ZMax=10.0,
        XLength=10.0,
        YLength=10.0,
        ZLength=10.0,
    )
    common_calls = 0

    def fail_common(_other: FakeShape) -> SimpleNamespace:
        nonlocal common_calls
        common_calls += 1
        return SimpleNamespace(Volume=0.0)

    shape_a.common = fail_common  # type: ignore[method-assign]
    shape_b.common = fail_common  # type: ignore[method-assign]

    cots_shape = FakeShape("MotorSTEP")
    cots_obj = FakeObject("MotorSTEP", cots_shape)
    cots_obj.Label = "NEMA17.step"
    cots_obj.TypeId = "App::Link"

    obj_a = FakeObject("PartA", shape_a)
    obj_b = FakeObject("PartB", shape_b)
    doc = FakeDocument([obj_a, obj_b, cots_obj])

    validity_only = audit_geometry(
        doc,
        10,
        {"object_names": ["PartA", "PartB"], "scope": "validity_only"},
    )
    assert validity_only["scope"] == "validity_only"
    assert validity_only["degraded"] is False
    assert validity_only["pairs"] == []
    assert any(
        w["code"] == "PAIRWISE_INTERFERENCE_SKIPPED_BY_SCOPE"
        for w in validity_only["warnings"]
    )
    assert common_calls == 0

    prefiltered = audit_geometry(
        doc,
        11,
        {
            "object_names": ["PartA", "PartB", "MotorSTEP"],
            "scope": "bbox_prefiltered",
            "skip_cots_step": True,
        },
    )
    assert prefiltered["scope"] == "bbox_prefiltered"
    assert len(prefiltered["objects"]) == 2
    assert prefiltered["skipped_objects"] == [
        {"Name": "MotorSTEP", "reason": "STEP_REFERENCE"}
    ]
    assert prefiltered["pairs"][0]["prefiltered_by_bbox"] is True
    assert prefiltered["pairs"][0]["classification"] == "clear"
    assert common_calls == 0


def test_audit_geometry_timeout_degrades_and_auto_records_warning(
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import json

    import walter_bridge.analysis as analysis_mod
    from walter_mcp import server as _srv
    from walter_mcp.tools.analysis import audit_geometry as mcp_audit_geometry

    doc_path = tmp_path / "Assembly.FCStd"
    doc_path.write_bytes(b"FCStd")

    ticks = iter([0.0, 2.0, 2.0, 2.0])
    monkeypatch.setattr(analysis_mod.time, "monotonic", lambda: next(ticks))

    obj_a = FakeObject("PartA", FakeShape("PartA"))
    obj_b = FakeObject("PartB", FakeShape("PartB"))
    doc = FakeDocument([obj_a, obj_b])
    doc.FileName = str(doc_path)  # type: ignore[attr-defined]

    degraded_result = audit_geometry(
        doc,
        42,
        {"object_names": ["PartA", "PartB"], "timeout_s": 1.0},
    )
    assert degraded_result["degraded"] is True
    assert degraded_result["partial"] is True
    assert degraded_result["skipped_pairs_count"] == 1
    assert any(
        w["code"] == "AUDIT_TIME_BUDGET_EXCEEDED"
        for w in degraded_result["warnings"]
    )
    assert any(
        "brep_local_clearance" in w.get("hint", "")
        for w in degraded_result["warnings"]
    )

    class FakeClient:
        def call(
            self,
            method: str,
            params: dict[str, Any] | None = None,
            *,
            timeout: float | None = None,
        ) -> dict[str, Any]:
            assert method == "audit_geometry"
            assert timeout == 3.0
            assert params is not None and params["timeout_s"] == 1.0
            return dict(degraded_result)

    monkeypatch.setattr(_srv, "client", FakeClient())
    response = mcp_audit_geometry(object_names=["PartA", "PartB"], timeout_s=1.0)
    assert response["degraded"] is True
    payload = json.loads((tmp_path / "walter_docs" / "verification.json").read_text("utf-8"))
    assert payload["entries"][-1]["status"] == "warning"
    assert payload["entries"][-1]["metrics"]["degraded"] is True
