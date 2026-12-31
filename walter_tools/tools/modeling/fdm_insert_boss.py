"""Create native, VarSet-driven FDM heat-set or press-fit insert bosses."""

from __future__ import annotations

import math
from typing import Any

from walter_bridge.modeling import execute_modeling
from walter_bridge.protocol import WalterRpcError

_ORIGIN_PLANES = {"XY_Plane", "XZ_Plane", "YZ_Plane"}

# Table values: (bore_diameter_mm, bore_depth_mm, default_lead_in_chamfer_mm)
_INSERT_SPECS: dict[str, dict[str, tuple[float, float, float]]] = {
    "ruthex": {
        "M2": (3.2, 4.5, 0.3),
        "M2.5": (4.0, 6.5, 0.4),
        "M3": (4.0, 6.7, 0.4),
        "M4": (5.6, 9.1, 0.5),
        "M5": (6.4, 10.5, 0.5),
        "M6": (8.0, 13.7, 0.6),
    },
    "cnc_kitchen": {
        "M2": (3.2, 4.5, 0.3),
        "M2.5": (4.0, 6.5, 0.4),
        "M3": (4.0, 6.7, 0.4),
        "M4": (5.6, 9.1, 0.5),
        "M5": (6.4, 10.5, 0.5),
        "M6": (8.0, 13.7, 0.6),
    },
    "voron": {
        "M2": (3.2, 4.5, 0.3),
        "M2.5": (4.0, 5.5, 0.4),
        "M3": (4.7, 6.0, 0.4),
        "M4": (5.6, 9.0, 0.5),
        "M5": (6.4, 10.5, 0.5),
        "M6": (8.0, 13.7, 0.6),
    },
    "press_fit": {
        "M2": (3.5, 4.0, 0.25),
        "M2.5": (4.2, 5.0, 0.3),
        "M3": (4.5, 5.5, 0.3),
        "M4": (6.0, 7.5, 0.4),
        "M5": (7.0, 9.0, 0.4),
        "M6": (8.5, 11.5, 0.5),
    },
}

_SIZE_MIN_WALL_MM: dict[str, float] = {
    "M2": 1.2,
    "M2.5": 1.2,
    "M3": 1.6,
    "M4": 1.6,
    "M5": 1.6,
    "M6": 1.6,
}


def _finite_number(
    value: Any,
    name: str,
    *,
    positive: bool = False,
    non_negative: bool = False,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be finite")
    if positive and number <= 0.0:
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be greater than 0")
    if non_negative and number < 0.0:
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be non-negative")
    return number


def _resolve_body(document: Any, body_name: str) -> Any:
    body = document.getObject(body_name)
    if body is None or body.TypeId != "PartDesign::Body":
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {body_name!r} must be a PartDesign::Body",
            data={"body_name": body_name},
        )
    return body


def _validate_support_plane(document: Any, body: Any, support_name: str) -> str:
    if not isinstance(support_name, str) or not support_name.strip():
        raise WalterRpcError("INVALID_REQUEST", "support_name must be a non-empty string")
    name = support_name.strip()
    if ":Face" in name or ".Face" in name:
        raise WalterRpcError(
            "TNP_FACE_SUPPORT_BLOCKED",
            f"Generated-face support {name!r} is blocked; use an Origin plane or PartDesign::Plane",
            data={"support_name": name},
        )
    if name in _ORIGIN_PLANES:
        if document.getObject(name) is None:
            raise WalterRpcError("INVALID_REQUEST", f"Origin plane {name!r} was not found")
        return name
    support = document.getObject(name)
    if support is None:
        raise WalterRpcError("INVALID_REQUEST", f"Support {name!r} was not found")
    if support.TypeId != "PartDesign::Plane":
        raise WalterRpcError(
            "TNP_FACE_SUPPORT_BLOCKED",
            f"Support {name!r} ({support.TypeId}) is not an Origin plane or DatumPlane",
            data={"support_name": name, "support_type": support.TypeId},
        )
    if body not in support.InList:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Datum plane {name!r} does not belong to body {body.Name!r}",
            data={"support_name": name, "body_name": body.Name},
        )
    return name


