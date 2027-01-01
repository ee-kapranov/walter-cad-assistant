"""Create native, VarSet-driven FDM-printable parametric helix threads."""

from __future__ import annotations

import math
from typing import Any

import FreeCAD

from walter_bridge.modeling import execute_modeling
from walter_bridge.protocol import WalterRpcError

# Coarse metric FDM-printable presets: thread_size -> (nominal_diameter_mm, default_pitch_mm)
_THREAD_SPECS: dict[str, tuple[float, float]] = {
    "M6": (6.0, 1.25),
    "M8": (8.0, 1.5),
    "M10": (10.0, 1.75),
    "M12": (12.0, 2.0),
    "M14": (14.0, 2.0),
    "M16": (16.0, 2.0),
    "M18": (18.0, 2.5),
    "M20": (20.0, 2.5),
    "M22": (22.0, 2.5),
    "M24": (24.0, 3.0),
    "M27": (27.0, 3.0),
    "M30": (30.0, 3.5),
}

_MIN_DIAMETER_MM = 6.0
_MAX_DIAMETER_MM = 30.0
_MIN_PITCH_MM = 1.25
_MIN_CREST_FLAT_MM = 0.2
_MIN_TURN_GAP_MM = 0.04
_MIN_FLANK_ANGLE_DEG = 15.0
_MAX_FLANK_ANGLE_DEG = 60.0
_RECOMMENDED_MAX_FLANK_DEG = 45.0
_MIN_ROOT_OVERLAP_MM = 0.05
_MAX_ROOT_OVERLAP_MM = 1.0
_SEAM_TOLERANCE_DEG = 1.0
_SEAM_OFFSET_DEG = 15.0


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


def _boolean_param(params: dict[str, Any], name: str, default: bool) -> bool:
    if name not in params:
        return default
    value = params[name]
    if not isinstance(value, bool):
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be a boolean")
    return value


def _non_empty_name(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be a non-empty string")
    return value.strip()


def _resolve_body(document: Any, body_name: str) -> Any:
    body = document.getObject(body_name)
    if body is None or body.TypeId != "PartDesign::Body":
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {body_name!r} must be a PartDesign::Body",
            data={"body_name": body_name},
        )
    return body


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


def _profile_sketch_payload(
    sketch_name: str,
    varset_name: str,
    inner_radius: float,
    outer_radius: float,
    z_bottom_root: float,
    z_bottom_crest: float,
    z_top_crest: float,
    z_top_root: float,
) -> dict[str, Any]:
    geometry = [
        {
            "type": "line",
            "start": [inner_radius, z_bottom_root],
            "end": [outer_radius, z_bottom_crest],
        },
        {
            "type": "line",
            "start": [outer_radius, z_bottom_crest],
            "end": [outer_radius, z_top_crest],
        },
        {
            "type": "line",
            "start": [outer_radius, z_top_crest],
            "end": [inner_radius, z_top_root],
        },
        {
            "type": "line",
            "start": [inner_radius, z_top_root],
            "end": [inner_radius, z_bottom_root],
        },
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
        {"type": "vertical", "geometry": 1},
        {"type": "vertical", "geometry": 3},
        {
            "type": "distance_x",
            "geometry": 3,
            "position": 1,
            "value": inner_radius,
            "name": "ProfileInnerRadius",
            "expression": f"{varset_name}.ProfileInnerRadius",
        },
        {
            "type": "distance_x",
            "geometry": 1,
            "position": 1,
            "value": outer_radius,
            "name": "ProfileOuterRadius",
            "expression": f"{varset_name}.ProfileOuterRadius",
        },
        {
            "type": "distance_y",
            "geometry": 0,
            "position": 1,
            "value": z_bottom_root,
            "name": "ProfileZBottomRoot",
            "expression": f"{varset_name}.ProfileZBottomRoot * 1 mm",
        },
        {
            "type": "distance_y",
            "geometry": 1,
            "position": 1,
            "value": z_bottom_crest,
            "name": "ProfileZBottomCrest",
            "expression": f"{varset_name}.ProfileZBottomCrest * 1 mm",
        },
        {
            "type": "distance_y",
            "geometry": 1,
            "position": 2,
            "value": z_top_crest,
            "name": "ProfileZTopCrest",
            "expression": f"{varset_name}.ProfileZTopCrest * 1 mm",
        },
        {
            "type": "distance_y",
            "geometry": 2,
            "position": 2,
            "value": z_top_root,
            "name": "ProfileZTopRoot",
            "expression": f"{varset_name}.ProfileZTopRoot * 1 mm",
        },
    ]
    return {
        "object_name": sketch_name,
        "geometry": geometry,
        "constraints": constraints,
    }


