from __future__ import annotations

import math
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import FreeCAD as App
import Part
import pytest

from walter_bridge.dispatcher import BridgeDispatcher
from walter_bridge.protocol import WalterRpcError
from walter_tools.loader import ToolLoader


def _thread_depth_mm(
    pitch_mm: float,
    turn_gap_mm: float = 0.06,
    crest_flat_mm: float = 0.4,
    flank_angle_deg: float = 45.0,
) -> float:
    half_root = (pitch_mm - turn_gap_mm) / 2.0
    half_crest = crest_flat_mm / 2.0
    return (half_root - half_crest) * math.tan(math.radians(flank_angle_deg))


def _add_shaft_body(
    document: Any,
    body_name: str,
    radius_mm: float,
    height_mm: float,
    center: tuple[float, float] = (0.0, 0.0),
) -> Any:
    body = document.addObject("PartDesign::Body", body_name)
    sk = body.newObject("Sketcher::SketchObject", f"{body_name}BaseSk")
    sk.AttachmentSupport = [(document.XY_Plane, "")]
    sk.MapMode = "FlatFace"
    sk.addGeometry(
        Part.Circle(App.Vector(center[0], center[1], 0.0), App.Vector(0, 0, 1), radius_mm),
        False,
    )
    pad = body.newObject("PartDesign::Pad", f"{body_name}Base")
    pad.Profile = sk
    pad.Length = height_mm
    body.Tip = pad
    sk.Visibility = False
    document.recompute()
    return body


def _add_nut_body(
    document: Any,
    body_name: str,
    inner_radius_mm: float,
    outer_radius_mm: float,
    height_mm: float,
    center: tuple[float, float] = (0.0, 0.0),
) -> Any:
    body = document.addObject("PartDesign::Body", body_name)
    sk = body.newObject("Sketcher::SketchObject", f"{body_name}BaseSk")
    sk.AttachmentSupport = [(document.XY_Plane, "")]
    sk.MapMode = "FlatFace"
    sk.addGeometry(
        Part.Circle(
            App.Vector(center[0], center[1], 0.0), App.Vector(0, 0, 1), outer_radius_mm
        ),
        False,
    )
    sk.addGeometry(
        Part.Circle(
            App.Vector(center[0], center[1], 0.0), App.Vector(0, 0, 1), inner_radius_mm
        ),
        False,
    )
    pad = body.newObject("PartDesign::Pad", f"{body_name}Base")
    pad.Profile = sk
    pad.Length = height_mm
    body.Tip = pad
    sk.Visibility = False
    document.recompute()
    return body


@pytest.fixture
def helix_session() -> Iterator[tuple[BridgeDispatcher, Any, Path]]:
    source_root = Path(__file__).resolve().parents[1]
    temporary_root = Path(tempfile.mkdtemp(prefix="walter-helix-thread-"))
    shutil.copytree(source_root, temporary_root, dirs_exist_ok=True)
    name = "WalterHelixThreadTest"
    if name in App.listDocuments():
        App.closeDocument(name)
    document = App.newDocument(name)
    bridge = BridgeDispatcher(App, tool_loader=ToolLoader(temporary_root))
    bridge.revisions.attach(App)
    try:
        yield bridge, document, temporary_root
    finally:
        bridge.revisions.detach(App)
        if name in App.listDocuments():
            App.closeDocument(name)
        shutil.rmtree(temporary_root)


