"""Read-only native geometry validity and interference audits."""

from __future__ import annotations

import math
from itertools import combinations
from typing import Any

from walter_bridge.inspector import object_summary, tree_hygiene_warnings
from walter_bridge.protocol import WalterRpcError

DEFAULT_INTERFERENCE_THRESHOLD = 0.05


def _object_names(value: Any) -> list[str]:
    if not isinstance(value, list) or not value:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "object_names must be a non-empty array",
        )
    names: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"object_names[{index}] must be a non-empty string",
            )
        names.append(item.strip())
    if len(set(names)) != len(names):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "object_names must not contain duplicates",
            data={"object_names": names},
        )
    return names


def _threshold(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "interference_threshold must be a number",
        )
    result = float(value)
    if not math.isfinite(result) or result < 0:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "interference_threshold must be finite and non-negative",
        )
    return result


def _bop_messages(check_result: Any) -> list[str]:
    if check_result is None:
        return []
    if isinstance(check_result, bool):
        return [] if check_result else ["OpenCASCADE BOP check failed"]
    if isinstance(check_result, str):
        return [check_result]
    if isinstance(check_result, (list, tuple, set)):
        return [str(item) for item in check_result]
    return [str(check_result)]


def _bounding_box(shape: Any) -> dict[str, float]:
    box = shape.BoundBox
    return {
        "x_min": float(box.XMin),
        "y_min": float(box.YMin),
        "z_min": float(box.ZMin),
        "x_max": float(box.XMax),
        "y_max": float(box.YMax),
        "z_max": float(box.ZMax),
        "x_length": float(box.XLength),
        "y_length": float(box.YLength),
        "z_length": float(box.ZLength),
    }


def _center_of_mass(shape: Any) -> Any:
    center = getattr(shape, "CenterOfMass", None)
    if center is not None:
        return center
    solids = list(getattr(shape, "Solids", []))
    total_volume = sum(float(solid.Volume) for solid in solids)
    if not solids or total_volume <= 0.0:
        raise ValueError("shape does not expose a measurable center of mass")
    weighted = [
        sum(
            float(solid.Volume) * float(getattr(solid.CenterOfMass, axis))
            for solid in solids
        )
        / total_volume
        for axis in ("x", "y", "z")
    ]
    return SimpleVector(*weighted)


class SimpleVector:
    def __init__(self, x: float, y: float, z: float) -> None:
        self.x = x
        self.y = y
        self.z = z


def world_shape_copy(obj: Any) -> Any:
    shape = getattr(obj, "Shape", None)
    if shape is None or getattr(shape, "isNull", lambda: True)():
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {obj.Name!r} has no auditable shape",
            data={"object_name": obj.Name, "object_type": obj.TypeId},
        )
    try:
        copy_shape = getattr(shape, "copy", None)
        if not callable(copy_shape):
            raise TypeError("Shape does not support private copying")
        world_shape = copy_shape()
        placement = getattr(obj, "getGlobalPlacement", None)
        if callable(placement):
            world_shape.Placement = placement()
        return world_shape
    except Exception as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"World-space geometry audit failed for object {obj.Name!r}: {exc}",
            data={"object_name": obj.Name, "object_type": obj.TypeId},
        ) from exc


def _shape_result(obj: Any, shape: Any) -> dict[str, Any]:
    try:
        bop_messages = _bop_messages(shape.check(True))
        valid = bool(shape.isValid())
        closed = bool(shape.isClosed())
        volume = float(shape.Volume)
        center = _center_of_mass(shape)
        result = {
            **object_summary(obj, include_visibility=False),
            "bop_check": {
                "valid": not bop_messages,
                "messages": bop_messages,
            },
            "is_valid": valid,
            "is_closed": closed,
            "shape_type": str(shape.ShapeType),
            "solid_count": len(shape.Solids),
            "shell_count": len(shape.Shells),
            "face_count": len(shape.Faces),
            "edge_count": len(shape.Edges),
            "vertex_count": len(shape.Vertexes),
            "volume": volume,
            "bounding_box": _bounding_box(shape),
            "center_of_mass": [float(center.x), float(center.y), float(center.z)],
        }
    except WalterRpcError:
        raise
    except Exception as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Geometry audit failed for object {obj.Name!r}: {exc}",
            data={"object_name": obj.Name, "object_type": obj.TypeId},
        ) from exc
    result["valid_geometry"] = (
        valid
        and closed
        and not bop_messages
        and len(shape.Solids) >= 1
    )
    return result


def _pair_result(
    first: Any,
    first_shape: Any,
    second: Any,
    second_shape: Any,
    threshold: float,
) -> dict[str, Any]:
    try:
        common_volume = float(first_shape.common(second_shape).Volume)
    except Exception as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Interference check failed for {first.Name!r} and {second.Name!r}: {exc}",
            data={"first": first.Name, "second": second.Name},
        ) from exc
    if not math.isfinite(common_volume) or common_volume < 0:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Interference volume for {first.Name!r} and {second.Name!r} is invalid",
            data={
                "first": first.Name,
                "second": second.Name,
                "common_volume": common_volume,
            },
        )
    if common_volume == 0:
        classification = "clear"
    elif common_volume <= threshold:
        classification = "contact_or_noise"
    else:
        classification = "collision"
    return {
        "first": first.Name,
        "second": second.Name,
        "common_volume": common_volume,
        "interference_threshold": threshold,
        "classification": classification,
        "interference": classification == "collision",
    }


def audit_geometry(
    document: Any,
    state_revision: int,
    params: dict[str, Any],
) -> dict[str, Any]:
    """Audit selected native shapes and pairwise intersections without mutation."""
    names = _object_names(params.get("object_names"))
    threshold = _threshold(
        params.get("interference_threshold", DEFAULT_INTERFERENCE_THRESHOLD)
    )
    objects = []
    for name in names:
        obj = document.getObject(name)
        if obj is None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Object {name!r} was not found",
                data={"object_name": name},
            )
        objects.append(obj)
    world_objects = [(obj, world_shape_copy(obj)) for obj in objects]
    object_results = [_shape_result(obj, shape) for obj, shape in world_objects]
    pairs = [
        _pair_result(first, first_shape, second, second_shape, threshold)
        for (first, first_shape), (second, second_shape) in combinations(world_objects, 2)
    ]
    return {
        "doc_name": document.Name,
        "state_revision": state_revision,
        "interference_threshold": threshold,
        "objects": object_results,
        "pairs": pairs,
        "valid_geometry": all(item["valid_geometry"] for item in object_results),
        "interference": any(item["interference"] for item in pairs),
        "tree_hygiene_warnings": tree_hygiene_warnings(document),
    }