def _resolve_thread_dimensions(params: dict[str, Any]) -> tuple[str | None, float, float]:
    has_size = "thread_size" in params
    has_dia = "nominal_diameter_mm" in params
    thread_size: str | None = params["thread_size"] if has_size else None

    if has_size and thread_size not in _THREAD_SPECS:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Unsupported thread_size {thread_size!r}",
            data={"supported": sorted(_THREAD_SPECS)},
        )

    if not has_size and not has_dia:
        thread_size = "M16"

    if thread_size is not None:
        preset_dia, preset_pitch = _THREAD_SPECS[thread_size]
    else:
        preset_dia, preset_pitch = 16.0, 2.0

    nominal_diameter_mm = (
        _finite_number(params["nominal_diameter_mm"], "nominal_diameter_mm", positive=True)
        if has_dia
        else preset_dia
    )
    if nominal_diameter_mm < _MIN_DIAMETER_MM - 1e-9 or (
        nominal_diameter_mm > _MAX_DIAMETER_MM + 1e-9
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            (
                f"nominal_diameter_mm ({nominal_diameter_mm} mm) must be within "
                f"[{_MIN_DIAMETER_MM}, {_MAX_DIAMETER_MM}] mm"
            ),
            data={"nominal_diameter_mm": nominal_diameter_mm},
        )

    pitch_mm = (
        _finite_number(params["pitch_mm"], "pitch_mm", positive=True)
        if "pitch_mm" in params
        else preset_pitch
    )
    if pitch_mm < _MIN_PITCH_MM - 1e-9:
        raise WalterRpcError(
            "INVALID_REQUEST",
            (
                f"pitch_mm ({pitch_mm} mm) is below FDM printable minimum "
                f"{_MIN_PITCH_MM} mm (0.4 mm nozzle)"
            ),
            data={"pitch_mm": pitch_mm, "min_pitch_mm": _MIN_PITCH_MM},
        )
    return thread_size, nominal_diameter_mm, pitch_mm