def test_external_and_internal_m16_pair_bop_slices_and_clearance(
    helix_session: tuple[BridgeDispatcher, Any, Path],
) -> None:
    bridge, document, _root = helix_session
    pitch = 2.0
    length = 10.0
    depth = _thread_depth_mm(pitch)
    r_minor_ext = 16.0 / 2.0 - depth
    r_minor_int = 16.0 / 2.0 - depth + 0.25

    ext_body = _add_shaft_body(document, "ExtBody", r_minor_ext, length + pitch)
    int_body = _add_nut_body(document, "IntBody", r_minor_int, 12.0, length + pitch)

    ext_res = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "parametric_helix_thread",
            "params": {
                "body_name": "ExtBody",
                "thread_type": "external",
                "thread_size": "M16",
                "pitch_mm": pitch,
                "length_mm": length,
                "clearance_mm": 0.0,
                "phase_angle_deg": 15.0,
                "varset_name": "ExtThreadParams",
                "plane_name": "ExtThreadPlane",
                "sketch_name": "ExtThreadProfile",
                "feature_name": "ExtThreadHelix",
            },
        },
    )
    int_res = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "parametric_helix_thread",
            "params": {
                "body_name": "IntBody",
                "thread_type": "internal",
                "thread_size": "M16",
                "pitch_mm": pitch,
                "length_mm": length,
                "clearance_mm": 0.25,
                "phase_angle_deg": 15.0,
                "varset_name": "IntThreadParams",
                "plane_name": "IntThreadPlane",
                "sketch_name": "IntThreadProfile",
                "feature_name": "IntThreadHelix",
            },
        },
    )

    assert ext_res["fully_constrained"] is True
    assert ext_res["bop_valid"] is True
    assert ext_res["seam_offset_applied"] is False
    assert ext_res["warnings"] == []
    assert int_res["fully_constrained"] is True
    assert int_res["bop_valid"] is True
    assert int_res["extend_ends"] is True
    assert document.ExtThreadHelix.TypeId == "PartDesign::AdditiveHelix"
    assert document.IntThreadHelix.TypeId == "PartDesign::SubtractiveHelix"
    assert document.ExtThreadProfile.FullyConstrained
    assert document.IntThreadProfile.FullyConstrained
    assert len(ext_body.Shape.Solids) == 1
    assert len(int_body.Shape.Solids) == 1
    assert ext_body.Shape.isValid() and ext_body.Shape.check(True) is None
    assert int_body.Shape.isValid() and int_body.Shape.check(True) is None

    # 20 Z-slice QA on both bodies
    for body_name in ("ExtBody", "IntBody"):
        slices = bridge.execute(
            "run_reusable_tool",
            {
                "expected_revision": bridge.revisions.revision(document),
                "tool_id": "stl_slice_inspector",
                "params": {"object_name": body_name, "slice_count": 20},
            },
        )
        assert slices["slice_count"] == 20
        assert slices["summary"]["total_open_breaks"] == 0
        assert slices["summary"]["total_self_intersections"] == 0
        assert slices["summary"]["total_non_manifold_junctions"] == 0

    # Zero interference on assembled pair at clearance_mm=0.25
    common = ext_body.Shape.common(int_body.Shape)
    dist, _pts, _info = ext_body.Shape.distToShape(int_body.Shape)
    assert common.Volume == pytest.approx(0.0, abs=1e-6)
    assert dist > 0.1


def test_m6_m30_offcenter_and_left_handed_threads(
    helix_session: tuple[BridgeDispatcher, Any, Path],
) -> None:
    bridge, document, _root = helix_session

    # M6 with pitch 1.25 mm (FDM minimum)
    m6_body = _add_shaft_body(document, "M6Body", 6.0 / 2.0 - _thread_depth_mm(1.25), 9.25)
    m6_res = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "parametric_helix_thread",
            "params": {
                "body_name": "M6Body",
                "thread_type": "external",
                "thread_size": "M6",
                "length_mm": 8.0,
                "varset_name": "M6Params",
                "plane_name": "M6Plane",
                "sketch_name": "M6Sketch",
                "feature_name": "M6Helix",
            },
        },
    )
    assert m6_res["pitch_mm"] == pytest.approx(1.25)
    assert m6_res["bop_valid"] is True
    assert len(m6_body.Shape.Solids) == 1
    assert m6_body.Shape.check(True) is None

    # M30 off-center left-handed thread
    m30_body = _add_shaft_body(
        document,
        "M30Body",
        30.0 / 2.0 - _thread_depth_mm(3.5),
        17.5,
        center=(10.0, -5.0),
    )
    m30_res = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "parametric_helix_thread",
            "params": {
                "body_name": "M30Body",
                "thread_type": "external",
                "thread_size": "M30",
                "length_mm": 14.0,
                "center": [10.0, -5.0],
                "left_handed": True,
                "varset_name": "M30Params",
                "plane_name": "M30Plane",
                "sketch_name": "M30Sketch",
                "feature_name": "M30Helix",
            },
        },
    )
    assert m30_res["pitch_mm"] == pytest.approx(3.5)
    assert m30_res["left_handed"] is True
    assert m30_res["bop_valid"] is True
    assert len(m30_body.Shape.Solids) == 1
    assert m30_body.Shape.check(True) is None


