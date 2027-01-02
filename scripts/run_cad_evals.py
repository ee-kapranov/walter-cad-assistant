#!/usr/bin/env python3
"""Local headless CAD benchmark runner for W.A.L.T.E.R. (BM-01..BM-08)."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_CASES_PATH = REPO_ROOT / "tests" / "benchmarks" / "cases.json"
DEFAULT_OUT_DIR = REPO_ROOT / "output" / "cad_evals"
DEFAULT_ORCA_DIR = Path.home() / "Apps" / "OrcaSlicer"
DEFAULT_FREECAD_FLATPAK_ID = "org.freecad.FreeCAD"


def load_benchmark_catalog(path: Path = DEFAULT_CASES_PATH) -> dict[str, Any]:
    """Load and lightly validate the benchmark cases catalog."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "cases" not in data:
        raise ValueError(f"Invalid benchmark catalog: {path}")
    return data


def _newest_orcaslicer_appimage(directory: Path = DEFAULT_ORCA_DIR) -> Path | None:
    if not directory.is_dir():
        return None
    candidates = [
        p for p in directory.glob("OrcaSlicer*.AppImage") if p.is_file() and os.access(p, os.X_OK)
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda p: p.name)
    return candidates[-1]


def discover_freecad_runner(requested: str = "auto") -> tuple[str, list[str]]:
    """Return ``(mode, command_prefix)`` for running headless FreeCAD Python."""
    if requested != "auto":
        return ("native", [requested, "-c"])

    env_cmd = os.environ.get("FREECADCMD")
    if env_cmd:
        return ("native", [env_cmd, "-c"])

    for binary in ("freecadcmd", "FreeCADCmd"):
        found = shutil.which(binary)
        if found:
            return ("native", [found, "-c"])

    env_appimage = os.environ.get("FREECAD_APPIMAGE") or os.environ.get("APPIMAGE")
    if env_appimage:
        return ("native", [env_appimage, "-c"])

    for binary in ("FreeCAD", "freecad"):
        found = shutil.which(binary)
        if found:
            return ("native", [found, "-c"])

    appimage_dir = Path.home() / "Apps" / "FreeCAD"
    if appimage_dir.is_dir():
        appimages = sorted(
            (
                p
                for p in appimage_dir.glob("FreeCAD*.AppImage")
                if p.is_file() and os.access(p, os.X_OK)
            ),
            key=lambda p: p.name,
        )
        if appimages:
            return ("native", [str(appimages[-1]), "-c"])

    flatpak = shutil.which("flatpak")
    flatpak_id = os.environ.get("FREECAD_FLATPAK_ID", DEFAULT_FREECAD_FLATPAK_ID)
    if flatpak:
        return (
            "flatpak",
            [flatpak, "run", "--filesystem=host", "--command=freecadcmd", flatpak_id, "-c"],
        )

    raise RuntimeError(
        "No FreeCAD headless runner found. Set FREECADCMD or FREECAD_APPIMAGE, "
        "or pass --freecad /path/to/FreeCAD."
    )


