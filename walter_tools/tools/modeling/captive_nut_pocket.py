"""Create native, VarSet-driven captive nut pockets for FDM parts."""

from __future__ import annotations

import math
from typing import Any

import FreeCAD as App
import Part
from Sketcher import Constraint

from walter_bridge.modeling import execute_modeling
from walter_bridge.protocol import WalterRpcError

_ORIGIN_PLANES = {"XY_Plane", "XZ_Plane", "YZ_Plane"}

# Table values: (nominal_bolt_dia_mm, across_flats_mm, nut_thickness_mm)
_NUT_SPECS: dict[str, dict[str, tuple[float, float, float]]] = {
    "hex_din934": {
        "M2": (2.0, 4.0, 1.6),
        "M2.5": (2.5, 5.0, 2.0),
        "M3": (3.0, 5.5, 2.4),
        "M4": (4.0, 7.0, 3.2),
        "M5": (5.0, 8.0, 4.0),
        "M6": (6.0, 10.0, 5.0),
        "M8": (8.0, 13.0, 6.5),
    },
    "square_din562": {
        "M2": (2.0, 4.0, 1.2),
        "M2.5": (2.5, 5.0, 1.6),
        "M3": (3.0, 5.5, 1.8),
        "M4": (4.0, 7.0, 2.2),
        "M5": (5.0, 8.0, 2.7),
        "M6": (6.0, 10.0, 3.2),
        "M8": (8.0, 13.0, 4.0),
    },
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


def _polygon_vertices(
    nut_type: str,
    side_slot: bool,
    pocket_af: float,
    slot_length_mm: float,
) -> list[tuple[float, float, str, str]]:
    """Return ordered vertices (x, y, x_expr_suffix, y_expr_suffix)."""
    half_flat = pocket_af / 2.0
    circumradius = pocket_af / math.sqrt(3.0)
    if nut_type == "square_din562":
        if side_slot:
            return [
                (-half_flat, -half_flat, "-PocketHalfFlat", "-PocketHalfFlat"),
                (slot_length_mm, -half_flat, "SlotLength", "-PocketHalfFlat"),
                (slot_length_mm, half_flat, "SlotLength", "PocketHalfFlat"),
                (-half_flat, half_flat, "-PocketHalfFlat", "PocketHalfFlat"),
            ]
        return [
            (-half_flat, -half_flat, "-PocketHalfFlat", "-PocketHalfFlat"),
            (half_flat, -half_flat, "PocketHalfFlat", "-PocketHalfFlat"),
            (half_flat, half_flat, "PocketHalfFlat", "PocketHalfFlat"),
            (-half_flat, half_flat, "-PocketHalfFlat", "PocketHalfFlat"),
        ]

    # hex_din934 with horizontal top/bottom flats
    if side_slot:
        return [
            (-circumradius, 0.0, "-PocketCircumradius", "0"),
            (-circumradius / 2.0, -half_flat, "-PocketCircumradius / 2", "-PocketHalfFlat"),
            (slot_length_mm, -half_flat, "SlotLength", "-PocketHalfFlat"),
            (slot_length_mm, half_flat, "SlotLength", "PocketHalfFlat"),
            (-circumradius / 2.0, half_flat, "-PocketCircumradius / 2", "PocketHalfFlat"),
        ]
    return [
        (circumradius, 0.0, "PocketCircumradius", "0"),
        (circumradius / 2.0, half_flat, "PocketCircumradius / 2", "PocketHalfFlat"),
        (-circumradius / 2.0, half_flat, "-PocketCircumradius / 2", "PocketHalfFlat"),
        (-circumradius, 0.0, "-PocketCircumradius", "0"),
        (-circumradius / 2.0, -half_flat, "-PocketCircumradius / 2", "-PocketHalfFlat"),
        (circumradius / 2.0, -half_flat, "PocketCircumradius / 2", "-PocketHalfFlat"),
    ]


def _constrain_polygon_sketch(
    sketch: Any,
    varset_name: str,
    vertices: list[tuple[float, float, str, str]],
) -> None:
    count = len(vertices)
    for index in range(count):
        x1, y1, _xe1, _ye1 = vertices[index]
        x2, y2, _xe2, _ye2 = vertices[(index + 1) % count]
        sketch.addGeometry(
            Part.LineSegment(App.Vector(x1, y1, 0.0), App.Vector(x2, y2, 0.0)),
            False,
        )

    for index in range(count):
        next_index = (index + 1) % count
        sketch.addConstraint(Constraint("Coincident", index, 2, next_index, 1))

    for index, (vx, vy, x_expr_suffix, y_expr_suffix) in enumerate(vertices):
        cx_idx = int(sketch.addConstraint(Constraint("DistanceX", index, 1, vx)))
        sketch.renameConstraint(cx_idx, f"VertexX{index + 1}")
        if x_expr_suffix != "0":
            expr = (
                f"-{varset_name}.{x_expr_suffix[1:]}"
                if x_expr_suffix.startswith("-")
                else f"{varset_name}.{x_expr_suffix}"
            )
            sketch.setExpression(f"Constraints[{cx_idx}]", expr)

        cy_idx = int(sketch.addConstraint(Constraint("DistanceY", index, 1, vy)))
        sketch.renameConstraint(cy_idx, f"VertexY{index + 1}")
        if y_expr_suffix != "0":
            expr = (
                f"-{varset_name}.{y_expr_suffix[1:]}"
                if y_expr_suffix.startswith("-")
                else f"{varset_name}.{y_expr_suffix}"
            )
            sketch.setExpression(f"Constraints[{cy_idx}]", expr)

    dof = int(sketch.solve())
    if dof != 0 or not bool(sketch.FullyConstrained):
        raise WalterRpcError(
            "SKETCH_CONFLICT",
            f"Captive nut sketch {sketch.Name!r} failed to reach DoF=0 (got {dof})",
            data={"sketch_name": sketch.Name, "dof": dof},
        )


def _remaining_depth_along_cut(
    body: Any,
    support_obj: Any,
    reversed_cut: bool,
    cut_start_offset: float,
) -> float:
    placement = support_obj.Placement
    origin = placement.Base
    normal = placement.Rotation.multVec(App.Vector(0.0, 0.0, 1.0))
    cut_dir = normal if reversed_cut else App.Vector(-normal.x, -normal.y, -normal.z)
    bbox = body.Shape.BoundBox
    xs = (bbox.XMin, bbox.XMax)
    ys = (bbox.YMin, bbox.YMax)
    zs = (bbox.ZMin, bbox.ZMax)
    max_proj = max(
        (App.Vector(x, y, z) - origin).dot(cut_dir)
        for x in xs
        for y in ys
        for z in zs
    )
    return max(0.0, max_proj - cut_start_offset)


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
    body = _resolve_body(document, params["body_name"])
    support_name = _validate_support_plane(
        document, body, params.get("support_name", "XY_Plane")
    )

    raw_center = params["center"]
    if not isinstance(raw_center, list) or len(raw_center) != 2:
        raise WalterRpcError("INVALID_REQUEST", "center must be a [x, y] pair")
    center_x = _finite_number(raw_center[0], "center[0]")
    center_y = _finite_number(raw_center[1], "center[1]")

    nut_type = params.get("nut_type", "hex_din934")
    if nut_type not in _NUT_SPECS:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Unsupported nut_type {nut_type!r}",
            data={"supported": sorted(_NUT_SPECS)},
        )
    thread_size = params["thread_size"]
    nut_table = _NUT_SPECS[nut_type]
    if thread_size not in nut_table:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Unsupported thread_size {thread_size!r}",
            data={"supported": sorted(nut_table)},
        )

    nominal_bolt_dia, across_flats_mm, nut_thickness_mm = nut_table[thread_size]
    xy_clearance_mm = _finite_number(
        params.get("xy_clearance_mm", 0.2), "xy_clearance_mm", non_negative=True
    )
    z_clearance_mm = _finite_number(
        params.get("z_clearance_mm", 0.2), "z_clearance_mm", non_negative=True
    )
    pocket_af = across_flats_mm + 2.0 * xy_clearance_mm
    pocket_depth_mm = (
        _finite_number(params["pocket_depth_mm"], "pocket_depth_mm", positive=True)
        if "pocket_depth_mm" in params
        else nut_thickness_mm + z_clearance_mm
    )
    side_slot = bool(params.get("side_slot", False))
    circumradius = pocket_af / math.sqrt(3.0)
    default_slot_len = pocket_af * 1.5
    slot_length_mm = (
        _finite_number(params["slot_length_mm"], "slot_length_mm", positive=True)
        if "slot_length_mm" in params
        else default_slot_len
    )
    if side_slot and slot_length_mm <= circumradius:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "slot_length_mm must exceed the nut circumradius when side_slot is true",
            data={"slot_length_mm": slot_length_mm, "circumradius_mm": circumradius},
        )

    slot_offset_z_mm = _finite_number(
        params.get("slot_offset_z_mm", 0.0), "slot_offset_z_mm"
    )
    rotation_deg = _finite_number(params.get("rotation_deg", 0.0), "rotation_deg")
    sacrificial_bridge_mm = _finite_number(
        params.get("sacrificial_bridge_mm", 0.2),
        "sacrificial_bridge_mm",
        non_negative=True,
    )
    bolt_clearance_mm = _finite_number(
        params.get("bolt_clearance_mm", 0.3), "bolt_clearance_mm", non_negative=True
    )
    reversed_cut = bool(params.get("reversed", False))

    varset_name = params.get("varset_name", "CaptiveNutParameters")
    pocket_name = params.get("pocket_name", "CaptiveNutPocket")
    sketch_name = params.get("sketch_name", "CaptiveNutSketch")
    bolt_pocket_name = params.get("bolt_pocket_name", "CaptiveNutBoltPocket")
    slot_datum_name = f"{pocket_name}SlotDatum"
    bolt_datum_name = f"{bolt_pocket_name}Datum"
    bolt_sketch_name = f"{bolt_pocket_name}Sketch"

    candidate_names = [varset_name, pocket_name, sketch_name]
    if abs(slot_offset_z_mm) > 1e-9:
        candidate_names.append(slot_datum_name)

    explicit_bolt_depth = "bolt_hole_depth_mm" in params
    if explicit_bolt_depth:
        bolt_hole_depth_mm = _finite_number(
            params["bolt_hole_depth_mm"], "bolt_hole_depth_mm", non_negative=True
        )
    else:
        support_for_depth = document.getObject(support_name)
        cut_start = pocket_depth_mm + sacrificial_bridge_mm
        if abs(slot_offset_z_mm) > 1e-9:
            effective_start = (
                slot_offset_z_mm + cut_start
                if reversed_cut
                else -slot_offset_z_mm + cut_start
            )
        else:
            effective_start = cut_start
        remaining = _remaining_depth_along_cut(
            body, support_for_depth, reversed_cut, effective_start
        )
        bolt_hole_depth_mm = remaining + 0.5 if remaining > 0.1 else 0.0

    create_bolt_pocket = bolt_hole_depth_mm > 0.0
    if create_bolt_pocket:
        candidate_names.extend([bolt_pocket_name, bolt_datum_name, bolt_sketch_name])

    existing = [name for name in candidate_names if document.getObject(name) is not None]
    if existing:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Captive nut object names must not already exist",
            data={"object_names": existing},
        )

    bolt_hole_dia = nominal_bolt_dia + bolt_clearance_mm
    varset_parameters: list[dict[str, Any]] = [
        {"name": "CenterX", "type": "length", "value": center_x},
        {"name": "CenterY", "type": "length", "value": center_y},
        {"name": "AcrossFlats", "type": "length", "value": across_flats_mm},
        {"name": "XYClearance", "type": "length", "value": xy_clearance_mm},
        {"name": "ZClearance", "type": "length", "value": z_clearance_mm},
        {
            "name": "PocketAcrossFlats",
            "type": "length",
            "value": pocket_af,
            "expression": f"{varset_name}.AcrossFlats + 2 * {varset_name}.XYClearance",
        },
        {
            "name": "PocketHalfFlat",
            "type": "length",
            "value": pocket_af / 2.0,
            "expression": f"{varset_name}.PocketAcrossFlats / 2",
        },
        {
            "name": "PocketCircumradius",
            "type": "length",
            "value": circumradius,
            "expression": f"{varset_name}.PocketAcrossFlats / sqrt(3)",
        },
        {"name": "NutThickness", "type": "length", "value": nut_thickness_mm},
        {"name": "PocketDepth", "type": "length", "value": pocket_depth_mm},
        {"name": "SlotLength", "type": "length", "value": slot_length_mm},
        {"name": "SlotOffsetZ", "type": "length", "value": slot_offset_z_mm},
        {"name": "RotationDeg", "type": "angle", "value": rotation_deg},
        {"name": "SacrificialBridge", "type": "length", "value": sacrificial_bridge_mm},
        {"name": "NominalBoltDiameter", "type": "length", "value": nominal_bolt_dia},
        {"name": "BoltClearance", "type": "length", "value": bolt_clearance_mm},
        {
            "name": "BoltHoleDiameter",
            "type": "length",
            "value": bolt_hole_dia,
            "expression": f"{varset_name}.NominalBoltDiameter + {varset_name}.BoltClearance",
        },
        {"name": "BoltHoleDepth", "type": "length", "value": max(bolt_hole_depth_mm, 0.0)},
    ]

    execute_modeling(
        "create_varset",
        {
            "varset_name": varset_name,
            "label": f"{thread_size} {nut_type} Captive Nut Parameters",
            "parameters": varset_parameters,
        },
        document,
    )

    pocket_support_name = support_name
    if abs(slot_offset_z_mm) > 1e-9:
        execute_modeling(
            "add_datum_plane",
            {
                "body_name": body.Name,
                "object_name": slot_datum_name,
                "label": f"{thread_size} Nut Slot Datum",
                "support_name": support_name,
                "offset_z": slot_offset_z_mm,
                "offset_expression": f"{varset_name}.SlotOffsetZ",
            },
            document,
        )
        pocket_support_name = slot_datum_name

    execute_modeling(
        "create_sketch",
        {
            "body_name": body.Name,
            "object_name": sketch_name,
            "label": f"{thread_size} Captive Nut Sketch",
            "support_name": pocket_support_name,
        },
        document,
    )
    nut_sketch = document.getObject(sketch_name)
    nut_sketch.AttachmentOffset = App.Placement(
        App.Vector(center_x, center_y, 0.0),
        App.Rotation(App.Vector(0.0, 0.0, 1.0), rotation_deg),
    )
    nut_sketch.setExpression("AttachmentOffset.Base.x", f"{varset_name}.CenterX")
    nut_sketch.setExpression("AttachmentOffset.Base.y", f"{varset_name}.CenterY")
    if abs(rotation_deg) > 1e-9:
        nut_sketch.setExpression("AttachmentOffset.Rotation.Angle", f"{varset_name}.RotationDeg")

    vertices = _polygon_vertices(nut_type, side_slot, pocket_af, slot_length_mm)
    _constrain_polygon_sketch(nut_sketch, varset_name, vertices)

    try:
        execute_modeling(
            "add_pocket",
            {
                "body_name": body.Name,
                "sketch_name": sketch_name,
                "object_name": pocket_name,
                "label": f"{thread_size} Captive Nut Pocket",
                "length": pocket_depth_mm,
                "length_expression": f"{varset_name}.PocketDepth",
            },
            document,
        )
    except WalterRpcError as exc:
        if exc.error_code == "RECOMPUTE_FAILED" and (
            exc.data.get("solid_count", 1) != 1 or len(body.Shape.Solids) != 1
        ):
            raise WalterRpcError(
                "MULTI_SOLID_VIOLATION",
                "Captive nut pocket split the body into multiple solids",
                data={"body_name": body.Name, "solid_count": len(body.Shape.Solids)},
            ) from exc
        raise

    nut_pocket = document.getObject(pocket_name)
    nut_pocket.Reversed = reversed_cut
    document.recompute()
    if "Error" in list(nut_pocket.State):
        raise WalterRpcError(
            "RECOMPUTE_FAILED",
            f"Captive nut pocket {nut_pocket.Name!r} failed to recompute",
            data={"object_name": nut_pocket.Name, "state": list(nut_pocket.State)},
        )

    created_bolt_pocket = ""
    if create_bolt_pocket:
        sign = "" if reversed_cut else "-"
        offset_expr = (
            f"{sign}({varset_name}.PocketDepth + {varset_name}.SacrificialBridge)"
            if sacrificial_bridge_mm > 0.0
            else f"{sign}{varset_name}.PocketDepth"
        )
        offset_val = (
            (pocket_depth_mm + sacrificial_bridge_mm)
            if reversed_cut
            else -(pocket_depth_mm + sacrificial_bridge_mm)
        )
        execute_modeling(
            "add_datum_plane",
            {
                "body_name": body.Name,
                "object_name": bolt_datum_name,
                "label": f"{thread_size} Bolt Clearance Datum",
                "support_name": pocket_support_name,
                "offset_z": offset_val,
                "offset_expression": offset_expr,
            },
            document,
        )
        execute_modeling(
            "create_sketch",
            {
                "body_name": body.Name,
                "object_name": bolt_sketch_name,
                "label": f"{thread_size} Bolt Clearance Sketch",
                "support_name": bolt_datum_name,
            },
            document,
        )
        execute_modeling(
            "add_sketch_geometry_and_constraints",
            {
                "object_name": bolt_sketch_name,
                "geometry": [
                    {
                        "type": "circle",
                        "center": [center_x, center_y],
                        "radius": bolt_hole_dia / 2.0,
                    }
                ],
                "constraints": [
                    {
                        "type": "distance_x",
                        "geometry": 0,
                        "position": 3,
                        "value": center_x,
                        "name": "BoltCenterX",
                        "expression": f"{varset_name}.CenterX",
                    },
                    {
                        "type": "distance_y",
                        "geometry": 0,
                        "position": 3,
                        "value": center_y,
                        "name": "BoltCenterY",
                        "expression": f"{varset_name}.CenterY",
                    },
                    {
                        "type": "diameter",
                        "geometry": 0,
                        "value": bolt_hole_dia,
                        "name": "BoltHoleDiameter",
                        "expression": f"{varset_name}.BoltHoleDiameter",
                    },
                ],
            },
            document,
        )
        execute_modeling(
            "add_pocket",
            {
                "body_name": body.Name,
                "sketch_name": bolt_sketch_name,
                "object_name": bolt_pocket_name,
                "label": f"{thread_size} Bolt Clearance Pocket",
                "length": bolt_hole_depth_mm,
                "length_expression": f"{varset_name}.BoltHoleDepth",
            },
            document,
        )
        bolt_pocket = document.getObject(bolt_pocket_name)
        bolt_pocket.Reversed = reversed_cut
        document.recompute()
        if "Error" in list(bolt_pocket.State):
            raise WalterRpcError(
                "RECOMPUTE_FAILED",
                f"Bolt clearance pocket {bolt_pocket.Name!r} failed to recompute",
                data={"object_name": bolt_pocket.Name, "state": list(bolt_pocket.State)},
            )
        created_bolt_pocket = bolt_pocket.Name

    _check_body_integrity(body, "captive_nut_pocket")

    return {
        "body_name": body.Name,
        "varset_name": varset_name,
        "pocket_name": pocket_name,
        "bolt_pocket_name": created_bolt_pocket,
        "across_flats_mm": round(across_flats_mm, 4),
        "pocket_across_flats_mm": round(pocket_af, 4),
        "nut_thickness_mm": round(nut_thickness_mm, 4),
        "pocket_depth_mm": round(pocket_depth_mm, 4),
        "sacrificial_bridge_mm": round(sacrificial_bridge_mm, 4),
        "side_slot": side_slot,
        "fully_constrained": True,
        "bop_valid": True,
    }