def test_seam_phase_autoshift_and_overhang_warning(
    helix_session: tuple[BridgeDispatcher, Any, Path],
) -> None:
    bridge, document, _root = helix_session
    depth_55 = _thread_depth_mm(2.0, flank_angle_deg=55.0)
    body = _add_shaft_body(document, "WarnBody", 16.0 / 2.0 - depth_55, 12.0)

    res = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "parametric_helix_thread",
            "params": {
                "body_name": "WarnBody",
                "thread_type": "external",
                "thread_size": "M16",
                "length_mm": 10.0,
                "phase_angle_deg": 0.0,
                "flank_angle_deg": 55.0,
                "varset_name": "WarnParams",
                "plane_name": "WarnPlane",
                "sketch_name": "WarnSketch",
                "feature_name": "WarnHelix",
            },
        },
    )
    assert res["seam_offset_applied"] is True
    assert res["requested_phase_deg"] == pytest.approx(0.0)
    assert res["effective_phase_deg"] == pytest.approx(15.0)
    codes = {item["code"] for item in res["warnings"]}
    assert "SEAM_PHASE_ADJUSTED" in codes
    assert "FDM_OVERHANG_WARNING" in codes
    assert body.Shape.isValid() and body.Shape.check(True) is None

    # 180 deg also triggers seam auto-shift -> 195 deg
    body2 = _add_shaft_body(
        document, "WarnBody2", 16.0 / 2.0 - _thread_depth_mm(2.0), 12.0, center=(40.0, 0.0)
    )
    res2 = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "parametric_helix_thread",
            "params": {
                "body_name": "WarnBody2",
                "thread_type": "external",
                "thread_size": "M16",
                "length_mm": 10.0,
                "center": [40.0, 0.0],
                "phase_angle_deg": 180.0,
                "varset_name": "WarnParams2",
                "plane_name": "WarnPlane2",
                "sketch_name": "WarnSketch2",
                "feature_name": "WarnHelix2",
            },
        },
    )
    assert res2["seam_offset_applied"] is True
    assert res2["effective_phase_deg"] == pytest.approx(195.0)
    assert body2.Shape.isValid() and body2.Shape.check(True) is None


def test_varset_parametric_sweep_and_atomic_undo(
    helix_session: tuple[BridgeDispatcher, Any, Path],
) -> None:
    bridge, document, _root = helix_session
    # Core radius 7.05 with root_overlap_mm=0.35 stays embedded across +/-15% pitch sweep
    body = _add_shaft_body(document, "SweepBody", 7.05, 16.0)
    initial_names = {obj.Name for obj in document.Objects}

    bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "parametric_helix_thread",
            "params": {
                "body_name": "SweepBody",
                "thread_type": "external",
                "thread_size": "M16",
                "pitch_mm": 2.0,
                "length_mm": 10.0,
                "root_overlap_mm": 0.35,
            },
        },
    )

    vs = document.HelixThreadParameters
    base_pitch = float(vs.Pitch.Value)
    base_length = float(vs.ThreadLength.Value)
    for factor in (0.85, 1.15):
        vs.Pitch = base_pitch * factor
        vs.ThreadLength = base_length * factor
        document.recompute()
        assert len(body.Shape.Solids) == 1
        assert body.Shape.isValid()
        assert body.Shape.check(True) is None

    # Restore and test single atomic Undo removes all created objects
    document.undo()
    document.recompute()
    assert {obj.Name for obj in document.Objects} == initial_names


def test_validation_guards_and_revision_mismatch(
    helix_session: tuple[BridgeDispatcher, Any, Path],
) -> None:
    bridge, document, _root = helix_session
    _add_shaft_body(document, "GuardBody", 7.0, 12.0)
    initial_names = {obj.Name for obj in document.Objects}

    with pytest.raises(WalterRpcError) as exc_pitch:
        bridge.execute(
            "run_reusable_tool",
            {
                "expected_revision": bridge.revisions.revision(document),
                "tool_id": "parametric_helix_thread",
                "params": {
                    "body_name": "GuardBody",
                    "thread_type": "external",
                    "thread_size": "M16",
                    "pitch_mm": 1.0,
                    "length_mm": 10.0,
                },
            },
        )
    assert exc_pitch.value.error_code == "INVALID_REQUEST"

    with pytest.raises(WalterRpcError) as exc_gap:
        bridge.execute(
            "run_reusable_tool",
            {
                "expected_revision": bridge.revisions.revision(document),
                "tool_id": "parametric_helix_thread",
                "params": {
                    "body_name": "GuardBody",
                    "thread_type": "external",
                    "thread_size": "M16",
                    "turn_gap_mm": 0.02,
                    "length_mm": 10.0,
                },
            },
        )
    assert exc_gap.value.error_code == "INVALID_REQUEST"

    with pytest.raises(WalterRpcError) as exc_rev:
        bridge.execute(
            "run_reusable_tool",
            {
                "expected_revision": bridge.revisions.revision(document) + 99,
                "tool_id": "parametric_helix_thread",
                "params": {
                    "body_name": "GuardBody",
                    "thread_type": "external",
                    "thread_size": "M16",
                    "length_mm": 10.0,
                },
            },
        )
    assert exc_rev.value.error_code == "REVISION_MISMATCH"
    assert {obj.Name for obj in document.Objects} == initial_names
