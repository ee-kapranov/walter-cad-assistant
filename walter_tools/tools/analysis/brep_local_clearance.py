"""Read-only local B-Rep clearance, Z-slice, and protrusion inspection."""

from __future__ import annotations

from typing import Any

import FreeCAD as App
import Part

from walter_bridge.analysis import world_shape_copy
from walter_bridge.protocol import WalterRpcError


def _has_topology(shape: Any) -> bool:
    return (
        shape is not None
        and not shape.isNull()
        and bool(shape.Solids or shape.Faces or shape.Edges)
    )


def _safe_volume(shape: Any) -> float:
    if shape is None or shape.isNull() or not shape.Solids:
        return 0.0
    return float(shape.Volume)


def _validate_z_range(raw: Any) -> tuple[float, float] | None:
    if raw is None:
        return None
    if not isinstance(raw, list) or len(raw) != 2:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "z_range must be null or a two-element [z_min, z_max] array",
        )
    z_lo, z_hi = raw[0], raw[1]
    if (
        isinstance(z_lo, bool)
        or isinstance(z_hi, bool)
        or not isinstance(z_lo, (int, float))
        or not isinstance(z_hi, (int, float))
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "z_range bounds must be numbers",
        )
    z_min = float(z_lo)
    z_max = float(z_hi)
    if z_max <= z_min:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "z_range requires z_max > z_min",
            data={"z_range": [z_min, z_max]},
        )
    return (z_min, z_max)


def _sample_z_levels(z_lo: float, z_hi: float, slice_count: int) -> list[float]:
    span = z_hi - z_lo
    if span <= 0.0 or slice_count <= 1:
        return [0.5 * (z_lo + z_hi)]
    margin = min(0.05 * span, 0.25)
    inner_lo = z_lo + margin
    inner_hi = z_hi - margin
    if inner_hi <= inner_lo:
        return [0.5 * (z_lo + z_hi)]
    step = (inner_hi - inner_lo) / float(slice_count - 1)
    return [inner_lo + step * float(index) for index in range(slice_count)]


def _slice_pair_at_z(src_roi: Any, tgt_roi: Any, z: float) -> dict[str, Any]:
    normal = App.Vector(0.0, 0.0, 1.0)
    src_wires = src_roi.slice(normal, z)
    tgt_wires = tgt_roi.slice(normal, z)
    local_min_distance: float | None = None
    x_max_delta: float | None = None
    y_max_delta: float | None = None
    if src_wires and tgt_wires:
        src_comp = Part.Compound(src_wires)
        tgt_comp = Part.Compound(tgt_wires)
        dist, _pairs, _info = src_comp.distToShape(tgt_comp)
        local_min_distance = round(float(dist), 6)
        x_max_delta = round(float(src_comp.BoundBox.XMax - tgt_comp.BoundBox.XMax), 6)
        y_max_delta = round(float(src_comp.BoundBox.YMax - tgt_comp.BoundBox.YMax), 6)
    return {
        "z": round(float(z), 6),
        "source_wire_count": len(src_wires),
        "target_wire_count": len(tgt_wires),
        "local_min_distance_mm": local_min_distance,
        "x_max_delta_mm": x_max_delta,
        "y_max_delta_mm": y_max_delta,
    }


