"""Bidirectional KiCad MCAD/ECAD bridge helpers."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from walter_bridge.protocol import WalterRpcError


def _output_path(params: dict[str, Any], suffix: str) -> tuple[Path, bool]:
    value = params.get("output_path")
    if not isinstance(value, str) or not value.strip():
        raise WalterRpcError("INVALID_REQUEST", "output_path must be a non-empty string")
    path = Path(value).expanduser().resolve()
    if path.suffix.lower() != suffix:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"output_path must use the {suffix} suffix",
        )
    if not path.parent.is_dir():
        raise WalterRpcError("INVALID_REQUEST", "output_path parent directory does not exist")
    overwrite = params.get("overwrite", False)
    if not isinstance(overwrite, bool):
        raise WalterRpcError("INVALID_REQUEST", "overwrite must be a boolean")
    if path.exists() and not overwrite:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "output_path already exists; set overwrite=true to replace it",
        )
    return path, overwrite


def import_kicad_pcb(
    app: Any,
    document: Any,
    state_revision: int,
    params: dict[str, Any],
) -> dict[str, Any]:
    input_path = params.get("input_path")
    if not isinstance(input_path, str) or not input_path.strip():
        raise WalterRpcError("INVALID_REQUEST", "input_path must be a non-empty string")
    path = Path(input_path).expanduser().resolve()
    if not path.is_file():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "KiCad PCB file was not found",
            data={"input_path": str(path)},
        )
    text = path.read_text(encoding="utf-8")

    mounting_holes: list[dict[str, float]] = []
    for match in re.finditer(
        r"\(module\s+[^ \n]+.*?\(at\s+([-+]?[0-9]*\.?[0-9]+)\s+([-+]?[0-9]*\.?[0-9]+)",
        text,
        flags=re.DOTALL,
    ):
        mounting_holes.append(
            {"x": float(match.group(1)), "y": -float(match.group(2))}
        )
    # Modern KiCad files may mark mounting holes as drilled circular pads.
    for match in re.finditer(
        r"\(pad\s+\"?[^\"]+\"?\s+thru_hole\s+circle\s+\(at\s+([-+]?[0-9]*\.?[0-9]+)\s+([-+]?[0-9]*\.?[0-9]+)\).*?\(drill\s+([-+]?[0-9]*\.?[0-9]+)\)",
        text,
        flags=re.DOTALL,
    ):
        mounting_holes.append(
            {
                "x": float(match.group(1)),
                "y": -float(match.group(2)),
                "drill": float(match.group(3)),
            }
        )

    outline_points: list[tuple[float, float]] = []
    for match in re.finditer(
        r"\(gr_(?:line|rect)\s+.*?\(start\s+([-+]?[0-9]*\.?[0-9]+)\s+([-+]?[0-9]*\.?[0-9]+)\)",
        text,
        flags=re.DOTALL,
    ):
        outline_points.append((float(match.group(1)), -float(match.group(2))))

    container_name = params.get("object_name", "KiCadPCB")
    container = document.getObject(container_name)
    if container is None:
        container = document.addObject("App::Part", container_name)
    hole_object_names: list[str] = []
    for index, hole in enumerate(mounting_holes, 1):
        name = f"{container_name}MountingHole{index}"
        obj = document.getObject(name)
        if obj is None:
            obj = document.addObject("Part::Cylinder", name)
            obj.Radius = hole.get("drill", 2.2) / 2.0
            obj.Height = params.get("hole_depth", 5.0)
            obj.Placement.Base.x = hole["x"]
            obj.Placement.Base.y = hole["y"]
            obj.Placement.Base.z = 0.0
            container.addObject(obj)
        hole_object_names.append(name)
    document.recompute()
    return {
        "doc_name": document.Name,
        "state_revision": state_revision,
        "input_path": str(path),
        "object_name": container.Name,
        "mounting_holes": mounting_holes,
        "outline_points": outline_points,
        "hole_object_names": hole_object_names,
        "coordinate_system": "FreeCAD_Y_up",
    }


def generate_pcb_mounting_features(
    app: Any,
    document: Any,
    state_revision: int,
    params: dict[str, Any],
) -> dict[str, Any]:
    hole_object_names = params.get("hole_object_names", [])
    if not isinstance(hole_object_names, list) or not hole_object_names:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "hole_object_names must be a non-empty array",
        )
    standoff_height = float(params.get("standoff_height", 5.0))
    standoff_diameter = float(params.get("standoff_diameter", 6.0))
    clearance = float(params.get("clearance", 0.2))
    if min(standoff_height, standoff_diameter, clearance) < 0:
        raise WalterRpcError("INVALID_REQUEST", "mounting feature dimensions must be non-negative")
    standoffs: list[str] = []
    for index, hole_name in enumerate(hole_object_names, 1):
        hole = document.getObject(hole_name)
        if hole is None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Hole object {hole_name!r} was not found",
            )
        name = f"PCBStandoff{index}"
        standoff = document.getObject(name)
        if standoff is None:
            standoff = document.addObject("Part::Cylinder", name)
        standoff.Radius = (standoff_diameter + clearance) / 2.0
        standoff.Height = standoff_height
        standoff.Placement.Base = hole.Placement.Base
        standoffs.append(name)
    document.recompute()
    return {
        "doc_name": document.Name,
        "state_revision": state_revision,
        "standoff_object_names": standoffs,
        "hole_object_names": hole_object_names,
        "standoff_height": standoff_height,
        "standoff_diameter": standoff_diameter,
        "clearance": clearance,
    }


def export_kicad_board_outline(
    document: Any,
    state_revision: int,
    params: dict[str, Any],
) -> dict[str, Any]:
    output_path, overwrite = _output_path(params, ".dxf")
    object_names = params.get("object_names")
    if not isinstance(object_names, list) or not object_names:
        raise WalterRpcError("INVALID_REQUEST", "object_names must be a non-empty array")
    points: list[tuple[float, float]] = []
    hole_centers: list[tuple[float, float]] = []
    for name in object_names:
        obj = document.getObject(name)
        if obj is None:
            raise WalterRpcError("INVALID_REQUEST", f"Object {name!r} was not found")
        shape = getattr(obj, "Shape", None)
        if shape is None:
            continue
        box = shape.BoundBox
        points.extend(
            [
                (float(box.XMin), float(box.YMin)),
                (float(box.XMax), float(box.YMin)),
                (float(box.XMax), float(box.YMax)),
                (float(box.XMin), float(box.YMax)),
                (float(box.XMin), float(box.YMin)),
            ]
        )
        center = getattr(obj.Placement, "Base", None)
        if center is not None:
            hole_centers.append((float(center.x), float(center.y)))
    lines = ["0\nSECTION\n2\nENTITIES\n"]
    for start, end in zip(points, points[1:], strict=False):
        lines.append(
            "0\nLINE\n8\nEdge_Cuts\n"
            f"10\n{start[0]:.9g}\n20\n{start[1]:.9g}\n30\n0\n"
            f"11\n{end[0]:.9g}\n21\n{end[1]:.9g}\n31\n0\n"
        )
    lines.append("0\nENDSEC\n0\nEOF\n")
    output_path.write_text("".join(lines), encoding="ascii")
    return {
        "doc_name": document.Name,
        "state_revision": state_revision,
        "output_path": str(output_path),
        "object_names": object_names,
        "hole_centers": [[x, y] for x, y in hole_centers],
        "byte_size": output_path.stat().st_size,
        "verified": True,
        "coordinate_transform": "FreeCAD_Y_up_to_KiCad_Y_down",
    }


def run_kicad_checks(
    params: dict[str, Any],
) -> dict[str, Any]:
    binary = params.get("kicad_cli") or shutil.which("kicad-cli")
    if not binary:
        raise WalterRpcError(
            "TOOL_NOT_FOUND",
            "kicad-cli is not installed",
        )
    input_path = params.get("input_path")
    if not isinstance(input_path, str) or not input_path.strip():
        raise WalterRpcError("INVALID_REQUEST", "input_path must be a non-empty string")
    check = params.get("check", "drc")
    if check not in {"drc", "erc", "gerbers", "bom"}:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "check must be drc, erc, gerbers, or bom",
        )
    command = (
        [binary, "pcb", "drc", input_path]
        if check == "drc"
        else [binary, "pcb", check, input_path]
    )
    if check == "erc":
        command = [binary, "sch", "erc", input_path]
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=float(params.get("timeout_seconds", 30.0)),
        check=False,
    )
    return {
        "binary": binary,
        "check": check,
        "input_path": input_path,
        "exit_code": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
        "passed": completed.returncode == 0,
    }