def measure_toolset_budgets(
    profiles: list[str],
    *,
    budget_limits: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Measure MCP schema sizes across requested toolset profiles without mutating server state."""
    from walter_mcp import server as server_mod
    from walter_mcp.toolsets import LOCAL, resolve_toolsets

    tools = server_mod.server._tool_manager._tools
    limits = budget_limits or {}
    local_max_tools = int(limits.get("local_max_tools", 16))
    local_max_avg = float(limits.get("local_max_avg_schema_bytes", 1900.0))

    results: dict[str, Any] = {}
    for profile in profiles:
        key = profile.strip().lower()
        if key == "default":
            names = resolve_toolsets(None)
        elif key == "all":
            names = resolve_toolsets("all")
        else:
            names = resolve_toolsets(key)

        sizes: list[int] = []
        missing: list[str] = []
        for name in sorted(names):
            tool = tools.get(name)
            if tool is None:
                missing.append(name)
                continue
            sizes.append(len(json.dumps(tool.parameters, separators=(",", ":"))))

        total = sum(sizes)
        avg = round(total / len(sizes), 1) if sizes else 0.0
        max_bytes = max(sizes) if sizes else 0
        entry: dict[str, Any] = {
            "tool_count": len(names),
            "measured_tools": len(sizes),
            "total_schema_bytes": total,
            "avg_schema_bytes": avg,
            "max_schema_bytes": max_bytes,
        }
        if missing:
            entry["missing_tools"] = missing
        results[key] = entry

    local_entry = results.get("local")
    checks = {
        "local_tool_count": len(LOCAL),
        "local_max_tools": local_max_tools,
        "local_count_ok": len(LOCAL) <= local_max_tools,
        "local_avg_schema_bytes": local_entry["avg_schema_bytes"] if local_entry else None,
        "local_max_avg_schema_bytes": local_max_avg,
        "local_avg_schema_ok": (
            local_entry["avg_schema_bytes"] <= local_max_avg if local_entry else True
        ),
    }
    return {"profiles": results, "budget_checks": checks}


def collect_token_report_kpis(
    *,
    days: int = 7,
    brain_dir: list[Path] | None = None,
) -> dict[str, Any]:
    """Collect recent Antigravity token-report KPIs via scripts.token_report."""
    from scripts.token_report import build_report, format_kpis

    runs, tools_total, _file_reads, _file_tokens = build_report(
        brain_dir=brain_dir,
        days=days,
    )
    kpis_text = format_kpis(runs, tools_total)
    kpis: dict[str, int | float] = {}
    for line in kpis_text.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        raw = v.strip()
        try:
            kpis[k.strip()] = float(raw) if "." in raw else int(raw)
        except ValueError:
            continue
    return {"available": bool(runs), "days": days, "kpis": kpis}


@dataclass
class _EvalRecorder:
    """Tracks tool-call efficiency metrics for a single benchmark case."""

    tool_calls: int = 0
    reusable_tool_calls: list[str] = field(default_factory=list)
    python_escape_count: int = 0

    def record(self, tool_name: str, *, reusable_id: str | None = None) -> None:
        self.tool_calls += 1
        if tool_name == "execute_freecad_python":
            self.python_escape_count += 1
        if reusable_id is not None:
            self.reusable_tool_calls.append(reusable_id)

    def as_dict(self) -> dict[str, Any]:
        return {
            "tool_calls": self.tool_calls,
            "reusable_tool_calls": list(self.reusable_tool_calls),
            "reusable_tool_count": len(self.reusable_tool_calls),
            "python_escape_count": self.python_escape_count,
        }


def _close_docs(app: Any, names: list[str]) -> None:
    for name in reversed(names):
        try:
            if name in app.listDocuments():
                app.closeDocument(name)
        except Exception:
            pass


def _fresh_doc(app: Any, name: str, opened: list[str]) -> Any:
    if name in app.listDocuments():
        app.closeDocument(name)
    doc = app.newDocument(name)
    opened.append(doc.Name)
    return doc


def _freecad_version(app: Any) -> str:
    raw = app.Version()
    return ".".join(str(part) for part in raw[:3])


def _tool_loader() -> Any:
    from walter_tools.loader import ToolLoader

    return ToolLoader()


def _all_sketches_dof_zero(doc: Any) -> tuple[bool, dict[str, int]]:
    dofs: dict[str, int] = {}
    ok = True
    for obj in doc.Objects:
        if obj.TypeId == "Sketcher::SketchObject":
            dof = int(obj.DoF) if hasattr(obj, "DoF") else -1
            dofs[obj.Name] = dof
            if dof != 0:
                ok = False
    return ok, dofs


def _bop_error_count(doc: Any, object_name: str) -> int:
    from walter_bridge.analysis import audit_geometry

    res = audit_geometry(doc, 0, {"object_names": [object_name]})
    summary = res.get("summary") or {}
    if "bop_error_count" in summary:
        return int(summary["bop_error_count"])
    bop = res.get("bop_check") or {}
    return int(bop.get("error_count", 0)) if isinstance(bop, dict) else 0


def _rect_sketch(
    doc: Any,
    body_name: str,
    sketch_name: str,
    support_name: str,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    rec: _EvalRecorder,
) -> str:
    from walter_bridge.modeling import add_sketch_geometry_and_constraints, create_sketch

    create_sketch(
        doc,
        {"body_name": body_name, "object_name": sketch_name, "support_name": support_name},
    )
    rec.record("create_sketch")
    items = [
        {"type": "line", "start": [x0, y0], "end": [x1, y0]},
        {"type": "line", "start": [x1, y0], "end": [x1, y1]},
        {"type": "line", "start": [x1, y1], "end": [x0, y1]},
        {"type": "line", "start": [x0, y1], "end": [x0, y0]},
    ]
    constraints = [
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
        {"type": "distance_x", "geometry": 0, "position": 1, "value": x0},
        {"type": "distance_y", "geometry": 0, "position": 1, "value": y0},
        {"type": "length", "geometry": 0, "value": x1 - x0},
        {"type": "length", "geometry": 1, "value": y1 - y0},
    ]
    add_sketch_geometry_and_constraints(
        doc,
        {"object_name": sketch_name, "geometry": items, "constraints": constraints},
    )
    rec.record("add_sketch_geometry_and_constraints")
    return sketch_name


def _circle_sketch(
    doc: Any,
    body_name: str,
    sketch_name: str,
    support_name: str,
    cx: float,
    cy: float,
    radius: float,
    rec: _EvalRecorder,
) -> str:
    from walter_bridge.modeling import add_sketch_geometry_and_constraints, create_sketch

    create_sketch(
        doc,
        {"body_name": body_name, "object_name": sketch_name, "support_name": support_name},
    )
    rec.record("create_sketch")
    add_sketch_geometry_and_constraints(
        doc,
        {
            "object_name": sketch_name,
            "geometry": [{"type": "circle", "center": [cx, cy], "radius": radius}],
            "constraints": [
                {"type": "distance_x", "geometry": 0, "position": 3, "value": cx},
                {"type": "distance_y", "geometry": 0, "position": 3, "value": cy},
                {"type": "radius", "geometry": 0, "value": radius},
            ],
        },
    )
    rec.record("add_sketch_geometry_and_constraints")
    return sketch_name


def _make_plate(
    doc: Any,
    body_name: str,
    x_len: float,
    y_len: float,
    thickness: float,
    rec: _EvalRecorder,
    *,
    centered: bool = False,
    sketch_name: str | None = None,
    pad_name: str | None = None,
) -> str:
    from walter_bridge.modeling import add_pad, create_body

    create_body(doc, {"body_name": body_name})
    rec.record("create_body")
    x0 = -x_len / 2.0 if centered else 0.0
    y0 = -y_len / 2.0 if centered else 0.0
    sk = _rect_sketch(
        doc,
        body_name,
        sketch_name or f"{body_name}Sketch",
        "XY_Plane",
        x0,
        y0,
        x0 + x_len,
        y0 + y_len,
        rec,
    )
    add_pad(
        doc,
        {
            "body_name": body_name,
            "sketch_name": sk,
            "object_name": pad_name or f"{body_name}Pad",
            "length": thickness,
        },
    )
    rec.record("add_pad")
    doc.recompute()
    return body_name


def _run_bm01(app: Any) -> dict[str, Any]:
    """BM-01: Parametric L-bracket with rib, Mirrored, MultiTransform 2D grid, tail Fillet."""
    from walter_bridge.modeling import (
        add_dressup,
        add_pad,
        add_pattern,
        add_pocket,
        create_body,
        create_varset,
        set_parameter,
    )

    rec = _EvalRecorder()
    opened: list[str] = []
    doc = _fresh_doc(app, "EvalBM01", opened)
    try:
        create_varset(
            doc,
            {
                "varset_name": "Params",
                "parameters": [
                    {"name": "Thickness", "value": 6.0, "type": "length"},
                    {"name": "HoleSpacing", "value": 16.0, "type": "length"},
                ],
            },
        )
        rec.record("create_varset")
        create_body(doc, {"body_name": "BracketBody"})
        rec.record("create_body")

        base_sk = _rect_sketch(
            doc, "BracketBody", "BaseSketch", "XY_Plane", -30.0, -25.0, 30.0, 25.0, rec
        )
        add_pad(
            doc,
            {
                "body_name": "BracketBody",
                "sketch_name": base_sk,
                "object_name": "BasePad",
                "length": 6.0,
                "length_expression": "Params.Thickness",
            },
        )
        rec.record("add_pad")

        flange_sk = _rect_sketch(
            doc, "BracketBody", "FlangeSketch", "XZ_Plane", -30.0, 0.0, 30.0, 35.0, rec
        )
        add_pad(
            doc,
            {
                "body_name": "BracketBody",
                "sketch_name": flange_sk,
                "object_name": "FlangePad",
                "length": 6.0,
                "length_expression": "Params.Thickness",
            },
        )
        rec.record("add_pad")

        rib_sk = _rect_sketch(
            doc, "BracketBody", "RibSketch", "XY_Plane", 12.0, -20.0, 18.0, 0.0, rec
        )
        add_pad(
            doc,
            {
                "body_name": "BracketBody",
                "sketch_name": rib_sk,
                "object_name": "RibPad",
                "length": 20.0,
            },
        )
        rec.record("add_pad")

        add_pattern(
            doc,
            {
                "body_name": "BracketBody",
                "object_name": "MirroredRib",
                "pattern_type": "mirrored",
                "original_name": "RibPad",
                "mirror_plane_name": "YZ_Plane",
            },
        )
        rec.record("add_pattern")

        hole_sk = _circle_sketch(
            doc, "BracketBody", "HoleSketch", "XY_Plane", -18.0, -18.0, 2.5, rec
        )
        add_pocket(
            doc,
            {
                "body_name": "BracketBody",
                "sketch_name": hole_sk,
                "object_name": "HolePocket",
                "length": 10.0,
                "reversed": True,
            },
        )
        rec.record("add_pocket")

        add_pattern(
            doc,
            {
                "body_name": "BracketBody",
                "object_name": "HoleGrid",
                "pattern_type": "linear",
                "original_name": "HolePocket",
                "axis_name": "X_Axis",
                "length": 16.0,
                "length_expression": "Params.HoleSpacing",
                "occurrences": 2,
                "secondary_pattern": {
                    "pattern_type": "linear",
                    "axis_name": "Y_Axis",
                    "length": 14.0,
                    "occurrences": 2,
                },
            },
        )
        rec.record("add_pattern")
        doc.recompute()

        body = doc.getObject("BracketBody")
        # Pick a vertical outer corner edge for a safe tail fillet.
        edge_name = None
        for idx, edge in enumerate(body.Shape.Edges, start=1):
            bb = edge.BoundBox
            if (
                abs(bb.XLength) < 1e-4
                and abs(bb.YLength) < 1e-4
                and bb.ZLength > 4.0
                and abs(bb.XMin - 30.0) < 0.1
                and abs(bb.YMin + 25.0) < 0.1
            ):
                edge_name = f"Edge{idx}"
                break
        if edge_name is None:
            raise AssertionError("Could not locate outer corner edge for tail fillet")

        add_dressup(
            doc,
            {
                "body_name": "BracketBody",
                "base_name": body.Tip.Name,
                "dressup_type": "fillet",
                "object_name": "TailFillet",
                "sub_elements": [edge_name],
                "size": 2.0,
            },
        )
        rec.record("add_dressup")
        doc.recompute()

        dof_ok, dofs = _all_sketches_dof_zero(doc)
        bop_errors = _bop_error_count(doc, "BracketBody")

        # ±25% VarSet sweep (Thickness 6.0 -> 4.5 -> 7.5 -> 6.0)
        sweep_errors = 0
        for val in (4.5, 7.5, 6.0):
            set_parameter(
                doc,
                {"container_name": "Params", "parameter_name": "Thickness", "value": val},
            )
            rec.record("set_parameter")
            doc.recompute()
            if any("Error" in getattr(o, "State", []) for o in doc.Objects):
                sweep_errors += 1
            if _bop_error_count(doc, "BracketBody") != 0:
                sweep_errors += 1

        # Verify atomic undo/abort on a deliberate transaction rollback
        doc.UndoMode = 1
        before_count = len(doc.Objects)
        doc.openTransaction("WALTER: eval_rollback_test")
        try:
            doc.addObject("App::FeaturePython", "TempRollbackMarker")
            doc.recompute()
        finally:
            doc.abortTransaction()
        doc.recompute()
        undo_clean = (
            len(doc.Objects) == before_count
            and doc.getObject("TempRollbackMarker") is None
        )

        passed = (
            dof_ok
            and bop_errors == 0
            and sweep_errors == 0
            and undo_clean
            and len(body.Shape.Solids) == 1
        )
        return {
            "passed": passed,
            "metrics": {
                "all_sketches_dof_zero": dof_ok,
                "sketch_dofs": dofs,
                "bop_errors": bop_errors,
                "sweep_errors": sweep_errors,
                "undo_clean": undo_clean,
                "solid_count": len(body.Shape.Solids),
            },
            "efficiency": rec.as_dict(),
        }
    finally:
        _close_docs(app, opened)


def _run_bm02(app: Any) -> dict[str, Any]:
    """BM-02: Mounting plate with 4 conical countersunk M4 holes on DatumPlane."""
    import math

    from walter_bridge.inspector_subelements import query_sub_elements
    from walter_bridge.modeling import add_countersunk_hole_pattern, add_datum_plane

    rec = _EvalRecorder()
    opened: list[str] = []
    doc = _fresh_doc(app, "EvalBM02", opened)
    try:
        _make_plate(doc, "PlateBody", 80.0, 60.0, 10.0, rec, centered=True)
        add_datum_plane(
            doc,
            {
                "body_name": "PlateBody",
                "object_name": "TopDatum",
                "support_name": "XY_Plane",
                "offset_z": 10.0,
            },
        )
        rec.record("add_datum_plane")

        add_countersunk_hole_pattern(
            doc,
            {
                "body_name": "PlateBody",
                "support_name": "TopDatum",
                "centers": [[-25.0, -18.0], [25.0, -18.0], [25.0, 18.0], [-25.0, 18.0]],
                "hole_diameter": 4.5,
                "hole_depth": 10.0,
                "countersink_diameter": 9.0,
                "hole_cut_type": "countersink",
                "countersink_angle_deg": 90.0,
                "through_all": True,
            },
        )
        rec.record("add_countersunk_hole_pattern")
        doc.recompute()

        sub = query_sub_elements(
            app,
            0,
            object_name="PlateBody",
            sub_element_types=["face"],
            coordinate_space="world",
            limit=200,
        )
        rec.record("query_sub_elements")

        body = doc.getObject("PlateBody")
        cones = []
        for face in body.Shape.Faces:
            surf = face.Surface
            if surf.__class__.__name__ == "Cone":
                half_deg = abs(math.degrees(float(surf.SemiAngle)))
                cones.append(round(half_deg, 3))

        cone_angles_ok = len(cones) == 4 and all(abs(a - 45.0) <= 0.5 for a in cones)
        dof_ok, _ = _all_sketches_dof_zero(doc)
        bop_errors = _bop_error_count(doc, "PlateBody")
        passed = (
            cone_angles_ok
            and dof_ok
            and bop_errors == 0
            and len(sub.get("sub_elements", [])) > 0
        )
        return {
            "passed": passed,
            "metrics": {
                "cone_count": len(cones),
                "cone_half_angles_deg": cones,
                "all_sketches_dof_zero": dof_ok,
                "bop_errors": bop_errors,
            },
            "efficiency": rec.as_dict(),
        }
    finally:
        _close_docs(app, opened)


def _run_bm03(app: Any) -> dict[str, Any]:
    """BM-03: PCB base with 4 Ruthex M3 insert bosses + captive nut pocket + DFM + slices."""
    from walter_bridge.dfm import audit_dfm
    from walter_bridge.mesh_slices import inspect_stl_slices

    rec = _EvalRecorder()
    opened: list[str] = []
    doc = _fresh_doc(app, "EvalBM03", opened)
    loader = _tool_loader()
    fc_ver = _freecad_version(app)
    try:
        _make_plate(doc, "EnclosureBase", 80.0, 60.0, 6.0, rec, centered=True)
        boss_res, _ = loader.run(
            document=doc,
            tool_id="fdm_insert_boss",
            params={
                "body_name": "EnclosureBase",
                "support_name": "XY_Plane",
                "centers": [[-28.0, -20.0], [28.0, -20.0], [28.0, 20.0], [-28.0, 20.0]],
                "thread_size": "M3",
                "insert_standard": "ruthex",
                "boss_height_mm": 8.0,
                "min_wall_mm": 1.6,
            },
            freecad_version=fc_ver,
        )
        rec.record("run_reusable_tool", reusable_id="fdm_insert_boss")

        nut_res, _ = loader.run(
            document=doc,
            tool_id="captive_nut_pocket",
            params={
                "body_name": "EnclosureBase",
                "support_name": "XY_Plane",
                "center": [0.0, 0.0],
                "thread_size": "M3",
                "nut_type": "hex_din934",
                "sacrificial_bridge_mm": 0.2,
            },
            freecad_version=fc_ver,
        )
        rec.record("run_reusable_tool", reusable_id="captive_nut_pocket")
        doc.recompute()

        dfm = audit_dfm(None, doc, 0, {"object_names": ["EnclosureBase"], "process": "fdm"})
        rec.record("audit_dfm")
        critical = [
            v
            for v in dfm.get("violations", [])
            if str(v.get("severity", "")).lower() in {"critical", "error"}
        ]
        slices = inspect_stl_slices(
            doc,
            {
                "object_name": "EnclosureBase",
                "axis": "Z",
                "slice_count": 10,
                "min_wall_thickness_mm": 0.8,
            },
        )
        rec.record("run_reusable_tool", reusable_id="stl_slice_inspector")

        bop_errors = _bop_error_count(doc, "EnclosureBase")
        radial_wall = float(boss_res.get("radial_wall_mm", 0.0))
        slice_pass = bool((slices.get("summary") or {}).get("pass_checks", False))
        passed = (
            radial_wall >= 1.6
            and len(critical) == 0
            and bop_errors == 0
            and slice_pass
        )
        return {
            "passed": passed,
            "metrics": {
                "radial_wall_mm": round(radial_wall, 3),
                "sacrificial_bridge_mm": nut_res.get("sacrificial_bridge_mm"),
                "critical_dfm_violations": len(critical),
                "bop_errors": bop_errors,
                "stl_slice_pass": slice_pass,
            },
            "efficiency": rec.as_dict(),
        }
    finally:
        _close_docs(app, opened)


def _run_bm04(app: Any) -> dict[str, Any]:
    """BM-04: External + internal printed M20x2.5 helix threads with clearance check."""
    import math

    from walter_bridge.mesh_slices import inspect_stl_slices
    from walter_bridge.modeling import add_pad, create_body

    rec = _EvalRecorder()
    opened: list[str] = []
    doc = _fresh_doc(app, "EvalBM04", opened)
    loader = _tool_loader()
    fc_ver = _freecad_version(app)
    try:
        pitch = 2.5
        length = 12.0
        clearance = 0.25
        depth = ((pitch - 0.06) / 2.0 - 0.4 / 2.0) * math.tan(math.radians(45.0))
        r_minor_ext = 20.0 / 2.0 - depth
        r_minor_int = 20.0 / 2.0 - depth + clearance
        height = length + pitch

        create_body(doc, {"body_name": "StudBody"})
        rec.record("create_body")
        stud_sk = _circle_sketch(
            doc, "StudBody", "StudSketch", "XY_Plane", 0.0, 0.0, r_minor_ext, rec
        )
        add_pad(
            doc,
            {
                "body_name": "StudBody",
                "sketch_name": stud_sk,
                "object_name": "StudPad",
                "length": height,
            },
        )
        rec.record("add_pad")

        import Part

        create_body(doc, {"body_name": "CollarBody"})
        rec.record("create_body")
        collar_body = doc.getObject("CollarBody")
        collar_sk = collar_body.newObject("Sketcher::SketchObject", "CollarBaseSk")
        collar_sk.AttachmentSupport = [(doc.XY_Plane, "")]
        collar_sk.MapMode = "FlatFace"
        collar_sk.addGeometry(
            Part.Circle(app.Vector(0.0, 0.0, 0.0), app.Vector(0.0, 0.0, 1.0), 15.0),
            False,
        )
        collar_sk.addGeometry(
            Part.Circle(app.Vector(0.0, 0.0, 0.0), app.Vector(0.0, 0.0, 1.0), r_minor_int),
            False,
        )
        collar_pad = collar_body.newObject("PartDesign::Pad", "CollarPad")
        collar_pad.Profile = collar_sk
        collar_pad.Length = height
        collar_body.Tip = collar_pad
        collar_sk.Visibility = False
        rec.record("add_pad")
        doc.recompute()

        ext_res, _ = loader.run(
            document=doc,
            tool_id="parametric_helix_thread",
            params={
                "body_name": "StudBody",
                "thread_type": "external",
                "nominal_diameter_mm": 20.0,
                "pitch_mm": pitch,
                "length_mm": length,
                "clearance_mm": clearance,
                "z_start_mm": 0.0,
                "varset_name": "StudThreadParams",
                "plane_name": "StudThreadPlane",
                "sketch_name": "StudThreadSketch",
                "feature_name": "StudThread",
            },
            freecad_version=fc_ver,
        )
        rec.record("run_reusable_tool", reusable_id="parametric_helix_thread")

        int_res, _ = loader.run(
            document=doc,
            tool_id="parametric_helix_thread",
            params={
                "body_name": "CollarBody",
                "thread_type": "internal",
                "nominal_diameter_mm": 20.0,
                "pitch_mm": pitch,
                "length_mm": length,
                "clearance_mm": clearance,
                "z_start_mm": 0.0,
                "varset_name": "CollarThreadParams",
                "plane_name": "CollarThreadPlane",
                "sketch_name": "CollarThreadSketch",
                "feature_name": "CollarThread",
            },
            freecad_version=fc_ver,
        )
        rec.record("run_reusable_tool", reusable_id="parametric_helix_thread")
        doc.recompute()

        stud = doc.getObject("StudBody")
        collar = doc.getObject("CollarBody")
        common = stud.Shape.common(collar.Shape)
        interference_mm3 = float(common.Volume)

        bop_stud = _bop_error_count(doc, "StudBody")
        bop_collar = _bop_error_count(doc, "CollarBody")

        slices_stud = inspect_stl_slices(
            doc,
            {
                "object_name": "StudBody",
                "axis": "Z",
                "slice_count": 12,
                "min_wall_thickness_mm": 0.8,
            },
        )
        rec.record("run_reusable_tool", reusable_id="stl_slice_inspector")
        s_sum = slices_stud.get("summary") or {}
        open_breaks = int(s_sum.get("total_open_breaks", 0))
        self_int = int(s_sum.get("total_self_intersections", 0))

        passed = (
            bop_stud == 0
            and bop_collar == 0
            and interference_mm3 <= 0.0
            and open_breaks == 0
            and self_int == 0
            and bool(ext_res.get("bop_valid", True))
            and bool(int_res.get("bop_valid", True))
        )
        return {
            "passed": passed,
            "metrics": {
                "bop_errors_stud": bop_stud,
                "bop_errors_collar": bop_collar,
                "interference_mm3": round(interference_mm3, 6),
                "open_breaks": open_breaks,
                "self_intersections": self_int,
            },
            "efficiency": rec.as_dict(),
        }
    finally:
        _close_docs(app, opened)


def _run_bm05(app: Any) -> dict[str, Any]:
    """BM-05: Thin-walled lofted duct, 3MF round-trip, Z + oblique slices, OrcaSlicer check."""
    from walter_bridge.exporter import export_manufacturing
    from walter_bridge.mesh_slices import inspect_stl_slices
    from walter_bridge.modeling import add_datum_plane, add_loft, add_pocket, create_body
    from walter_bridge.slicer import slice_for_3d_printing

    rec = _EvalRecorder()
    opened: list[str] = []
    doc = _fresh_doc(app, "EvalBM05", opened)
    try:
        create_body(doc, {"body_name": "DuctBody"})
        rec.record("create_body")
        add_datum_plane(
            doc,
            {
                "body_name": "DuctBody",
                "object_name": "TopPlane",
                "support_name": "XY_Plane",
                "offset_z": 40.0,
            },
        )
        rec.record("add_datum_plane")
        s1 = _rect_sketch(doc, "DuctBody", "OuterBottom", "XY_Plane", -20.0, -20.0, 20.0, 20.0, rec)
        s2 = _rect_sketch(doc, "DuctBody", "OuterTop", "TopPlane", -15.0, -15.0, 15.0, 15.0, rec)
        add_loft(
            doc,
            {
                "body_name": "DuctBody",
                "profile_sketch_name": s1,
                "section_sketch_names": [s2],
                "object_name": "DuctOuter",
                "ruled": True,
            },
        )
        rec.record("add_loft")

        bore_sk = _rect_sketch(
            doc, "DuctBody", "InnerBore", "XY_Plane", -12.0, -12.0, 12.0, 12.0, rec
        )
        add_pocket(
            doc,
            {
                "body_name": "DuctBody",
                "sketch_name": bore_sk,
                "object_name": "DuctBore",
                "length": 45.0,
                "reversed": True,
            },
        )
        rec.record("add_pocket")
        doc.recompute()

        with tempfile.TemporaryDirectory(prefix="walter_bm05_") as tmp_dir:
            out_3mf = Path(tmp_dir) / "duct.3mf"
            exp = export_manufacturing(
                app,
                doc,
                0,
                {
                    "object_names": ["DuctBody"],
                    "format": "3mf",
                    "output_path": str(out_3mf),
                    "overwrite": True,
                    "tolerance_mm": 0.01,
                },
            )
            rec.record("export_manufacturing")
            rt = exp.get("round_trip") or {}
            delta_dict = rt.get("bounding_box_delta_mm") or {}
            max_delta = max((abs(float(v)) for v in delta_dict.values()), default=0.0)

            z_slices = inspect_stl_slices(
                doc,
                {
                    "file_path": str(out_3mf),
                    "axis": "Z",
                    "slice_count": 25,
                    "min_wall_thickness_mm": 1.2,
                },
            )
            rec.record("run_reusable_tool", reusable_id="stl_slice_inspector")
            oblique = inspect_stl_slices(
                doc,
                {
                    "file_path": str(out_3mf),
                    "plane": {"point": [0.0, 0.0, 20.0], "normal": [0.3, 0.0, 1.0]},
                    "offsets_mm": [0.0],
                    "min_wall_thickness_mm": 1.2,
                },
            )
            rec.record("run_reusable_tool", reusable_id="stl_slice_inspector")

            orca_bin = _newest_orcaslicer_appimage()
            orca_ok = True
            orca_available = orca_bin is not None
            orca_exit_code: int | None = None
            if orca_bin is not None:
                slice_res = slice_for_3d_printing(
                    app,
                    doc,
                    0,
                    {
                        "object_names": ["DuctBody"],
                        "orca_slicer_binary": str(orca_bin),
                        "output_3mf": str(Path(tmp_dir) / "sliced.3mf"),
                    },
                )
                rec.record("slice_for_3d_printing")
                orca_exit_code = int(slice_res.get("exit_code", 0))
                orca_ok = bool(slice_res.get("ok", orca_exit_code == 0))

        z_sum = z_slices.get("summary") or {}
        ob_sum = oblique.get("summary") or {}
        global_min_wall = z_sum.get("global_min_wall_thickness_mm")
        z_pass = bool(z_sum.get("pass_checks", False))
        ob_pass = bool(ob_sum.get("pass_checks", False))
        wall_ok = global_min_wall is None or float(global_min_wall) >= 1.2
        passed = max_delta <= 0.01 and z_pass and ob_pass and wall_ok and orca_ok
        return {
            "passed": passed,
            "metrics": {
                "round_trip_max_delta_mm": round(max_delta, 5),
                "global_min_wall_mm": global_min_wall,
                "z_slice_pass": z_pass,
                "oblique_slice_pass": ob_pass,
                "orca_slicer_available": orca_available,
                "orca_slicer_exit_code": orca_exit_code,
            },
            "efficiency": rec.as_dict(),
        }
    finally:
        _close_docs(app, opened)


def _run_bm06(app: Any) -> dict[str, Any]:
    """BM-06: Enclosure lip-and-groove + cantilever snap-fit + audit_geometry(measure_pairs)."""
    from walter_bridge.analysis import audit_geometry

    rec = _EvalRecorder()
    opened: list[str] = []
    doc = _fresh_doc(app, "EvalBM06", opened)
    loader = _tool_loader()
    fc_ver = _freecad_version(app)
    try:
        _make_plate(doc, "BaseBody", 60.0, 40.0, 6.0, rec, centered=True)
        from walter_bridge.modeling import add_datum_plane, add_pad, create_body

        create_body(doc, {"body_name": "LidBody"})
        rec.record("create_body")
        add_datum_plane(
            doc,
            {
                "body_name": "LidBody",
                "object_name": "LidDatum",
                "support_name": "XY_Plane",
                "offset_z": 6.0,
            },
        )
        rec.record("add_datum_plane")
        lid_sk = _rect_sketch(
            doc, "LidBody", "LidSketch", "LidDatum", -30.0, -20.0, 30.0, 20.0, rec
        )
        add_pad(
            doc,
            {
                "body_name": "LidBody",
                "sketch_name": lid_sk,
                "object_name": "LidPad",
                "length": 6.0,
            },
        )
        rec.record("add_pad")
        doc.recompute()

        loader.run(
            document=doc,
            tool_id="enclosure_lip_and_groove",
            params={
                "lip_body_name": "BaseBody",
                "groove_body_name": "LidBody",
                "position": [-20.0, -10.0, 6.0],
                "length": 40.0,
                "width": 20.0,
                "height": 2.0,
                "clearance": 0.2,
            },
            freecad_version=fc_ver,
        )
        rec.record("run_reusable_tool", reusable_id="enclosure_lip_and_groove")

        loader.run(
            document=doc,
            tool_id="cantilever_snap_fit",
            params={
                "body_name": "BaseBody",
                "origin": [30.0, -4.0, 4.4],
                "beam_length": 10.0,
                "width": 8.0,
                "beam_thickness": 1.6,
                "hook_depth": 2.0,
                "hook_height": 1.2,
                "root_overlap": 1.0,
            },
            freecad_version=fc_ver,
        )
        rec.record("run_reusable_tool", reusable_id="cantilever_snap_fit")
        doc.recompute()

        audit = audit_geometry(
            doc,
            0,
            {
                "object_names": ["BaseBody", "LidBody"],
                "measure_pairs": [
                    {
                        "first": {"object_name": "BaseBody"},
                        "second": {"object_name": "LidBody"},
                    }
                ],
            },
        )
        rec.record("audit_geometry")
        # Measure the exact lip-top to groove-bottom Z clearance on created features.
        lip = doc.getObject("EnclosureLip")
        groove = doc.getObject("EnclosureGroove")
        lip_top = lip.Placement.Base.z + float(lip.Height)
        groove_top = (
            doc.getObject("LidBody").Placement.Base.z
            + groove.Placement.Base.z
            + float(groove.Height)
        )
        clearance_mm = abs(groove_top - lip_top)
        common = doc.getObject("BaseBody").Shape.common(doc.getObject("LidBody").Shape)
        interference_mm3 = float(common.Volume)

        passed = (
            abs(clearance_mm - 0.2) <= 0.02
            and interference_mm3 <= 0.0
            and rec.python_escape_count == 0
            and len(audit.get("distance_measurements", [])) == 1
        )
        return {
            "passed": passed,
            "metrics": {
                "measured_clearance_mm": round(clearance_mm, 4),
                "interference_mm3": round(interference_mm3, 6),
                "distance_measurements": len(audit.get("distance_measurements", [])),
            },
            "efficiency": rec.as_dict(),
        }
    finally:
        _close_docs(app, opened)


def _run_bm07(app: Any) -> dict[str, Any]:
    """BM-07: 3-file skeleton assembly (00_master -> 01_parts -> 03_assembly) + audit."""
    import JointObject

    from walter_bridge.modeling import create_varset
    from walter_bridge.workbenches import (
        add_assembly_component,
        add_assembly_joint,
        create_assembly,
    )
    from walter_mcp.verification_log import VerificationLogStore

    rec = _EvalRecorder()
    opened: list[str] = []
    loader = _tool_loader()
    fc_ver = _freecad_version(app)
    try:
        with tempfile.TemporaryDirectory(prefix="walter_bm07_") as tmp_dir:
            root = Path(tmp_dir)
            parts_dir = root / "01_parts"
            asm_dir = root / "03_assemblies"
            parts_dir.mkdir(parents=True)
            asm_dir.mkdir(parents=True)

            master = _fresh_doc(app, "EvalBM07Master", opened)
            create_varset(
                master,
                {
                    "varset_name": "MasterParams",
                    "parameters": [{"name": "BlockSize", "value": 20.0, "type": "length"}],
                },
            )
            rec.record("create_varset")
            master.recompute()
            master.saveAs(str(root / "00_master.FCStd"))

            part_a = _fresh_doc(app, "EvalBM07PartA", opened)
            _make_plate(part_a, "PartABody", 20.0, 20.0, 10.0, rec)
            part_a.saveAs(str(parts_dir / "part_a.FCStd"))

            part_b = _fresh_doc(app, "EvalBM07PartB", opened)
            _make_plate(part_b, "PartBBody", 20.0, 20.0, 10.0, rec)
            part_b.saveAs(str(parts_dir / "part_b.FCStd"))

            asm = _fresh_doc(app, "EvalBM07Assembly", opened)
            create_assembly(asm, {"object_name": "Assembly"})
            rec.record("create_assembly")
            asm.saveAs(str(asm_dir / "03_assembly.FCStd"))
            add_assembly_component(
                asm,
                {
                    "assembly_name": "Assembly",
                    "source_doc_name": part_a.Name,
                    "component_name": "PartABody",
                    "object_name": "PartALink",
                },
                app=app,
            )
            rec.record("add_assembly_component")
            add_assembly_component(
                asm,
                {
                    "assembly_name": "Assembly",
                    "source_doc_name": part_b.Name,
                    "component_name": "PartBBody",
                    "object_name": "PartBLink",
                },
                app=app,
            )
            rec.record("add_assembly_component")

            grounded = asm.Joints.newObject("App::FeaturePython", "GroundedA")
            JointObject.GroundedJoint(grounded, asm.PartALink)
            asm.PartBLink.Placement = app.Placement(app.Vector(25.0, 0.0, 0.0), app.Rotation())
            asm.recompute()

            add_assembly_joint(
                asm,
                {
                    "assembly_name": "Assembly",
                    "object_name": "FixedAB",
                    "joint_type": "Fixed",
                    "references": [
                        {"object_name": "PartALink", "sub_element": "Vertex1"},
                        {"object_name": "PartBLink", "sub_element": "Vertex1"},
                    ],
                    "solve_assembly": True,
                },
            )
            rec.record("add_assembly_joint")
            asm.saveAs(str(asm_dir / "03_assembly.FCStd"))

            audit_res, _ = loader.run(
                document=asm,
                tool_id="assembly_skeleton_audit",
                params={"assembly_name": "Assembly", "require_skeleton_layout": True},
                freecad_version=fc_ver,
            )
            rec.record("run_reusable_tool", reusable_id="assembly_skeleton_audit")

            store = VerificationLogStore(root)
            store.append(
                part_ref="Assembly",
                check_type="geometry",
                status="pass" if audit_res.get("pass_checks", True) else "fail",
                summary="BM-07 skeleton assembly audit completed",
                source="assembly_skeleton_audit",
                metrics={"broken_links": len(audit_res.get("broken_links", []))},
            )
            ver_md_exists = store.markdown_path.is_file()

        broken_links = len(audit_res.get("broken_links", []))
        c_summary = audit_res.get("clearance_summary") or {}
        interference_count = int(c_summary.get("interference_count", 0))
        passed = broken_links == 0 and interference_count == 0 and ver_md_exists
        return {
            "passed": passed,
            "metrics": {
                "broken_links": broken_links,
                "interference_count": interference_count,
                "verification_md_written": ver_md_exists,
            },
            "efficiency": rec.as_dict(),
        }
    finally:
        _close_docs(app, opened)


class _HeadlessFakeView:
    """Minimal recording view object for headless BM-08 capture_viewport verification."""

    def __init__(self) -> None:
        self.active_clip = False
        self.clip_calls: list[int] = []
        self.animation_enabled = True
        self.camera_type = "Perspective"
        self.camera = SimpleNamespace(
            isOfType=lambda _t: False,
            position=SimpleNamespace(getValue=lambda: (0.0, 0.0, 100.0), setValue=lambda *_v: None),
            height=SimpleNamespace(setValue=lambda _v: None),
            touch=lambda: None,
        )

    def setCameraType(self, value: str) -> None:
        self.camera_type = value

    def getCameraNode(self) -> Any:
        return self.camera

    def hasClippingPlane(self) -> bool:
        return self.active_clip

    def toggleClippingPlane(
        self,
        toggle: int,
        before_editing: bool,
        no_manip: bool,
        placement: Any = None,
    ) -> None:
        del before_editing, no_manip, placement
        self.clip_calls.append(toggle)
        self.active_clip = bool(toggle)

    def isAnimationEnabled(self) -> bool:
        return self.animation_enabled

    def stopAnimating(self) -> None:
        return None

    def setAnimationEnabled(self, enabled: bool) -> None:
        self.animation_enabled = enabled

    def redraw(self) -> None:
        return None

    def viewAxonometric(self) -> None:
        return None

    def viewFront(self) -> None:
        return None

    def viewTop(self) -> None:
        return None

    def viewRight(self) -> None:
        return None

    def fitAll(self) -> None:
        return None

    def saveImage(self, path: str, width: int, height: int, background: str) -> None:
        del width, height, background
        Path(path).write_bytes(b"\x89PNG\r\n\x1a\n")


def _run_bm08(app: Any) -> dict[str, Any]:
    """BM-08: Assembly component replace v1->v2 with strict_joints + QA section preset."""
    import JointObject

    from walter_bridge.viewport import capture_viewport
    from walter_bridge.workbenches import (
        add_assembly_component,
        add_assembly_joint,
        create_assembly,
    )

    rec = _EvalRecorder()
    opened: list[str] = []
    doc = _fresh_doc(app, "EvalBM08", opened)
    try:
        _make_plate(doc, "BasePart", 30.0, 30.0, 8.0, rec)
        _make_plate(doc, "PartV1", 20.0, 20.0, 8.0, rec)
        _make_plate(doc, "PartV2", 20.0, 20.0, 12.0, rec)
        create_assembly(doc, {"object_name": "Assembly"})
        rec.record("create_assembly")
        add_assembly_component(
            doc,
            {"assembly_name": "Assembly", "component_name": "BasePart", "object_name": "BaseLink"},
        )
        rec.record("add_assembly_component")
        add_assembly_component(
            doc,
            {"assembly_name": "Assembly", "component_name": "PartV1", "object_name": "SwapLink"},
        )
        rec.record("add_assembly_component")
        grounded = doc.Joints.newObject("App::FeaturePython", "GroundedBase")
        JointObject.GroundedJoint(grounded, doc.BaseLink)
        doc.SwapLink.Placement = app.Placement(app.Vector(30.0, 0.0, 0.0), app.Rotation())
        doc.recompute()

        add_assembly_joint(
            doc,
            {
                "assembly_name": "Assembly",
                "object_name": "FixedSwap",
                "joint_type": "Fixed",
                "references": [
                    {"object_name": "BaseLink", "sub_element": "Vertex1"},
                    {"object_name": "SwapLink", "sub_element": "Vertex1"},
                ],
                "solve_assembly": True,
            },
        )
        rec.record("add_assembly_joint")

        rep = add_assembly_component(
            doc,
            {
                "assembly_name": "Assembly",
                "component_name": "PartV2",
                "replace_link_name": "SwapLink",
                "strict_joints": True,
            },
        )
        rec.record("add_assembly_component")
        replaced_ok = (
            doc.SwapLink.LinkedObject.Name == "PartV2"
            and bool(rep.get("replaced", True))
        )

        import walter_bridge.viewport as viewport_mod

        fake_view = _HeadlessFakeView()
        fake_gui_doc = SimpleNamespace(
            Document=doc,
            ActiveView=fake_view,
            getObject=lambda _name: None,
        )
        fake_gui = SimpleNamespace(
            ActiveDocument=fake_gui_doc,
            getDocument=lambda _name: fake_gui_doc,
            activeDocument=lambda: fake_gui_doc,
            setActiveDocument=lambda _name: None,
        )
        orig_snap = viewport_mod._snapshot_camera
        orig_rest = viewport_mod._restore_camera
        restored_states: list[dict[str, Any]] = []
        viewport_mod._snapshot_camera = lambda _v: {"camera": "original"}
        viewport_mod._restore_camera = lambda _v, st: restored_states.append(st)
        try:
            with tempfile.TemporaryDirectory(prefix="walter_bm08_") as tmp_dir:
                cap = capture_viewport(
                    fake_gui,
                    doc_name=doc.Name,
                    preset="qa_assembly_section",
                    output_dir=tmp_dir,
                    overwrite=True,
                )
                rec.record("capture_viewport")
        finally:
            viewport_mod._snapshot_camera = orig_snap
            viewport_mod._restore_camera = orig_rest

        cap_json = json.dumps(cap)
        inline_b64 = 1 if ("image_base64" in cap_json or "data:image" in cap_json) else 0
        restored = (
            (not fake_view.active_clip)
            and fake_view.camera_type == "Perspective"
            and bool(restored_states)
        )
        passed = replaced_ok and restored and inline_b64 == 0 and len(cap.get("images", [])) >= 1
        return {
            "passed": passed,
            "metrics": {
                "joints_valid_after_replace": replaced_ok,
                "camera_and_clip_restored": restored,
                "inline_base64_count": inline_b64,
                "captured_views": len(cap.get("images", [])),
            },
            "efficiency": rec.as_dict(),
        }
    finally:
        _close_docs(app, opened)


_CASE_HANDLERS = {
    "BM-01": _run_bm01,
    "BM-02": _run_bm02,
    "BM-03": _run_bm03,
    "BM-04": _run_bm04,
    "BM-05": _run_bm05,
    "BM-06": _run_bm06,
    "BM-07": _run_bm07,
    "BM-08": _run_bm08,
}


def run_worker(case_ids: list[str], output_path: Path) -> int:
    """Execute selected benchmark cases inside FreeCAD headless Python."""
    import FreeCAD as App

    import walter_tools.tools.analysis  # noqa: F401
    import walter_tools.tools.modeling  # noqa: F401

    results: list[dict[str, Any]] = []
    for case_id in case_ids:
        handler = _CASE_HANDLERS.get(case_id)
        if handler is None:
            results.append(
                {
                    "id": case_id,
                    "passed": False,
                    "duration_ms": 0.0,
                    "error": f"Unknown case ID: {case_id}",
                    "metrics": {},
                    "efficiency": {
                        "tool_calls": 0,
                        "reusable_tool_count": 0,
                        "python_escape_count": 0,
                    },
                }
            )
            continue
        t0 = time.perf_counter()
        try:
            payload = handler(App)
            results.append(
                {
                    "id": case_id,
                    "passed": bool(payload.get("passed", False)),
                    "duration_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                    "metrics": payload.get("metrics", {}),
                    "efficiency": payload.get("efficiency", {}),
                }
            )
        except Exception as exc:
            results.append(
                {
                    "id": case_id,
                    "passed": False,
                    "duration_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                    "error": f"{type(exc).__name__}: {exc}",
                    "traceback": traceback.format_exc(limit=6),
                    "metrics": {},
                    "efficiency": {
                        "tool_calls": 0,
                        "reusable_tool_count": 0,
                        "python_escape_count": 0,
                    },
                }
            )

    output_path.write_text(
        json.dumps({"freecad_version": _freecad_version(App), "cases": results}, indent=2),
        encoding="utf-8",
    )
    return 0


def aggregate_eval_results(
    case_results: list[dict[str, Any]],
    *,
    budgets: dict[str, Any],
    token_report: dict[str, Any] | None = None,
    freecad_version: str = "",
) -> dict[str, Any]:
    """Aggregate case results, efficiency metrics, and budget checks into one report dict."""
    total_cases = len(case_results)
    passed_cases = sum(1 for c in case_results if c.get("passed"))
    total_calls = sum(int((c.get("efficiency") or {}).get("tool_calls", 0)) for c in case_results)
    total_py = sum(
        int((c.get("efficiency") or {}).get("python_escape_count", 0)) for c in case_results
    )
    total_reusable = sum(
        int((c.get("efficiency") or {}).get("reusable_tool_count", 0)) for c in case_results
    )
    budget_checks = budgets.get("budget_checks") or {}
    budgets_ok = bool(budget_checks.get("local_count_ok", True)) and bool(
        budget_checks.get("local_avg_schema_ok", True)
    )
    return {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "freecad_version": freecad_version,
        "summary": {
            "total_cases": total_cases,
            "passed_cases": passed_cases,
            "failed_cases": total_cases - passed_cases,
            "all_passed": passed_cases == total_cases and budgets_ok,
            "total_tool_calls": total_calls,
            "reusable_tool_calls": total_reusable,
            "python_escape_count": total_py,
            "python_escape_ratio": round(total_py / total_calls, 4) if total_calls else 0.0,
            "budgets_ok": budgets_ok,
        },
        "budgets": budgets,
        "token_report": token_report or {"available": False, "kpis": {}},
        "cases": case_results,
    }


def render_markdown_report(report: dict[str, Any]) -> str:
    """Render a compact Markdown summary of benchmark results."""
    s = report["summary"]
    lines = [
        "# W.A.L.T.E.R. CAD Benchmark Report",
        "",
        f"- **Generated:** `{report.get('generated_at_utc', '')}`",
        f"- **FreeCAD:** `{report.get('freecad_version', 'unknown')}`",
        f"- **Passed:** `{s['passed_cases']} / {s['total_cases']}`",
        f"- **Tool calls:** `{s['total_tool_calls']}` (reusable: `{s['reusable_tool_calls']}`, "
        f"python escapes: `{s['python_escape_count']}` / `{s['python_escape_ratio']}`)",
        f"- **Budgets OK:** `{s['budgets_ok']}`",
        "",
        "## Cases",
        "",
        "| ID | Status | ms | Calls | Reusable | Py Escapes | Notes |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for case in report.get("cases", []):
        eff = case.get("efficiency") or {}
        status = "PASS" if case.get("passed") else "FAIL"
        notes = case.get("error", "ok")
        lines.append(
            f"| {case['id']} | {status} | {case.get('duration_ms', 0)} | "
            f"{eff.get('tool_calls', 0)} | {eff.get('reusable_tool_count', 0)} | "
            f"{eff.get('python_escape_count', 0)} | {notes} |"
        )
    profiles = (report.get("budgets") or {}).get("profiles") or {}
    if profiles:
        lines.extend(
            [
                "",
                "## Toolset Schema Budgets",
                "",
                "| Profile | Tools | Total B | Avg B | Max B |",
                "|---|---:|---:|---:|---:|",
            ]
        )
        for name, data in profiles.items():
            lines.append(
                f"| `{name}` | {data['tool_count']} | {data['total_schema_bytes']} | "
                f"{data['avg_schema_bytes']} | {data['max_schema_bytes']} |"
            )
    return "\n".join(lines) + "\n"


def write_eval_reports(report: dict[str, Any], out_dir: Path) -> tuple[Path, Path]:
    """Write ``report.json`` and ``report.md`` into ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "report.json"
    md_path = out_dir / "report.md"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown_report(report), encoding="utf-8")
    return json_path, md_path