def run(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    """Compute local OpenCASCADE B-Rep clearance, Z-slices, and protrusion metrics."""
    source_name = params["source_object_name"]
    target_name = params["target_object_name"]
    if source_name == target_name:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "source_object_name and target_object_name must be distinct",
        )
    slice_count = params.get("slice_count", 5)
    if (
        isinstance(slice_count, bool)
        or not isinstance(slice_count, int)
        or slice_count < 1
        or slice_count > 25
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "slice_count must be an integer between 1 and 25",
        )
    protrusion_check = bool(params.get("protrusion_check", True))
    clearance_threshold_mm = float(params.get("clearance_threshold_mm", 0.15))
    if clearance_threshold_mm < 0.0:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "clearance_threshold_mm must be >= 0.0",
        )
    requested_z_range = _validate_z_range(params.get("z_range"))

    source_obj = document.getObject(source_name)
    if source_obj is None:
        raise WalterRpcError(
            "OBJECT_NOT_FOUND",
            f"Object {source_name!r} was not found",
            data={"object_name": source_name},
        )
    target_obj = document.getObject(target_name)
    if target_obj is None:
        raise WalterRpcError(
            "OBJECT_NOT_FOUND",
            f"Object {target_name!r} was not found",
            data={"object_name": target_name},
        )

    source_shape = world_shape_copy(source_obj)
    target_shape = world_shape_copy(target_obj)
    if not _has_topology(source_shape):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {source_name!r} has no valid B-Rep geometry",
            data={"object_name": source_name},
        )
    if not _has_topology(target_shape):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {target_name!r} has no valid B-Rep geometry",
            data={"object_name": target_name},
        )

    src_bb = source_shape.BoundBox
    tgt_bb = target_shape.BoundBox
    if requested_z_range is not None:
        z_lo, z_hi = requested_z_range
        x_min = min(src_bb.XMin, tgt_bb.XMin) - 10.0
        y_min = min(src_bb.YMin, tgt_bb.YMin) - 10.0
        dx = max(max(src_bb.XMax, tgt_bb.XMax) - min(src_bb.XMin, tgt_bb.XMin) + 20.0, 20.0)
        dy = max(max(src_bb.YMax, tgt_bb.YMax) - min(src_bb.YMin, tgt_bb.YMin) + 20.0, 20.0)
        clip_box = Part.makeBox(dx, dy, z_hi - z_lo, App.Vector(x_min, y_min, z_lo))
        src_roi = source_shape.common(clip_box)
        tgt_roi = target_shape.common(clip_box)
    else:
        overlap_lo = max(src_bb.ZMin, tgt_bb.ZMin)
        overlap_hi = min(src_bb.ZMax, tgt_bb.ZMax)
        if overlap_hi > overlap_lo:
            z_lo, z_hi = float(overlap_lo), float(overlap_hi)
        else:
            z_lo = float(min(src_bb.ZMin, tgt_bb.ZMin))
            z_hi = float(max(src_bb.ZMax, tgt_bb.ZMax))
        src_roi = source_shape
        tgt_roi = target_shape

    min_distance_mm: float | None = None
    closest_points: list[list[float]] | None = None
    interference_volume_mm3 = 0.0
    protrusion_volume_mm3: float | None = 0.0 if protrusion_check else None
    z_slices: list[dict[str, Any]] = []

    if _has_topology(src_roi) and _has_topology(tgt_roi):
        dist, point_pairs, _info = src_roi.distToShape(tgt_roi)
        min_distance_mm = round(float(dist), 6)
        if point_pairs:
            p1, p2 = point_pairs[0]
            closest_points = [
                [round(float(p1.x), 6), round(float(p1.y), 6), round(float(p1.z), 6)],
                [round(float(p2.x), 6), round(float(p2.y), 6), round(float(p2.z), 6)],
            ]
        interference_volume_mm3 = round(_safe_volume(src_roi.common(tgt_roi)), 6)
        if protrusion_check:
            protrusion_volume_mm3 = round(_safe_volume(src_roi.cut(tgt_roi)), 6)
        for z in _sample_z_levels(z_lo, z_hi, slice_count):
            z_slices.append(_slice_pair_at_z(src_roi, tgt_roi, z))

    vol_tol = 1e-3
    delta_tol = 1e-3
    has_local_exceedance = any(
        (
            entry["x_max_delta_mm"] is not None
            and entry["x_max_delta_mm"] > delta_tol
        )
        or (
            entry["y_max_delta_mm"] is not None
            and entry["y_max_delta_mm"] > delta_tol
        )
        for entry in z_slices
    )

    if (
        protrusion_check
        and interference_volume_mm3 > vol_tol
        and (protrusion_volume_mm3 or 0.0) > vol_tol
        and has_local_exceedance
    ):
        classification = "PROTRUSION"
    elif interference_volume_mm3 > vol_tol:
        classification = "INTERFERENCE"
    elif min_distance_mm is not None and min_distance_mm < clearance_threshold_mm:
        classification = "TANGENT_OR_ZERO_CLEARANCE_RISK"
    else:
        classification = "CLEAR"

    return {
        "source_object_name": source_name,
        "target_object_name": target_name,
        "z_range": [round(float(z_lo), 6), round(float(z_hi), 6)],
        "min_distance_mm": min_distance_mm,
        "closest_points": closest_points,
        "interference_volume_mm3": interference_volume_mm3,
        "protrusion_outside_target_volume_mm3": protrusion_volume_mm3,
        "z_slices": z_slices,
        "classification": classification,
    }