def _circle_sketch_payload(
    sketch_name: str,
    centers: list[list[float]],
    varset_name: str,
    diameter_param: str,
    diameter_value: float,
) -> dict[str, Any]:
    geometry: list[dict[str, Any]] = []
    constraints: list[dict[str, Any]] = []
    for index, center in enumerate(centers):
        idx_label = index + 1
        cx, cy = center[0], center[1]
        geometry.append(
            {
                "type": "circle",
                "center": [cx, cy],
                "radius": diameter_value / 2.0,
            }
        )
        constraints.extend(
            [
                {
                    "type": "distance_x",
                    "geometry": index,
                    "position": 3,
                    "value": cx,
                    "name": f"CenterX{idx_label}",
                    "expression": f"{varset_name}.CenterX{idx_label}",
                },
                {
                    "type": "distance_y",
                    "geometry": index,
                    "position": 3,
                    "value": cy,
                    "name": f"CenterY{idx_label}",
                    "expression": f"{varset_name}.CenterY{idx_label}",
                },
                {
                    "type": "diameter",
                    "geometry": index,
                    "value": diameter_value,
                    "name": f"Diameter{idx_label}",
                    "expression": f"{varset_name}.{diameter_param}",
                },
            ]
        )
    return {
        "object_name": sketch_name,
        "geometry": geometry,
        "constraints": constraints,
    }


def _check_body_integrity(body: Any, context: str) -> None:
    shape = body.Shape
    solid_count = len(shape.Solids)
    if solid_count != 1:
        raise WalterRpcError(
            "MULTI_SOLID_VIOLATION",
            f"{context} produced {solid_count} solids instead of 1",
            data={"body_name": body.Name, "solid_count": solid_count},
        )
    if not shape.isValid():
        raise WalterRpcError(
            "BOP_CHECK_FAILED",
            f"{context} produced an invalid solid shape",
            data={"body_name": body.Name},
        )
    bop_result = shape.check(True)
    if bop_result is not None:
        raise WalterRpcError(
            "BOP_CHECK_FAILED",
            f"{context} failed BOPCheck",
            data={"body_name": body.Name, "bop_check": str(bop_result)},
        )


