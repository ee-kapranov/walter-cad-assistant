from __future__ import annotations

import math
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import FreeCAD as App
import pytest

from walter_bridge.dispatcher import BridgeDispatcher
from walter_bridge.protocol import WalterRpcError
from walter_tools.loader import ToolLoader


@pytest.fixture
def boss_session() -> Iterator[tuple[BridgeDispatcher, Any, Path]]:
    source_root = Path(__file__).resolve().parents[1]
    temporary_root = Path(tempfile.mkdtemp(prefix="walter-insert-boss-"))
    shutil.copytree(source_root, temporary_root, dirs_exist_ok=True)
    name = "WalterInsertBossTest"
    if name in App.listDocuments():
        App.closeDocument(name)
    document = App.newDocument(name)
    body = document.addObject("PartDesign::Body", "Body")
    box = body.newObject("PartDesign::AdditiveBox", "BaseBox")
    box.Length = 40
    box.Width = 30
    box.Height = 5
    body.Tip = box
    datum = body.newObject("PartDesign::Plane", "TopPlateDatum")
    datum.AttachmentSupport = (document.XY_Plane, [""])
    datum.MapMode = "FlatFace"
    datum.AttachmentOffset.Base.z = 5.0
    document.recompute()

    bridge = BridgeDispatcher(App, tool_loader=ToolLoader(temporary_root))
    bridge.revisions.attach(App)
    try:
        yield bridge, document, temporary_root
    finally:
        bridge.revisions.detach(App)
        if name in App.listDocuments():
            App.closeDocument(name)
        shutil.rmtree(temporary_root)


def test_fdm_insert_boss_m3_ruthex_dfm_and_varset_sweep(
    boss_session: tuple[BridgeDispatcher, Any, Path],
) -> None:
    bridge, document, _root = boss_session
    initial_volume = document.Body.Shape.Volume
    result = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "fdm_insert_boss",
            "params": {
                "body_name": "Body",
                "support_name": "TopPlateDatum",
                "centers": [[10, 15], [30, 15]],
                "thread_size": "M3",
                "insert_standard": "ruthex",
                "boss_height_mm": 8.0,
                "min_wall_mm": 1.6,
                "lead_in_chamfer_mm": 0.4,
            },
        },
    )

    assert result["bore_diameter_mm"] == pytest.approx(4.0)
    assert result["bore_depth_mm"] == pytest.approx(6.7)
    assert result["radial_wall_mm"] == pytest.approx(1.6)
    assert result["computed_od_mm"] >= result["bore_diameter_mm"] + 2.0 * 1.6
    assert result["boss_count"] == 2
    assert result["fully_constrained"] is True
    assert result["bop_valid"] is True
    assert document.InsertBossPadSketch.FullyConstrained
    assert document.InsertBossBoreSketch.FullyConstrained
    assert document.InsertBossBore.TypeId == "PartDesign::Hole"
    assert len(document.Body.Shape.Solids) == 1
    assert document.Body.Shape.isValid()
    assert document.Body.Shape.check(True) is None

    # Verify volume increased by 2 bosses minus 2 bores (not cut the wrong way)
    expected_boss_vol = 2 * math.pi * (result["computed_od_mm"] / 2.0) ** 2 * 8.0
    expected_bore_vol = 2 * math.pi * (result["bore_diameter_mm"] / 2.0) ** 2 * 6.7
    assert document.Body.Shape.Volume > initial_volume + expected_boss_vol - expected_bore_vol - 5.0
    assert document.Body.Shape.Volume < initial_volume + expected_boss_vol - 50.0

    # Verify conical lead-in chamfer faces exist
    cone_faces = [
        face
        for face in document.Body.Shape.Faces
        if face.Surface.__class__.__name__ == "Cone"
    ]
    assert len(cone_faces) >= 2

    # Run DFM check: no thin wall violations
    dfm = bridge.execute(
        "audit_dfm",
        {"process": "fdm", "object_names": ["Body"]},
    )
    wall_violations = [
        item for item in dfm.get("violations", []) if item.get("code") == "MIN_WALL_THICKNESS"
    ]
    assert wall_violations == []

    # +/- 20% VarSet parametric sweep
    vs = document.InsertBossParameters
    base_height = float(vs.BossHeight.Value)
    base_bore = float(vs.BoreDiameter.Value)
    base_wall = float(vs.RadialWall.Value)
    base_depth = float(vs.BoreDepth.Value)
    for factor in (0.8, 1.2):
        vs.BossHeight = base_height * factor
        vs.BoreDiameter = base_bore * factor
        vs.RadialWall = base_wall * factor
        vs.BoreDepth = base_depth * factor
        document.recompute()
        for obj in document.Objects:
            assert "Error" not in obj.State, f"Error on {obj.Name} at factor={factor}"
        assert len(document.Body.Shape.Solids) == 1
        assert document.Body.Shape.isValid()
        assert document.Body.Shape.check(True) is None


