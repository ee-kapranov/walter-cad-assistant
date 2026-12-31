from __future__ import annotations

import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import FreeCAD as App
import Mesh
import Part
import pytest

from walter_bridge.dispatcher import BridgeDispatcher
from walter_bridge.protocol import WalterRpcError
from walter_tools.loader import ToolLoader


@pytest.fixture
def slice_session() -> Iterator[tuple[BridgeDispatcher, Any, Path, Path]]:
    source_root = Path(__file__).resolve().parents[1]
    temporary_root = Path(tempfile.mkdtemp(prefix="walter-stl-slice-tool-"))
    work_dir = Path(tempfile.mkdtemp(prefix="walter-stl-slice-data-"))
    shutil.copytree(source_root, temporary_root, dirs_exist_ok=True)
    name = "WalterStlSliceToolTest"
    if name in App.listDocuments():
        App.closeDocument(name)
    document = App.newDocument(name)
    bridge = BridgeDispatcher(App, tool_loader=ToolLoader(temporary_root))
    bridge.revisions.attach(App)
    try:
        yield bridge, document, temporary_root, work_dir
    finally:
        bridge.revisions.detach(App)
        if name in App.listDocuments():
            App.closeDocument(name)
        shutil.rmtree(temporary_root, ignore_errors=True)
        shutil.rmtree(work_dir, ignore_errors=True)


def _create_hollow_enclosure_body(document: Any, *, wall: float = 0.8) -> Any:
    body = document.addObject("PartDesign::Body", "EnclosureBody")
    outer = Part.makeBox(20.0, 20.0, 10.0)
    cavity = Part.makeBox(20.0 - 2.0 * wall, 20.0 - 2.0 * wall, 12.0)
    cavity.translate(App.Vector(wall, wall, -1.0))
    hollow_shape = outer.cut(cavity)
    feat = body.newObject("PartDesign::Feature", "HollowWall")
    feat.Shape = hollow_shape
    body.Tip = feat
    document.recompute()
    return body


def test_stl_slice_inspector_headless_files_live_object_and_export(
    slice_session: tuple[BridgeDispatcher, Any, Path, Path],
) -> None:
    bridge, document, _tools_root, work_dir = slice_session
    body = _create_hollow_enclosure_body(document, wall=0.8)
    object_count_before = len(document.Objects)

    stl_path = work_dir / "enclosure.stl"
    tmf_path = work_dir / "enclosure.3mf"
    export_ref = document.addObject("Part::Feature", "ExportHelper")
    export_ref.Shape = body.Shape.copy()
    document.recompute()
    Mesh.export([export_ref], str(stl_path), tolerance=0.05)
    Mesh.export([export_ref], str(tmf_path), tolerance=0.05)
    document.removeObject(export_ref.Name)
    document.recompute()
    assert len(document.Objects) == object_count_before

    # 1. Inspect exported STL file
    rev = bridge.revisions.revision(document)
    stl_res = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": rev,
            "tool_id": "stl_slice_inspector",
            "params": {
                "file_path": str(stl_path),
                "axis": "Z",
                "offsets_mm": [5.0],
                "min_wall_thickness_mm": 1.2,
            },
        },
    )
    assert stl_res["source"]["kind"] == "stl"
    assert stl_res["source"]["is_solid"] is True
    assert stl_res["slices"][0]["contour_count"] == 2
    assert stl_res["slices"][0]["closed_contour_count"] == 2
    assert stl_res["slices"][0]["min_wall_thickness_mm"] == pytest.approx(0.8, abs=0.08)
    assert stl_res["rendered_pngs"] == []
    assert any(a["code"] == "THIN_WALL_OR_BRIDGE" for a in stl_res["top_anomalies"])
    assert len(document.Objects) == object_count_before

    # 2. Inspect exported 3MF file
    tmf_res = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "stl_slice_inspector",
            "params": {
                "file_path": str(tmf_path),
                "axis": "Z",
                "offsets_mm": [5.0],
                "min_wall_thickness_mm": 1.2,
            },
        },
    )
    assert tmf_res["source"]["kind"] == "3mf"
    assert tmf_res["source"]["is_solid"] is True
    assert tmf_res["slices"][0]["contour_count"] == 2

    # 3. Inspect live PartDesign::Body directly with PNG rendering enabled
    png_dir = work_dir / "pngs"
    live_res = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "stl_slice_inspector",
            "params": {
                "object_name": "EnclosureBody",
                "axis": "Z",
                "offsets_mm": [5.0],
                "min_wall_thickness_mm": 1.2,
                "render_anomalous_png": True,
                "png_output_dir": str(png_dir),
            },
        },
    )
    assert live_res["source"]["kind"] == "object_live"
    assert len(live_res["rendered_pngs"]) == 1
    png_path = Path(live_res["rendered_pngs"][0]["path"])
    assert png_path.is_file()
    assert png_path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(document.Objects) == object_count_before

    # 4. Inspect via object_name + export_mesh_path (round-trip temp docs, no live DAG mutation)
    auto_export_path = work_dir / "exported_roundtrip.stl"
    exp_res = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "stl_slice_inspector",
            "params": {
                "object_name": "EnclosureBody",
                "export_mesh_path": str(auto_export_path),
                "axis": "Z",
                "offsets_mm": [5.0],
                "min_wall_thickness_mm": 1.2,
            },
        },
    )
    assert auto_export_path.is_file()
    assert exp_res["source"]["kind"] == "object_exported"
    assert exp_res["source"]["exported_path"] == str(auto_export_path)
    assert len(document.Objects) == object_count_before

    # 5. Saved document propagates file_path and accepts record_verification flag
    saved_fcstd = work_dir / "saved_enclosure.FCStd"
    document.saveAs(str(saved_fcstd))
    rec_res = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "stl_slice_inspector",
            "params": {
                "object_name": "EnclosureBody",
                "axis": "Z",
                "offsets_mm": [5.0],
                "record_verification": True,
            },
        },
    )
    assert Path(rec_res["file_path"]).resolve() == saved_fcstd.resolve()
    assert "record_verification" not in rec_res
    no_rec_res = bridge.execute(
        "run_reusable_tool",
        {
            "expected_revision": bridge.revisions.revision(document),
            "tool_id": "stl_slice_inspector",
            "params": {
                "object_name": "EnclosureBody",
                "axis": "Z",
                "offsets_mm": [5.0],
                "record_verification": False,
            },
        },
    )
    assert Path(no_rec_res["file_path"]).resolve() == saved_fcstd.resolve()


