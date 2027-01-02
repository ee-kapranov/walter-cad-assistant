from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from walter_bridge import analysis
from walter_bridge.protocol import WalterRpcError
from walter_mcp import server as srv
from walter_mcp.toolsets import CORE, LOCAL, READ_ONLY, TOOLSETS

ROOT = Path(__file__).resolve().parents[2]


class _FakePoint:
    def __init__(self, x: float, y: float, z: float) -> None:
        self.x = x
        self.y = y
        self.z = z


class _FakeBox:
    def __init__(
        self,
        xmin: float,
        ymin: float,
        zmin: float,
        xmax: float,
        ymax: float,
        zmax: float,
    ) -> None:
        self.XMin = xmin
        self.YMin = ymin
        self.ZMin = zmin
        self.XMax = xmax
        self.YMax = ymax
        self.ZMax = zmax
        self.XLength = xmax - xmin
        self.YLength = ymax - ymin
        self.ZLength = zmax - zmin


class _FakeShape:
    def __init__(
        self,
        name: str,
        *,
        volume: float = 0.0,
        bbox: _FakeBox | None = None,
        faces: int = 0,
        edges: int = 0,
        common_map: dict[str, _FakeShape] | None = None,
        dist_map: dict[str, tuple[float, tuple[_FakePoint, _FakePoint]]] | None = None,
        section_map: dict[str, _FakeShape] | None = None,
    ) -> None:
        self.name = name
        self.Volume = volume
        self.BoundBox = bbox or _FakeBox(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        self.Faces = [object()] * faces
        self.Edges = [object()] * edges
        self.Placement = None
        self._common_map = common_map or {}
        self._dist_map = dist_map or {}
        self._section_map = section_map or {}

    def isNull(self) -> bool:
        return self.Volume <= 0.0 and not self.Faces and not self.Edges

    def copy(self) -> _FakeShape:
        return self

    def common(self, other: _FakeShape) -> _FakeShape:
        if other.name in self._common_map:
            return self._common_map[other.name]
        return _FakeShape(f"{self.name}&{other.name}", volume=0.0)

    def distToShape(
        self,
        other: _FakeShape,
    ) -> tuple[float, list[tuple[_FakePoint, _FakePoint]], list[Any]]:
        if other.name in self._dist_map:
            dist, pts = self._dist_map[other.name]
            return dist, [pts], []
        return 0.0, [(_FakePoint(0.0, 0.0, 0.0), _FakePoint(0.0, 0.0, 0.0))], []

    def section(self, other: _FakeShape) -> _FakeShape:
        if other.name in self._section_map:
            return self._section_map[other.name]
        return _FakeShape(f"sec_{self.name}", edges=0)


class _FakeObj:
    def __init__(self, name: str, shape: _FakeShape, type_id: str = "Part::Feature") -> None:
        self.Name = name
        self.Label = name
        self.TypeId = type_id
        self.Shape = shape
        self.InList: list[Any] = []
        self.OutList: list[Any] = []
        self.State: list[str] = []


class _FakeDoc:
    def __init__(self, objects: list[_FakeObj], name: str = "LocalCheckDoc") -> None:
        self.Name = name
        self.FileName = ""
        self.Objects = objects
        self._by_name = {obj.Name: obj for obj in objects}

    def getObject(self, name: str) -> _FakeObj | None:
        return self._by_name.get(name)


def test_brep_local_clearance_validation_errors() -> None:
    doc = _FakeDoc(
        [
            _FakeObj("A", _FakeShape("A", volume=10.0)),
            _FakeObj("B", _FakeShape("B", volume=10.0)),
        ]
    )

    with pytest.raises(WalterRpcError, match="between 2 and"):
        analysis.brep_local_clearance(
            doc,
            1,
            {"object_names": ["A"], "region_box": [0, 0, 0, 1, 1, 1]},
        )

    with pytest.raises(WalterRpcError, match="local ROI is required"):
        analysis.brep_local_clearance(doc, 1, {"object_names": ["A", "B"]})

    with pytest.raises(WalterRpcError, match="not both"):
        analysis.brep_local_clearance(
            doc,
            1,
            {
                "object_names": ["A", "B"],
                "region_box": [0, 0, 0, 1, 1, 1],
                "center": [0, 0, 0],
                "radius": 1.0,
            },
        )

    with pytest.raises(WalterRpcError, match="x_min < x_max"):
        analysis.brep_local_clearance(
            doc,
            1,
            {"object_names": ["A", "B"], "region_box": [2, 0, 0, 1, 1, 1]},
        )

    with pytest.raises(WalterRpcError, match="non-zero vector"):
        analysis.brep_local_clearance(
            doc,
            1,
            {
                "object_names": ["A", "B"],
                "center": [0, 0, 0],
                "radius": 2.0,
                "section_plane": {"point": [0, 0, 0], "normal": [0, 0, 0]},
            },
        )


def test_brep_local_clearance_behavior_and_section_plane(monkeypatch: pytest.MonkeyPatch) -> None:
    roi_shape = _FakeShape("ROI", volume=100.0, faces=6)
    plane_shape = _FakeShape("PLANE", faces=1)
    monkeypatch.setattr(analysis, "_make_roi_box_shape", lambda _box: roi_shape)
    monkeypatch.setattr(analysis, "_make_section_plane_shape", lambda _p, _b: plane_shape)

    sec_a = _FakeShape("SEC_A", edges=4)
    sec_b = _FakeShape("SEC_B", edges=4)
    sec_a._dist_map["SEC_B"] = (1.5, (_FakePoint(1.0, 2.0, 3.0), _FakePoint(2.5, 2.0, 3.0)))

    clip_a = _FakeShape(
        "CLIP_A",
        volume=12.0,
        bbox=_FakeBox(0, 0, 0, 1, 2, 3),
        faces=6,
        section_map={"PLANE": sec_a},
    )
    clip_b = _FakeShape(
        "CLIP_B",
        volume=10.0,
        bbox=_FakeBox(2.5, 0, 0, 4, 2, 3),
        faces=6,
        section_map={"PLANE": sec_b},
    )
    clip_a._dist_map["CLIP_B"] = (1.5, (_FakePoint(1.0, 1.0, 1.0), _FakePoint(2.5, 1.0, 1.0)))
    clip_a._common_map["CLIP_B"] = _FakeShape("OV", volume=0.0)

    clip_c = _FakeShape("CLIP_C", volume=0.0)  # outside ROI

    a = _FakeObj("A", _FakeShape("A", volume=50.0, common_map={"ROI": clip_a}))
    b = _FakeObj("B", _FakeShape("B", volume=50.0, common_map={"ROI": clip_b}))
    c = _FakeObj("C", _FakeShape("C", volume=50.0, common_map={"ROI": clip_c}))
    doc = _FakeDoc([a, b, c])

    # Clear with sufficient min_required_clearance_mm
    res_pass = analysis.brep_local_clearance(
        doc,
        7,
        {
            "object_names": ["A", "B", "C"],
            "center": [2.0, 1.0, 1.0],
            "half_extents": [5.0, 5.0, 5.0],
            "min_required_clearance_mm": 1.0,
            "section_plane": {"point": [2.0, 2.0, 3.0], "normal": [0.0, 0.0, 1.0]},
        },
    )
    assert res_pass["verification_scope"] == "brep_local_3d"
    assert res_pass["state_revision"] == 7
    assert res_pass["passed"] is True
    assert res_pass["interference"] is False
    assert res_pass["min_clearance_mm"] == pytest.approx(1.5)
    by_pair = {(p["first"], p["second"]): p for p in res_pass["pairs"]}
    ab = by_pair[("A", "B")]
    assert ab["status"] == "clear"
    assert ab["fit_class"] == "free"
    assert ab["meets_min_clearance"] is True
    assert ab["section_in_plane"] is True
    assert ab["section_distance_mm"] == pytest.approx(1.5)
    assert ab["section_overlap"] is False
    assert by_pair[("A", "C")]["status"] == "outside_region"
    assert by_pair[("B", "C")]["status"] == "outside_region"

    # Fail when required clearance exceeds measured gap
    res_fail_gap = analysis.brep_local_clearance(
        doc,
        7,
        {
            "object_names": ["A", "B"],
            "center": [2.0, 1.0, 1.0],
            "radius": 5.0,
            "min_required_clearance_mm": 2.0,
        },
    )
    assert res_fail_gap["passed"] is False
    assert res_fail_gap["pairs"][0]["meets_min_clearance"] is False

    # Interference inside ROI
    clip_a._common_map["CLIP_B"] = _FakeShape("OV", volume=0.75)
    res_hit = analysis.brep_local_clearance(
        doc,
        7,
        {
            "object_names": ["A", "B"],
            "region_box": [-3.0, -4.0, -4.0, 7.0, 6.0, 6.0],
        },
    )
    assert res_hit["passed"] is False
    assert res_hit["interference"] is True
    assert res_hit["pairs"][0]["status"] == "interference"
    assert res_hit["pairs"][0]["fit_class"] == "interference"
    assert res_hit["pairs"][0]["local_common_volume_mm3"] == pytest.approx(0.75)


def test_brep_local_clearance_same_body_collapse(monkeypatch: pytest.MonkeyPatch) -> None:
    roi_shape = _FakeShape("ROI", volume=100.0, faces=6)
    monkeypatch.setattr(analysis, "_make_roi_box_shape", lambda _box: roi_shape)

    body = _FakeObj("Body1", _FakeShape("Body1", volume=10.0), type_id="PartDesign::Body")
    pad = _FakeObj("Pad1", _FakeShape("Pad1", volume=10.0), type_id="PartDesign::Pad")
    body.Group = [pad]  # type: ignore[attr-defined]
    body.Tip = pad  # type: ignore[attr-defined]
    pad.InList = [body]
    other = _FakeObj("Other", _FakeShape("Other", volume=10.0))

    # Collapsing Body1 + Pad1 leaves only 1 distinct target -> INVALID_REQUEST
    doc_one = _FakeDoc([body, pad])
    with pytest.raises(WalterRpcError, match="At least 2 distinct"):
        analysis.brep_local_clearance(
            doc_one,
            1,
            {"object_names": ["Body1", "Pad1"], "region_box": [0, 0, 0, 5, 5, 5]},
        )

    doc_two = _FakeDoc([body, pad, other])
    res = analysis.brep_local_clearance(
        doc_two,
        1,
        {"object_names": ["Body1", "Pad1", "Other"], "region_box": [0, 0, 0, 5, 5, 5]},
    )
    assert any(w["code"] == "SAME_BODY_HISTORY_SKIPPED" for w in res["warnings"])


def test_brep_local_clearance_mcp_exposure_and_auto_record(monkeypatch: pytest.MonkeyPatch) -> None:
    tools = {tool.name for tool in asyncio.run(srv.server.list_tools())}
    assert "brep_local_clearance" in tools
    assert "brep_local_clearance" in CORE
    assert "brep_local_clearance" in READ_ONLY
    assert "brep_local_clearance" in TOOLSETS["qa_readonly"]
    assert "brep_local_clearance" not in LOCAL
    assert len(LOCAL) == 16

    recorded: list[dict[str, Any]] = []

    class _FakeClient:
        def call(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
            assert method == "brep_local_clearance"
            assert params["object_names"] == ["A", "B"]
            return {
                "doc_name": "Doc",
                "file_path": None,
                "state_revision": 3,
                "verification_scope": "brep_local_3d",
                "passed": False,
                "interference": True,
                "min_clearance_mm": 0.0,
                "pairs": [
                    {
                        "first": "A",
                        "second": "B",
                        "interference": True,
                        "local_common_volume_mm3": 1.25,
                        "local_distance_mm": 0.0,
                    }
                ],
            }

    monkeypatch.setattr(srv, "client", _FakeClient())
    monkeypatch.setattr(
        "walter_mcp.tools.analysis._auto_record_verification",
        lambda result, **kwargs: recorded.append(kwargs),
    )

    out = srv.brep_local_clearance(
        object_names=["A", "B"],
        region_box=(0.0, 0.0, 0.0, 5.0, 5.0, 5.0),
    )
    assert out["passed"] is False
    assert len(recorded) == 1
    assert recorded[0]["source"] == "auto:brep_local_clearance"
    assert recorded[0]["status"] == "fail"
    assert recorded[0]["check_type"] == "geometry"
    assert recorded[0]["defects"][0]["measured"] == pytest.approx(1.25)


def test_visual_triggers_math_contract_present_across_qa_and_server() -> None:
    targets = [
        ROOT / "skills" / "agents" / "walter-qa.md",
        ROOT / "skills" / "walter-qa-review" / "SKILL.md",
        ROOT / "skills" / "agents" / "walter.md",
        ROOT / "skills" / "agents" / "walter-technologist.md",
        ROOT / "skills" / "agents" / "walter-reverse-engineer.md",
        ROOT / "walter_mcp" / "server.py",
    ]
    for path in targets:
        text = path.read_text(encoding="utf-8")
        assert "brep_local_clearance" in text, f"missing brep_local_clearance in {path}"
        assert "2d_raster_advisory" in text, f"missing 2d_raster_advisory in {path}"
        assert "requires_brep_verification" in text, f"missing requires_brep_verification in {path}"
        assert "Visual-Triggers-Math" in text, f"missing Visual-Triggers-Math in {path}"
        assert "BoundBox" in text, f"missing BoundBox rule in {path}"

    for qa_path in (
        ROOT / "skills" / "walter-qa-review" / "SKILL.md",
        ROOT / "skills" / "agents" / "walter-qa.md",
    ):
        qa_text = qa_path.read_text(encoding="utf-8")
        assert "Never Visual-as-Verdict" in qa_text
        assert "pixels" in qa_text
        assert "curved/thin walls" in qa_text
        assert "run_reusable_tool" in qa_text


def test_brep_local_clearance_reusable_tool_registry_and_ast() -> None:
    import hashlib
    import json

    from walter_tools.sdk import (
        validate_params,
        validate_registry_entry,
        validate_tool_source,
    )

    registry = json.loads(
        (ROOT / "walter_tools" / "registry.json").read_text(encoding="utf-8")
    )
    entries = [e for e in registry["tools"] if e["id"] == "brep_local_clearance"]
    assert len(entries) == 1
    entry = entries[0]
    validate_registry_entry(entry)
    assert entry["category"] == "analysis"
    assert entry["native_objects_created"] == []
    assert entry["test_status"] == "passing"

    source_path = (
        ROOT / "walter_tools" / "tools" / "analysis" / "brep_local_clearance.py"
    )
    source = source_path.read_text(encoding="utf-8")
    assert entry["source_sha256"] == hashlib.sha256(source.encode("utf-8")).hexdigest()
    validate_tool_source(source, filename=str(source_path))

    # Schema accepts both null and [z_min, z_max] for z_range
    validate_params(
        {
            "source_object_name": "Support",
            "target_object_name": "Shell",
            "z_range": None,
        },
        entry["parameters"],
        tool_id="brep_local_clearance",
    )
    validate_params(
        {
            "source_object_name": "Support",
            "target_object_name": "Shell",
            "z_range": [35.0, 52.0],
            "slice_count": 5,
            "protrusion_check": True,
            "clearance_threshold_mm": 0.15,
        },
        entry["parameters"],
        tool_id="brep_local_clearance",
    )
