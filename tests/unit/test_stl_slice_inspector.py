from __future__ import annotations

import hashlib
import json
import shutil
import struct
import zipfile
from pathlib import Path
from typing import Any

import pytest

from knowledge.index import EngineeringKnowledgeIndex
from walter_bridge.analysis import inspect_stl_slices
from walter_bridge.protocol import WalterRpcError
from walter_tools.loader import ToolLoader
from walter_tools.sdk import validate_tool_source

Vec3 = tuple[float, float, float]
Tri = tuple[Vec3, Vec3, Vec3]

_ROOT = Path(__file__).resolve().parents[2]
_TOOL_PATH = _ROOT / "walter_tools" / "tools" / "analysis" / "stl_slice_inspector.py"


def _box_triangles(
    x0: float,
    y0: float,
    z0: float,
    x1: float,
    y1: float,
    z1: float,
) -> list[Tri]:
    p000 = (x0, y0, z0)
    p100 = (x1, y0, z0)
    p110 = (x1, y1, z0)
    p010 = (x0, y1, z0)
    p001 = (x0, y0, z1)
    p101 = (x1, y0, z1)
    p111 = (x1, y1, z1)
    p011 = (x0, y1, z1)
    return [
        # Bottom (-Z)
        (p000, p010, p110),
        (p000, p110, p100),
        # Top (+Z)
        (p001, p101, p111),
        (p001, p111, p011),
        # Front (-Y)
        (p000, p100, p101),
        (p000, p101, p001),
        # Back (+Y)
        (p010, p011, p111),
        (p010, p111, p110),
        # Left (-X)
        (p000, p001, p011),
        (p000, p011, p010),
        # Right (+X)
        (p100, p110, p111),
        (p100, p111, p101),
    ]


def _write_binary_stl(path: Path, triangles: list[Tri]) -> None:
    header = b"WALTER unit test STL".ljust(80, b"\x00")
    chunks = [header, struct.pack("<I", len(triangles))]
    for a, b, c in triangles:
        chunks.append(
            struct.pack(
                "<12fH",
                0.0,
                0.0,
                0.0,
                a[0],
                a[1],
                a[2],
                b[0],
                b[1],
                b[2],
                c[0],
                c[1],
                c[2],
                0,
            )
        )
    path.write_bytes(b"".join(chunks))


def _write_ascii_stl(path: Path, triangles: list[Tri]) -> None:
    lines = ["solid walter_test"]
    for a, b, c in triangles:
        lines.append("  facet normal 0 0 0")
        lines.append("    outer loop")
        for p in (a, b, c):
            lines.append(f"      vertex {p[0]} {p[1]} {p[2]}")
        lines.append("    endloop")
        lines.append("  endfacet")
    lines.append("endsolid walter_test\n")
    path.write_text("\n".join(lines), encoding="utf-8")


def _write_3mf(path: Path, triangles: list[Tri]) -> None:
    vertex_index: dict[Vec3, int] = {}
    vertices: list[Vec3] = []
    indexed_tris: list[tuple[int, int, int]] = []
    for tri in triangles:
        ids = []
        for pt in tri:
            idx = vertex_index.get(pt)
            if idx is None:
                idx = len(vertices)
                vertex_index[pt] = idx
                vertices.append(pt)
            ids.append(idx)
        indexed_tris.append((ids[0], ids[1], ids[2]))

    vertex_xml = "\n".join(
        f'          <vertex x="{x}" y="{y}" z="{z}" />' for x, y, z in vertices
    )
    tri_xml = "\n".join(
        f'          <triangle v1="{i0}" v2="{i1}" v3="{i2}" />'
        for i0, i1, i2 in indexed_tris
    )
    model_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">
  <resources>
    <object id="1" type="model">
      <mesh>
        <vertices>
{vertex_xml}
        </vertices>
        <triangles>
{tri_xml}
        </triangles>
      </mesh>
    </object>
  </resources>
  <build>
    <item objectid="1" />
  </build>