@pytest.mark.parametrize(
    ("standard", "thread_size", "expected_bore"),
    [
        ("cnc_kitchen", "M4", 5.6),
        ("voron", "M3", 4.7),
        ("press_fit", "M2", 3.5),
    ],
)
def test_fdm_insert_boss_standards_and_pocket_mode(
    boss_session: tuple[BridgeDispatcher, Any, Path],
    standard: str,
    thread_size: str,
    expected_bore: float,
) -> None:
    bridge, document, _root = boss_session
    min_wall = 1.2 if thread_size in ("M2", "M2.5") else 1.6
    result = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "fdm_insert_boss",
            "params": {
                "body_name": "Body",
                "support_name": "TopPlateDatum",
                "centers": [[20, 15]],
                "thread_size": thread_size,
                "insert_standard": standard,
                "boss_height_mm": 6.0,
                "min_wall_mm": min_wall,
                "lead_in_chamfer_mm": 0.0,
            },
        },
    )

    assert result["bore_diameter_mm"] == pytest.approx(expected_bore)
    assert result["lead_in_chamfer_mm"] == pytest.approx(0.0)
    assert document.InsertBossBore.TypeId == "PartDesign::Pocket"
    assert len(document.Body.Shape.Solids) == 1
    assert document.Body.Shape.check(True) is None


def test_fdm_insert_boss_error_contracts_and_atomic_rollback(
    boss_session: tuple[BridgeDispatcher, Any, Path],
) -> None:
    bridge, document, _root = boss_session
    baseline_objects = {obj.Name for obj in document.Objects}
    baseline_rev = bridge.revisions.revision(document)

    # TNP_FACE_SUPPORT_BLOCKED on generated feature
    with pytest.raises(WalterRpcError) as tnp_exc:
        bridge.execute(
            "run_reusable_tool",
            {
                "expected_revision": baseline_rev,
                "tool_id": "fdm_insert_boss",
                "params": {
                    "body_name": "Body",
                    "support_name": "BaseBox",
                    "centers": [[20, 15]],
                    "thread_size": "M3",
                    "boss_height_mm": 6.0,
                },
            },
        )
    assert tnp_exc.value.error_code == "TNP_FACE_SUPPORT_BLOCKED"

    # INSUFFICIENT_WALL_THICKNESS for min_wall_mm < 1.6 on M3
    with pytest.raises(WalterRpcError) as wall_exc:
        bridge.execute(
            "run_reusable_tool",
            {
                "expected_revision": baseline_rev,
                "tool_id": "fdm_insert_boss",
                "params": {
                    "body_name": "Body",
                    "support_name": "TopPlateDatum",
                    "centers": [[20, 15]],
                    "thread_size": "M3",
                    "boss_height_mm": 6.0,
                    "min_wall_mm": 0.8,
                },
            },
        )
    assert wall_exc.value.error_code == "INSUFFICIENT_WALL_THICKNESS"

    # INSUFFICIENT_WALL_THICKNESS when explicit boss_od_mm is too small
    with pytest.raises(WalterRpcError) as od_exc:
        bridge.execute(
            "run_reusable_tool",
            {
                "expected_revision": baseline_rev,
                "tool_id": "fdm_insert_boss",
                "params": {
                    "body_name": "Body",
                    "support_name": "TopPlateDatum",
                    "centers": [[20, 15]],
                    "thread_size": "M3",
                    "boss_height_mm": 6.0,
                    "boss_od_mm": 6.0,
                },
            },
        )
    assert od_exc.value.error_code == "INSUFFICIENT_WALL_THICKNESS"

    # MULTI_SOLID_VIOLATION when detached far outside plate -> clean rollback
    with pytest.raises(WalterRpcError) as multi_exc:
        bridge.execute(
            "run_reusable_tool",
            {
                "expected_revision": baseline_rev,
                "tool_id": "fdm_insert_boss",
                "params": {
                    "body_name": "Body",
                    "support_name": "TopPlateDatum",
                    "centers": [[100, 100]],
                    "thread_size": "M3",
                    "boss_height_mm": 6.0,
                },
            },
        )
    assert multi_exc.value.error_code == "MULTI_SOLID_VIOLATION"
    assert {obj.Name for obj in document.Objects} == baseline_objects
    assert len(document.Body.Shape.Solids) == 1