def run(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    body_name = _non_empty_name(params["body_name"], "body_name")
    body = _resolve_body(document, body_name)

    thread_type = params["thread_type"]
    if thread_type not in ("external", "internal"):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"thread_type must be 'external' or 'internal', got {thread_type!r}",
            data={"thread_type": thread_type},
        )

    if document.getObject("XZ_Plane") is None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Origin plane 'XZ_Plane' was not found in document",
        )

    thread_size, nominal_diameter_mm, pitch_mm = _resolve_thread_dimensions(params)
    length_mm = _finite_number(params["length_mm"], "length_mm", positive=True)
    if length_mm < pitch_mm - 1e-9:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"length_mm ({length_mm} mm) must be at least one pitch ({pitch_mm} mm)",
            data={"length_mm": length_mm, "pitch_mm": pitch_mm},
        )

    crest_flat_mm = (
        _finite_number(params["crest_flat_mm"], "crest_flat_mm", positive=True)
        if "crest_flat_mm" in params
        else 0.4
    )
    if crest_flat_mm < _MIN_CREST_FLAT_MM - 1e-9:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"crest_flat_mm ({crest_flat_mm} mm) must be at least {_MIN_CREST_FLAT_MM} mm",
            data={"crest_flat_mm": crest_flat_mm},
        )

    turn_gap_mm = (
        _finite_number(params["turn_gap_mm"], "turn_gap_mm", non_negative=True)
        if "turn_gap_mm" in params
        else 0.06
    )
    if turn_gap_mm < _MIN_TURN_GAP_MM - 1e-9:
        raise WalterRpcError(
            "INVALID_REQUEST",
            (
                f"turn_gap_mm ({turn_gap_mm} mm) is below OCCT seam-free minimum "
                f"{_MIN_TURN_GAP_MM} mm"
            ),
            data={"turn_gap_mm": turn_gap_mm, "min_turn_gap_mm": _MIN_TURN_GAP_MM},
        )

    flank_angle_deg = (
        _finite_number(params["flank_angle_deg"], "flank_angle_deg", positive=True)
        if "flank_angle_deg" in params
        else 45.0
    )
    if flank_angle_deg < _MIN_FLANK_ANGLE_DEG - 1e-9 or (
        flank_angle_deg > _MAX_FLANK_ANGLE_DEG + 1e-9
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            (
                f"flank_angle_deg ({flank_angle_deg}) must be within "
                f"[{_MIN_FLANK_ANGLE_DEG}, {_MAX_FLANK_ANGLE_DEG}] degrees"
            ),
            data={"flank_angle_deg": flank_angle_deg},
        )

    default_clearance = 0.0 if thread_type == "external" else 0.25
    clearance_mm = (
        _finite_number(params["clearance_mm"], "clearance_mm", non_negative=True)
        if "clearance_mm" in params
        else default_clearance
    )

    requested_phase_deg = (
        _finite_number(params["phase_angle_deg"], "phase_angle_deg")
        if "phase_angle_deg" in params
        else _SEAM_OFFSET_DEG
    )
    effective_phase_deg = requested_phase_deg
    seam_offset_applied = False
    phase_mod = effective_phase_deg % 180.0
    if phase_mod <= _SEAM_TOLERANCE_DEG or phase_mod >= 180.0 - _SEAM_TOLERANCE_DEG:
        effective_phase_deg = requested_phase_deg + _SEAM_OFFSET_DEG
        seam_offset_applied = True

    if "center" in params:
        raw_center = params["center"]
        if not isinstance(raw_center, list) or len(raw_center) != 2:
            raise WalterRpcError("INVALID_REQUEST", "center must be a [x, y] pair")
        center_x = _finite_number(raw_center[0], "center[0]")
        center_y = _finite_number(raw_center[1], "center[1]")
    else:
        center_x = 0.0
        center_y = 0.0

    z_start_mm = (
        _finite_number(params["z_start_mm"], "z_start_mm")
        if "z_start_mm" in params
        else 0.0
    )
    left_handed = _boolean_param(params, "left_handed", False)
    reversed_flag = _boolean_param(params, "reversed", False)
    extend_ends = _boolean_param(params, "extend_ends", thread_type == "internal")

    root_overlap_mm = (
        _finite_number(params["root_overlap_mm"], "root_overlap_mm", positive=True)
        if "root_overlap_mm" in params
        else 0.2
    )
    if root_overlap_mm < _MIN_ROOT_OVERLAP_MM - 1e-9 or (
        root_overlap_mm > _MAX_ROOT_OVERLAP_MM + 1e-9
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            (
                f"root_overlap_mm ({root_overlap_mm} mm) must be within "
                f"[{_MIN_ROOT_OVERLAP_MM}, {_MAX_ROOT_OVERLAP_MM}] mm"
            ),
            data={"root_overlap_mm": root_overlap_mm},
        )

    half_root_width = (pitch_mm - turn_gap_mm) / 2.0
    half_crest_width = crest_flat_mm / 2.0
    if half_root_width - half_crest_width < 0.05:
        raise WalterRpcError(
            "INVALID_REQUEST",
            (
                f"pitch_mm ({pitch_mm} mm) is too small for crest_flat_mm "
                f"({crest_flat_mm} mm) and turn_gap_mm ({turn_gap_mm} mm)"
            ),
            data={
                "pitch_mm": pitch_mm,
                "crest_flat_mm": crest_flat_mm,
                "turn_gap_mm": turn_gap_mm,
            },
        )

    flank_tan = math.tan(math.radians(flank_angle_deg))
    thread_depth_mm = (half_root_width - half_crest_width) * flank_tan
    if thread_type == "external":
        major_radius_mm = nominal_diameter_mm / 2.0 - clearance_mm
    else:
        major_radius_mm = nominal_diameter_mm / 2.0 + clearance_mm
    minor_radius_mm = major_radius_mm - thread_depth_mm

    if minor_radius_mm <= root_overlap_mm + 0.5:
        raise WalterRpcError(
            "INVALID_REQUEST",
            (
                f"Computed minor radius ({minor_radius_mm:.3f} mm) is too small "
                f"for root_overlap_mm ({root_overlap_mm} mm)"
            ),
            data={
                "nominal_diameter_mm": nominal_diameter_mm,
                "thread_depth_mm": thread_depth_mm,
                "minor_radius_mm": minor_radius_mm,
                "root_overlap_mm": root_overlap_mm,
            },
        )

    varset_name = _non_empty_name(
        params.get("varset_name", "HelixThreadParameters"), "varset_name"
    )
    plane_name = _non_empty_name(
        params.get("plane_name", "HelixThreadPlane"), "plane_name"
    )
    sketch_name = _non_empty_name(
        params.get("sketch_name", "HelixThreadProfile"), "sketch_name"
    )
    feature_name = _non_empty_name(
        params.get("feature_name", "HelixThreadFeature"), "feature_name"
    )

    object_names = (varset_name, plane_name, sketch_name, feature_name)
    existing = [name for name in object_names if document.getObject(name) is not None]
    if existing:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Helix thread object names must not already exist",
            data={"object_names": existing},
        )

    profile_inner_radius = minor_radius_mm - root_overlap_mm
    profile_outer_radius = major_radius_mm
    if extend_ends:
        profile_z_center = z_start_mm - 0.5 * pitch_mm
        sweep_height_mm = length_mm + 2.0 * pitch_mm
        sweep_expr_suffix = "ThreadLength + 2 * {vs}.Pitch"
        z_center_expr = f"{varset_name}.ZStart - 0.5 * {varset_name}.Pitch / 1 mm"
    else:
        profile_z_center = z_start_mm + 0.5 * pitch_mm
        sweep_height_mm = length_mm
        sweep_expr_suffix = "ThreadLength"
        z_center_expr = f"{varset_name}.ZStart + 0.5 * {varset_name}.Pitch / 1 mm"

    z_bottom_root = profile_z_center - half_root_width
    z_bottom_crest = profile_z_center - half_crest_width
    z_top_crest = profile_z_center + half_crest_width
    z_top_root = profile_z_center + half_root_width

    warnings: list[dict[str, Any]] = []
    if flank_angle_deg > _RECOMMENDED_MAX_FLANK_DEG + 1e-9:
        warnings.append(
            {
                "code": "FDM_OVERHANG_WARNING",
                "message": (
                    f"flank_angle_deg ({flank_angle_deg} deg from vertical) exceeds "
                    f"recommended FDM overhang limit of {_RECOMMENDED_MAX_FLANK_DEG} deg"
                ),
                "flank_angle_deg": flank_angle_deg,
                "recommended_max_deg": _RECOMMENDED_MAX_FLANK_DEG,
            }
        )
    if seam_offset_applied:
        warnings.append(
            {
                "code": "SEAM_PHASE_ADJUSTED",
                "message": (
                    f"phase_angle_deg ({requested_phase_deg} deg) aligns with the OCCT "
                    f"cylinder seam; shifted to {effective_phase_deg} deg"
                ),
                "requested_phase_deg": requested_phase_deg,
                "effective_phase_deg": effective_phase_deg,
            }
        )

    major_expr = (
        f"{varset_name}.NominalDiameter / 2 - {varset_name}.Clearance"
        if thread_type == "external"
        else f"{varset_name}.NominalDiameter / 2 + {varset_name}.Clearance"
    )
    label_prefix = thread_size if thread_size is not None else f"D{nominal_diameter_mm:g}"
    varset_parameters: list[dict[str, Any]] = [
        {"name": "NominalDiameter", "type": "length", "value": nominal_diameter_mm},
        {"name": "Pitch", "type": "length", "value": pitch_mm},
        {"name": "ThreadLength", "type": "length", "value": length_mm},
        {"name": "TurnGap", "type": "length", "value": turn_gap_mm},
        {"name": "CrestFlat", "type": "length", "value": crest_flat_mm},
        {"name": "Clearance", "type": "length", "value": clearance_mm},
        {"name": "RootOverlap", "type": "length", "value": root_overlap_mm},
        {"name": "FlankTan", "type": "float", "value": flank_tan},
        {"name": "CenterX", "type": "float", "value": center_x},
        {"name": "CenterY", "type": "float", "value": center_y},
        {"name": "ZStart", "type": "float", "value": z_start_mm},
        {
            "name": "HalfRootWidth",
            "type": "length",
            "value": half_root_width,
            "expression": f"({varset_name}.Pitch - {varset_name}.TurnGap) / 2",
        },
        {
            "name": "HalfCrestWidth",
            "type": "length",
            "value": half_crest_width,
            "expression": f"{varset_name}.CrestFlat / 2",
        },
        {
            "name": "ThreadDepth",
            "type": "length",
            "value": thread_depth_mm,
            "expression": (
                f"({varset_name}.HalfRootWidth - {varset_name}.HalfCrestWidth) "
                f"* {varset_name}.FlankTan"
            ),
        },
        {
            "name": "MajorRadius",
            "type": "length",
            "value": major_radius_mm,
            "expression": major_expr,
        },
        {
            "name": "MinorRadius",
            "type": "length",
            "value": minor_radius_mm,
            "expression": f"{varset_name}.MajorRadius - {varset_name}.ThreadDepth",
        },
        {
            "name": "ProfileInnerRadius",
            "type": "length",
            "value": profile_inner_radius,
            "expression": f"{varset_name}.MinorRadius - {varset_name}.RootOverlap",
        },
        {
            "name": "ProfileOuterRadius",
            "type": "length",
            "value": profile_outer_radius,
            "expression": f"{varset_name}.MajorRadius",
        },
        {
            "name": "SweepHeight",
            "type": "length",
            "value": sweep_height_mm,
            "expression": f"{varset_name}.{sweep_expr_suffix.format(vs=varset_name)}",
        },
        {
            "name": "ProfileZCenter",
            "type": "float",
            "value": profile_z_center,
            "expression": z_center_expr,
        },
        {
            "name": "ProfileZBottomRoot",
            "type": "float",
            "value": z_bottom_root,
            "expression": (
                f"{varset_name}.ProfileZCenter - {varset_name}.HalfRootWidth / 1 mm"
            ),
        },
        {
            "name": "ProfileZBottomCrest",
            "type": "float",
            "value": z_bottom_crest,
            "expression": (
                f"{varset_name}.ProfileZCenter - {varset_name}.HalfCrestWidth / 1 mm"
            ),
        },
        {
            "name": "ProfileZTopCrest",
            "type": "float",
            "value": z_top_crest,
            "expression": (
                f"{varset_name}.ProfileZCenter + {varset_name}.HalfCrestWidth / 1 mm"
            ),
        },
        {
            "name": "ProfileZTopRoot",
            "type": "float",
            "value": z_top_root,
            "expression": (
                f"{varset_name}.ProfileZCenter + {varset_name}.HalfRootWidth / 1 mm"
            ),
        },
    ]

    execute_modeling(
        "create_varset",
        {
            "varset_name": varset_name,
            "label": f"{label_prefix} {thread_type.title()} Helix Thread Parameters",
            "parameters": varset_parameters,
        },
        document,
    )

    # TNP-safe datum plane attached to Origin XZ_Plane; Z offset lives strictly in the sketch.
    plane = body.newObject("PartDesign::Plane", plane_name)
    plane.Label = f"{label_prefix} Helix Profile Plane"
    plane.AttachmentSupport = [(document.getObject("XZ_Plane"), "")]
    plane.MapMode = "FlatFace"
    plane.AttachmentOffset = FreeCAD.Placement(
        FreeCAD.Vector(center_x, 0.0, -center_y),
        FreeCAD.Rotation(FreeCAD.Vector(0.0, 1.0, 0.0), effective_phase_deg),
    )
    plane.setExpression("AttachmentOffset.Base.x", f"{varset_name}.CenterX * 1 mm")
    plane.setExpression("AttachmentOffset.Base.z", f"-{varset_name}.CenterY * 1 mm")
    plane.Visibility = False
    document.recompute()

    execute_modeling(
        "create_sketch",
        {
            "body_name": body.Name,
            "object_name": sketch_name,
            "label": f"{label_prefix} Helix Profile Sketch",
            "support_name": plane_name,
        },
        document,
    )
    constrained = execute_modeling(
        "add_sketch_geometry_and_constraints",
        _profile_sketch_payload(
            sketch_name,
            varset_name,
            profile_inner_radius,
            profile_outer_radius,
            z_bottom_root,
            z_bottom_crest,
            z_top_crest,
            z_top_root,
        ),
        document,
    )

    sketch = document.getObject(sketch_name)
    feature_type = (
        "PartDesign::AdditiveHelix"
        if thread_type == "external"
        else "PartDesign::SubtractiveHelix"
    )
    helix = body.newObject(feature_type, feature_name)
    helix.Label = f"{label_prefix} {thread_type.title()} Helix Thread"
    helix.Profile = sketch
    helix.ReferenceAxis = (sketch, ["V_Axis"])
    helix.Mode = 0
    helix.Pitch = pitch_mm
    helix.setExpression("Pitch", f"{varset_name}.Pitch")
    helix.Height = sweep_height_mm
    helix.setExpression("Height", f"{varset_name}.SweepHeight")
    helix.LeftHanded = left_handed
    helix.Reversed = reversed_flag
    body.Tip = helix
    sketch.Visibility = False
    document.recompute()

    if "Error" in list(helix.State):
        raise WalterRpcError(
            "RECOMPUTE_FAILED",
            f"Helix thread feature {helix.Name!r} failed to recompute",
            data={"object_name": helix.Name, "state": list(helix.State)},
        )

    _check_body_integrity(body, "parametric_helix_thread")

    return {
        "body_name": body.Name,
        "varset_name": varset_name,
        "plane_name": plane_name,
        "sketch_name": sketch_name,
        "feature_name": feature_name,
        "created_features": [feature_name],
        "thread_type": thread_type,
        "thread_size": thread_size,
        "nominal_diameter_mm": round(nominal_diameter_mm, 4),
        "pitch_mm": round(pitch_mm, 4),
        "length_mm": round(length_mm, 4),
        "sweep_height_mm": round(sweep_height_mm, 4),
        "major_diameter_mm": round(2.0 * major_radius_mm, 4),
        "minor_diameter_mm": round(2.0 * minor_radius_mm, 4),
        "thread_depth_mm": round(thread_depth_mm, 4),
        "crest_flat_mm": round(crest_flat_mm, 4),
        "turn_gap_mm": round(turn_gap_mm, 4),
        "flank_angle_deg": round(flank_angle_deg, 4),
        "clearance_mm": round(clearance_mm, 4),
        "requested_phase_deg": round(requested_phase_deg, 4),
        "effective_phase_deg": round(effective_phase_deg, 4),
        "seam_offset_applied": seam_offset_applied,
        "left_handed": left_handed,
        "reversed": reversed_flag,
        "extend_ends": extend_ends,
        "fully_constrained": bool(constrained["sketch"]["fully_constrained"]),
        "bop_valid": True,
        "warnings": warnings,
    }