def _invoke_freecad_worker(
    freecad_spec: str,
    case_ids: list[str],
) -> dict[str, Any]:
    _mode, cmd_prefix = discover_freecad_runner(freecad_spec)
    deps_dir = REPO_ROOT / ".freecad-test-deps"
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
        out_path = Path(tf.name)
    try:
        snippet = "\n".join(
            [
                f"import sys; sys.path[:0] = [{str(REPO_ROOT)!r}, {str(deps_dir)!r}]",
                "from pathlib import Path",
                "from scripts.run_cad_evals import run_worker",
                f"raise SystemExit(run_worker({case_ids!r}, Path({str(out_path)!r})))",
            ]
        )
        proc = subprocess.run(
            cmd_prefix,
            input=snippet,
            text=True,
            capture_output=True,
            check=False,
        )
        if not out_path.exists() or out_path.stat().st_size == 0:
            raise RuntimeError(
                f"FreeCAD worker exited {proc.returncode} without output.\n"
                f"STDOUT:\n{proc.stdout[-2000:]}\nSTDERR:\n{proc.stderr[-2000:]}"
            )
        return json.loads(out_path.read_text(encoding="utf-8"))
    finally:
        out_path.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--freecad", default="auto", help="FreeCAD executable path or 'auto'.")
    parser.add_argument(
        "--profile",
        default="default,local",
        help="Comma-separated toolset profiles.",
    )
    parser.add_argument("--cases", default=None, help="Optional comma-separated case IDs.")
    parser.add_argument("--cases-file", type=Path, default=DEFAULT_CASES_PATH)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--token-report-days", type=int, default=7)
    parser.add_argument("--skip-token-report", action="store_true")
    parser.add_argument("--json", action="store_true", help="Print JSON report to stdout.")
    args = parser.parse_args(argv)

    catalog = load_benchmark_catalog(args.cases_file)
    all_case_ids = [c["id"] for c in catalog["cases"]]
    if args.cases:
        selected = [item.strip().upper() for item in args.cases.split(",") if item.strip()]
    else:
        selected = all_case_ids

    profiles = [p.strip() for p in args.profile.split(",") if p.strip()]
    budgets = measure_toolset_budgets(profiles, budget_limits=catalog.get("budget_limits"))
    token_report = (
        {"available": False, "kpis": {}}
        if args.skip_token_report
        else collect_token_report_kpis(days=args.token_report_days)
    )
    worker_payload = _invoke_freecad_worker(args.freecad, selected)
    report = aggregate_eval_results(
        worker_payload.get("cases", []),
        budgets=budgets,
        token_report=token_report,
        freecad_version=str(worker_payload.get("freecad_version", "")),
    )
    json_path, md_path = write_eval_reports(report, args.out_dir)

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(render_markdown_report(report))
        print(f"Saved: {json_path} and {md_path}")
    return 0 if report["summary"]["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