</model>
"""
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("3D/3dmodel.model", model_xml)


def _hollow_frame_triangles(
    outer_x: float,
    outer_y: float,
    wall: float,
    height: float,
) -> list[Tri]:
    """Four closed walls arranged as a hollow rectangular frame with exact wall thickness."""
    outer = _box_triangles(0.0, 0.0, 0.0, outer_x, outer_y, height)
    # Inverted inner cavity box spanning [wall, outer-wall] x [wall, outer-wall]
    inner_raw = _box_triangles(wall, wall, 0.0, outer_x - wall, outer_y - wall, height)
    inner = [(a, c, b) for a, b, c in inner_raw]
    # Keep only side faces for clean nested hollow loop in XY slices.
    outer_sides = [tri for tri in outer if not (tri[0][2] == tri[1][2] == tri[2][2])]
    inner_sides = [tri for tri in inner if not (tri[0][2] == tri[1][2] == tri[2][2])]
    return outer_sides + inner_sides


def _check_limitations(result: dict[str, Any]) -> None:
    joined = " ".join(result["limitations"]).lower()
    assert "audit_geometry" in joined
    assert "audit_dfm" in joined
    assert "slice_for_3d_printing" in joined or "slicer" in joined
    assert "capture_viewport" in joined


def test_clean_binary_ascii_stl_and_3mf(tmp_path: Path) -> None:
    tris = _box_triangles(0.0, 0.0, 0.0, 20.0, 10.0, 6.0)
    bin_stl = tmp_path / "box_bin.stl"
    asc_stl = tmp_path / "box_asc.stl"
    file_3mf = tmp_path / "box.3mf"
    _write_binary_stl(bin_stl, tris)
    _write_ascii_stl(asc_stl, tris)
    _write_3mf(file_3mf, tris)

    for mesh_path, expected_kind in (
        (bin_stl, "stl"),
        (asc_stl, "stl"),
        (file_3mf, "3mf"),
    ):
        result = inspect_stl_slices(
            None,
            {
                "file_path": str(mesh_path),
                "axis": "Z",
                "offsets_mm": [1.5, 3.0, 4.5],
                "min_wall_thickness_mm": 1.2,
            },
        )
        assert result["source"]["kind"] == expected_kind
        assert result["source"]["is_solid"] is True
        assert result["source"]["has_non_manifolds"] is False
        assert result["slice_count"] == 3
        assert result["anomalous_slice_count"] == 0
        assert result["summary"]["pass_checks"] is True
        assert result["summary"]["total_open_breaks"] == 0
        assert result["summary"]["total_non_manifold_junctions"] == 0
        assert result["summary"]["total_self_intersections"] == 0
        assert result["summary"]["global_min_wall_thickness_mm"] == pytest.approx(10.0, abs=0.05)
        assert result["rendered_pngs"] == []
        for sl in result["slices"]:
            assert sl["contour_count"] == 1
            assert sl["closed_contour_count"] == 1
            assert sl["open_contour_count"] == 0
            assert sl["bounding_box_2d_mm"]["u_span"] == pytest.approx(20.0, abs=1e-3)
            assert sl["bounding_box_2d_mm"]["v_span"] == pytest.approx(10.0, abs=1e-3)
        _check_limitations(result)


def test_hollow_frame_estimates_thin_wall_and_renders_only_anomalous_png(
    tmp_path: Path,
) -> None:
    # Solid lower plate (0..2 mm) + thin-walled hollow frame (2..8 mm, wall=0.7 mm)
    tris = _hollow_frame_triangles(outer_x=20.0, outer_y=20.0, wall=0.7, height=8.0)
    # Add a solid cube shifted to Z in [10, 16] so one slice is thick/clean and one is thin.
    solid_tris = _box_triangles(0.0, 0.0, 10.0, 20.0, 20.0, 16.0)
    stl_path = tmp_path / "thin_and_solid.stl"
    _write_binary_stl(stl_path, tris + solid_tris)
    png_dir = tmp_path / "pngs"

    result_default = inspect_stl_slices(
        None,
        {
            "file_path": str(stl_path),
            "axis": "Z",
            "offsets_mm": [4.0, 13.0],
            "min_wall_thickness_mm": 1.2,
        },
    )
    assert result_default["rendered_pngs"] == []
    assert not png_dir.exists()
    assert result_default["anomalous_slice_count"] == 1
    assert result_default["slices"][0]["contour_count"] == 2
    assert result_default["slices"][0]["min_wall_thickness_mm"] == pytest.approx(0.7, abs=0.05)
    assert result_default["slices"][1]["has_anomalies"] is False
    assert result_default["top_anomalies"][0]["code"] == "THIN_WALL_OR_BRIDGE"

    result_png = inspect_stl_slices(
        None,
        {
            "file_path": str(stl_path),
            "axis": "Z",
            "offsets_mm": [4.0, 13.0],
            "min_wall_thickness_mm": 1.2,
            "render_anomalous_png": True,
            "png_output_dir": str(png_dir),
            "png_resolution": 256,
        },
    )
    assert len(result_png["rendered_pngs"]) == 1
    png_entry = result_png["rendered_pngs"][0]
    assert png_entry["slice_index"] == 0
    assert "THIN_WALL_OR_BRIDGE" in png_entry["anomaly_codes"]
    png_file = Path(png_entry["path"])
    assert png_file.is_file()
    assert png_file.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert "base64" not in json.dumps(result_png).lower()


def test_open_non_manifold_and_self_intersection_detection(tmp_path: Path) -> None:
    # 1. Open mesh (missing +X face)
    full = _box_triangles(0.0, 0.0, 0.0, 10.0, 10.0, 10.0)
    open_tris = [tri for tri in full if not all(p[0] == 10.0 for p in tri)]
    open_stl = tmp_path / "open.stl"
    _write_binary_stl(open_stl, open_tris)
    open_res = inspect_stl_slices(
        None,
        {"file_path": str(open_stl), "axis": "Z", "offsets_mm": [5.0]},
    )
    assert open_res["source"]["is_solid"] is False
    assert open_res["summary"]["total_open_breaks"] == 2
    assert open_res["slices"][0]["open_contour_count"] == 1
    assert any(a["code"] == "OPEN_CONTOUR_BREAK" for a in open_res["top_anomalies"])

    # 2. Non-manifold mesh (box + extra vertical fin attached along X=10, Y=0 edge)
    fin = [
        ((10.0, 0.0, 0.0), (15.0, 0.0, 0.0), (15.0, 0.0, 10.0)),
        ((10.0, 0.0, 0.0), (15.0, 0.0, 10.0), (10.0, 0.0, 10.0)),
    ]
    nm_stl = tmp_path / "non_manifold.stl"
    _write_binary_stl(nm_stl, full + fin)
    nm_res = inspect_stl_slices(
        None,
        {"file_path": str(nm_stl), "axis": "Z", "offsets_mm": [5.0]},
    )
    assert nm_res["source"]["has_non_manifolds"] is True
    assert nm_res["summary"]["total_non_manifold_junctions"] >= 1
    assert any(a["code"] == "NON_MANIFOLD_JUNCTION" for a in nm_res["top_anomalies"])

    # 3. Self-intersecting overlapping boxes
    box_a = _box_triangles(0.0, 0.0, 0.0, 10.0, 10.0, 10.0)
    box_b = _box_triangles(4.0, 6.0, 0.0, 14.0, 16.0, 10.0)
    si_stl = tmp_path / "self_intersect.stl"
    _write_binary_stl(si_stl, box_a + box_b)
    si_res = inspect_stl_slices(
        None,
        {"file_path": str(si_stl), "axis": "Z", "offsets_mm": [3.7]},
    )
    assert si_res["summary"]["total_self_intersections"] == 2
    assert any(a["code"] == "SELF_INTERSECTION" for a in si_res["top_anomalies"])


def test_custom_oblique_plane_and_top_anomalies_cap(tmp_path: Path) -> None:
    tris = _box_triangles(0.0, 0.0, 0.0, 20.0, 20.0, 20.0)
    stl_path = tmp_path / "cube.stl"
    _write_binary_stl(stl_path, tris)

    result = inspect_stl_slices(
        None,
        {
            "file_path": str(stl_path),
            "plane": {"point": [10.0, 10.0, 10.0], "normal": [1.0, 1.0, 0.0]},
            "slice_count": 3,
            "top_anomalies": 2,
        },
    )
    assert result["plane"]["mode"] == "CUSTOM"
    assert result["slice_count"] == 3
    assert all(sl["closed_contour_count"] == 1 for sl in result["slices"])
    assert len(result["top_anomalies"]) <= 2


def test_validation_guards_reject_invalid_inputs(tmp_path: Path) -> None:
    stl_path = tmp_path / "cube.stl"
    _write_binary_stl(stl_path, _box_triangles(0.0, 0.0, 0.0, 10.0, 10.0, 10.0))

    with pytest.raises(WalterRpcError, match="exactly one"):
        inspect_stl_slices(None, {})
    with pytest.raises(WalterRpcError, match="exactly one"):
        inspect_stl_slices(None, {"file_path": str(stl_path), "object_name": "Body"})
    with pytest.raises(WalterRpcError, match="export_mesh_path"):
        inspect_stl_slices(None, {"file_path": str(stl_path), "export_mesh_path": "out.stl"})
    with pytest.raises(WalterRpcError, match="non-zero"):
        inspect_stl_slices(
            None,
            {"file_path": str(stl_path), "plane": {"point": [0, 0, 0], "normal": [0, 0, 0]}},
        )
    with pytest.raises(WalterRpcError, match="at most one"):
        inspect_stl_slices(
            None,
            {"file_path": str(stl_path), "step_mm": 2.0, "slice_count": 3},
        )


def test_tool_ast_gate_registry_hash_and_hot_reload(tmp_path: Path) -> None:
    source = _TOOL_PATH.read_text(encoding="utf-8")
    validate_tool_source(source, filename=str(_TOOL_PATH))

    loader = ToolLoader(_ROOT / "walter_tools")
    found = loader.search("stl_slice", category="analysis")
    assert found["count"] == 1
    entry = found["tools"][0]
    assert entry["id"] == "stl_slice_inspector"
    assert entry["source_sha256"] == hashlib.sha256(source.encode("utf-8")).hexdigest()

    stl_path = tmp_path / "box.stl"
    _write_binary_stl(stl_path, _box_triangles(0.0, 0.0, 0.0, 12.0, 12.0, 6.0))
    # Copy walter_tools into tmp_path so usage_count increment does not mutate repo registry.
    sandbox_tools = tmp_path / "walter_tools"
    shutil.copytree(_ROOT / "walter_tools", sandbox_tools)
    sandbox_loader = ToolLoader(sandbox_tools)
    result, token = sandbox_loader.run(
        document=None,
        tool_id="stl_slice_inspector",
        params={"file_path": str(stl_path), "axis": "Z", "slice_count": 2},
        freecad_version="26.3.0",
    )
    assert token.current_count == token.previous_count + 1
    assert result["slice_count"] == 2
    assert result["summary"]["pass_checks"] is True

    # Tampering with tool source without updating source_sha256 must fail hash check.
    tampered = sandbox_tools / "tools" / "analysis" / "stl_slice_inspector.py"
    tampered.write_text(source + "\n# modified\n", encoding="utf-8")
    with pytest.raises(WalterRpcError) as exc_info:
        sandbox_loader.run(
            document=None,
            tool_id="stl_slice_inspector",
            params={"file_path": str(stl_path)},
            freecad_version="26.3.0",
        )
    assert exc_info.value.error_code == "TOOL_SOURCE_MISMATCH"


def test_knowledge_card_and_fts5_fdm_rule(tmp_path: Path) -> None:
    card_path = _ROOT / "knowledge" / "fdm_stl_slice_qa.md"
    assert card_path.is_file()
    card_text = card_path.read_text(encoding="utf-8")
    assert "stl_slice_inspector" in card_text
    assert "capture_viewport" in card_text
    assert "audit_geometry" in card_text
    assert "audit_dfm" in card_text

    with EngineeringKnowledgeIndex(
        lessons_path=tmp_path / "walter-cad" / "lessons_learned.json"
    ) as index:
        results = index.search("STL 3MF slice screenshots viewport", process="fdm", limit=10)
    match = next(
        item
        for item in results
        if item["entry_id"] == "fdm-mass-slice-screenshots-instead-of-metrics"
    )
    assert match["kind"] == "anti_pattern"
    assert "stl_slice_inspector" in match["data"]["recommended_default"]