def test_stl_slice_inspector_respects_revision_and_edit_mode_guards(
    slice_session: tuple[BridgeDispatcher, Any, Path, Path],
) -> None:
    bridge, document, _tools_root, _work_dir = slice_session
    _create_hollow_enclosure_body(document, wall=2.0)

    # Stale expected_revision must fail cleanly
    with pytest.raises(WalterRpcError) as rev_exc:
        bridge.execute(
            "run_reusable_tool",
            {
                "expected_revision": 99999,
                "tool_id": "stl_slice_inspector",
                "params": {"object_name": "EnclosureBody", "axis": "Z", "slice_count": 2},
            },
        )
    assert rev_exc.value.error_code == "REVISION_MISMATCH"

    # Active edit mode / modal Task Dialog must block with BUSY_IN_EDIT_MODE
    gui_app = SimpleNamespace(
        GuiUp=True,
        ActiveDocument=App.ActiveDocument,
        listDocuments=App.listDocuments,
        getDocument=App.getDocument,
        Version=App.Version,
        addDocumentObserver=App.addDocumentObserver,
        removeDocumentObserver=App.removeDocumentObserver,
    )
    fake_gui = SimpleNamespace(
        Control=SimpleNamespace(activeDialog=lambda: True),
        ActiveDocument=None,
        getDocument=lambda _name: None,
        updateGui=lambda: None,
    )
    guarded_bridge = BridgeDispatcher(
        gui_app,
        gui=fake_gui,
        tool_loader=bridge.tool_loader,
    )
    guarded_bridge.revisions.attach(gui_app)
    try:
        with pytest.raises(WalterRpcError) as edit_exc:
            guarded_bridge.execute(
                "run_reusable_tool",
                {
                    "expected_revision": guarded_bridge.revisions.revision(document),
                    "tool_id": "stl_slice_inspector",
                    "params": {"object_name": "EnclosureBody", "axis": "Z", "slice_count": 2},
                },
            )
        assert edit_exc.value.error_code == "BUSY_IN_EDIT_MODE"
    finally:
        guarded_bridge.revisions.detach(gui_app)