def run(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    body_name = params["body_name"]
    body = _resolve_body(document, body_name)
    support_name = _validate_support_plane(
        document, body, params.get("support_name", "XY_Plane")
    )

    raw_centers = params["centers"]
    if not isinstance(raw_centers, list) or not (1 <= len(raw_centers) <= 32):
        raise WalterRpcError("INVALID_REQUEST", "centers must contain 1 to 32 [x, y] pairs")
    centers: list[list[float]] = []
    for index, pair in enumerate(raw_centers):
        if not isinstance(pair, list) or len(pair) != 2:
            raise WalterRpcError(
                "INVALID_REQUEST", f"centers[{index}] must be a [x, y] pair"
            )
        centers.append(
            [
                _finite_number(pair[0], f"centers[{index}][0]"),
                _finite_number(pair[1], f"centers[{index}][1]"),
            ]
        )

    thread_size = params["thread_size"]
    insert_standard = params.get("insert_standard", "ruthex")
    if insert_standard not in _INSERT_SPECS:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Unsupported insert_standard {insert_standard!r}",
            data={"supported": sorted(_INSERT_SPECS)},
        )
    standard_table = _INSERT_SPECS[insert_standard]
    if thread_size not in standard_table:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Unsupported thread_size {thread_size!r}",
            data={"supported": sorted(standard_table)},
        )

    std_bore_dia, std_bore_depth, std_chamfer = standard_table[thread_size]
    boss_height_mm = _finite_number(params["boss_height_mm"], "boss_height_mm", positive=True)
    bore_diameter_mm = (
        _finite_number(params["bore_diameter_mm"], "bore_diameter_mm", positive=True)
        if "bore_diameter_mm" in params
        else std_bore_dia
    )
    bore_depth_mm = (
        _finite_number(params["bore_depth_mm"], "bore_depth_mm", positive=True)
        if "bore_depth_mm" in params
        else std_bore_depth
    )
    min_wall_mm = (
        _finite_number(params["min_wall_mm"], "min_wall_mm", positive=True)
        if "min_wall_mm" in params
        else 1.6
    )
    lead_in_chamfer_mm = (
        _finite_number(params["lead_in_chamfer_mm"], "lead_in_chamfer_mm", non_negative=True)
        if "lead_in_chamfer_mm" in params
        else std_chamfer
    )

    size_min_wall = _SIZE_MIN_WALL_MM[thread_size]
    if min_wall_mm < size_min_wall - 1e-9:
        raise WalterRpcError(
            "INSUFFICIENT_WALL_THICKNESS",
            (
                f"min_wall_mm ({min_wall_mm} mm) is below FDM minimum "
                f"{size_min_wall} mm for {thread_size}"
            ),
            data={
                "thread_size": thread_size,
                "min_wall_mm": min_wall_mm,
                "required_min_wall_mm": size_min_wall,
            },
        )

    if "boss_od_mm" in params:
        computed_od_mm = _finite_number(params["boss_od_mm"], "boss_od_mm", positive=True)
        radial_wall_mm = (computed_od_mm - bore_diameter_mm) / 2.0
        if radial_wall_mm < min_wall_mm - 1e-6:
            raise WalterRpcError(
                "INSUFFICIENT_WALL_THICKNESS",
                (
                    f"Computed radial wall ({radial_wall_mm:.3f} mm) is below "
                    f"min_wall_mm ({min_wall_mm} mm)"
                ),
                data={
                    "boss_od_mm": computed_od_mm,
                    "bore_diameter_mm": bore_diameter_mm,
                    "radial_wall_mm": radial_wall_mm,
                    "min_wall_mm": min_wall_mm,
                },
            )
    else:
        radial_wall_mm = min_wall_mm
        computed_od_mm = bore_diameter_mm + 2.0 * radial_wall_mm

    if lead_in_chamfer_mm >= radial_wall_mm:
        raise WalterRpcError(
            "INSUFFICIENT_WALL_THICKNESS",
            (
                f"lead_in_chamfer_mm ({lead_in_chamfer_mm} mm) must be smaller "
                f"than radial_wall_mm ({radial_wall_mm:.3f} mm)"
            ),
            data={
                "lead_in_chamfer_mm": lead_in_chamfer_mm,
                "radial_wall_mm": radial_wall_mm,
            },
        )

    varset_name = params.get("varset_name", "InsertBossParameters")
    pad_name = params.get("pad_name", "InsertBossPad")
    bore_name = params.get("bore_name", "InsertBossBore")
    boss_sketch_name = params.get("boss_sketch_name", "InsertBossPadSketch")
    bore_sketch_name = params.get("bore_sketch_name", "InsertBossBoreSketch")
    top_datum_name = params.get("top_datum_name", "InsertBossTopDatum")

    object_names = (
        varset_name,
        pad_name,
        bore_name,
        boss_sketch_name,
        bore_sketch_name,
        top_datum_name,
    )
    existing = [name for name in object_names if document.getObject(name) is not None]
    if existing:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Insert boss object names must not already exist",
            data={"object_names": existing},
        )

    varset_parameters: list[dict[str, Any]] = [
        {"name": "BoreDiameter", "type": "length", "value": bore_diameter_mm},
        {"name": "BoreDepth", "type": "length", "value": bore_depth_mm},
        {"name": "RadialWall", "type": "length", "value": radial_wall_mm},
        {
            "name": "BossOD",
            "type": "length",
            "value": computed_od_mm,
            "expression": f"{varset_name}.BoreDiameter + 2 * {varset_name}.RadialWall",
        },
        {"name": "BossHeight", "type": "length", "value": boss_height_mm},
        {"name": "LeadInChamfer", "type": "length", "value": lead_in_chamfer_mm},
        {
            "name": "LeadInDiameter",
            "type": "length",
            "value": bore_diameter_mm + 2.0 * lead_in_chamfer_mm,
            "expression": f"{varset_name}.BoreDiameter + 2 * {varset_name}.LeadInChamfer",
        },
    ]
    for index, center in enumerate(centers):
        idx_label = index + 1
        varset_parameters.append(
            {"name": f"CenterX{idx_label}", "type": "length", "value": center[0]}
        )
        varset_parameters.append(
            {"name": f"CenterY{idx_label}", "type": "length", "value": center[1]}
        )

    execute_modeling(
        "create_varset",
        {
            "varset_name": varset_name,
            "label": f"{thread_size} {insert_standard} Insert Boss Parameters",
            "parameters": varset_parameters,
        },
        document,
    )

    execute_modeling(
        "create_sketch",
        {
            "body_name": body.Name,
            "object_name": boss_sketch_name,
            "label": f"{thread_size} Insert Boss Pad Sketch",
            "support_name": support_name,
        },
        document,
    )
    boss_constrained = execute_modeling(
        "add_sketch_geometry_and_constraints",
        _circle_sketch_payload(
            boss_sketch_name, centers, varset_name, "BossOD", computed_od_mm
        ),
        document,
    )

    try:
        execute_modeling(
            "add_pad",
            {
                "body_name": body.Name,
                "sketch_name": boss_sketch_name,
                "object_name": pad_name,
                "label": f"{thread_size} Insert Boss Pad",
                "length": boss_height_mm,
                "length_expression": f"{varset_name}.BossHeight",
            },
            document,
        )
    except WalterRpcError as exc:
        if exc.error_code == "RECOMPUTE_FAILED" and (
            exc.data.get("solid_count", 1) != 1 or len(body.Shape.Solids) != 1
        ):
            raise WalterRpcError(
                "MULTI_SOLID_VIOLATION",
                "Insert boss pad did not fuse into a single solid with the target body",
                data={"body_name": body.Name, "solid_count": len(body.Shape.Solids)},
            ) from exc
        raise

    execute_modeling(
        "add_datum_plane",
        {
            "body_name": body.Name,
            "object_name": top_datum_name,
            "label": f"{thread_size} Insert Boss Top Datum",
            "support_name": support_name,
            "offset_z": boss_height_mm,
            "offset_expression": f"{varset_name}.BossHeight",
        },
        document,
    )

    execute_modeling(
        "create_sketch",
        {
            "body_name": body.Name,
            "object_name": bore_sketch_name,
            "label": f"{thread_size} Insert Boss Bore Sketch",
            "support_name": top_datum_name,
        },
        document,
    )
    bore_constrained = execute_modeling(
        "add_sketch_geometry_and_constraints",
        _circle_sketch_payload(
            bore_sketch_name, centers, varset_name, "BoreDiameter", bore_diameter_mm
        ),
        document,
    )

    if lead_in_chamfer_mm > 0.0:
        bore_sketch = document.getObject(bore_sketch_name)
        hole = body.newObject("PartDesign::Hole", bore_name)
        hole.Label = f"{thread_size} Insert Boss Bore"
        hole.Profile = bore_sketch
        hole.Diameter = bore_diameter_mm
        hole.setExpression("Diameter", f"{varset_name}.BoreDiameter")
        hole.DrillPoint = "Flat"
        hole.HoleCutType = "Countersink"
        hole.HoleCutCustomValues = True
        hole.HoleCutDiameter = bore_diameter_mm + 2.0 * lead_in_chamfer_mm
        hole.setExpression("HoleCutDiameter", f"{varset_name}.LeadInDiameter")
        hole.HoleCutCountersinkAngle = 90.0
        hole.DepthType = "Dimension"
        hole.Depth = bore_depth_mm
        hole.setExpression("Depth", f"{varset_name}.BoreDepth")
        hole.Reversed = False
        body.Tip = hole
        bore_sketch.Visibility = False
        document.recompute()
        if "Error" in list(hole.State):
            raise WalterRpcError(
                "RECOMPUTE_FAILED",
                f"Insert boss bore {hole.Name!r} failed to recompute",
                data={"object_name": hole.Name, "state": list(hole.State)},
            )
    else:
        execute_modeling(
            "add_pocket",
            {
                "body_name": body.Name,
                "sketch_name": bore_sketch_name,
                "object_name": bore_name,
                "label": f"{thread_size} Insert Boss Bore",
                "length": bore_depth_mm,
                "length_expression": f"{varset_name}.BoreDepth",
            },
            document,
        )

    _check_body_integrity(body, "fdm_insert_boss")

    fully_constrained = bool(
        boss_constrained["sketch"]["fully_constrained"]
        and bore_constrained["sketch"]["fully_constrained"]
    )
    return {
        "body_name": body.Name,
        "varset_name": varset_name,
        "created_features": [pad_name, bore_name],
        "top_datum_name": top_datum_name,
        "computed_od_mm": round(computed_od_mm, 4),
        "bore_diameter_mm": round(bore_diameter_mm, 4),
        "bore_depth_mm": round(bore_depth_mm, 4),
        "radial_wall_mm": round(radial_wall_mm, 4),
        "lead_in_chamfer_mm": round(lead_in_chamfer_mm, 4),
        "boss_count": len(centers),
        "fully_constrained": fully_constrained,
        "bop_valid": True,
    }
