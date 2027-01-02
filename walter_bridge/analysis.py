"""Read-only native geometry validity and interference audits."""

from __future__ import annotations

import math
from itertools import combinations
from typing import Any

from walter_bridge.assembly_audit import (
    audit_assembly_skeleton as audit_assembly_skeleton,
)
from walter_bridge.assembly_audit import (
    build_assembly_skeleton_verification_payload as build_assembly_skeleton_verification_payload,
)
from walter_bridge.assembly_audit import (
    classify_clearance as classify_clearance,
)
from walter_bridge.assembly_audit import (
    compute_clearance_matrix as compute_clearance_matrix,
)
from walter_bridge.inspector import (
    extract_sub_element_shape,
    global_placement,
    measure_shape_distance,
    object_summary,
    sanitize_model_string,
    tree_hygiene_warnings,
)
from walter_bridge.mesh_slices import inspect_stl_slices as inspect_stl_slices
from walter_bridge.protocol import WalterRpcError

DEFAULT_INTERFERENCE_THRESHOLD = 0.05
MAX_BOP_CHECK_FACES = 1500
MAX_MEASURE_PAIRS = 32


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
        placement = global_placement(obj)
        if placement is not None:
            world_shape.Placement = placement
        return world_shape
    except Exception as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"World-space geometry audit failed for object {obj.Name!r}: {exc}",
            data={"object_name": obj.Name, "object_type": obj.TypeId},
        ) from exc


def _shape_result(
    obj: Any,
    shape: Any,
    *,
    force_bop_check: bool = False,
) -> dict[str, Any]:
    try:
        faces = shape.Faces
        face_count = len(faces)
        skip_bop = face_count > MAX_BOP_CHECK_FACES and not force_bop_check
        if skip_bop:
            bop_messages = [
                f"Skipped full OpenCASCADE BOPCheck for {obj.Name!r} "
                f"({face_count} faces exceeds {MAX_BOP_CHECK_FACES}-face "
                "interactive limit)."
            ]
            bop_check: dict[str, Any] = {
                "valid": False,
                "skipped": True,
                "reason": "HIGH_FACE_COUNT_TESSELLATED_SHAPE",
                "face_count": face_count,
                "max_faces": MAX_BOP_CHECK_FACES,
                "messages": bop_messages,
            }
            valid: bool | None = None
        else:
            bop_messages = _bop_messages(shape.check(True))
            bop_check = {
                "valid": not bop_messages,
                "messages": bop_messages,
            }
            valid = bool(shape.isValid())
        closed = bool(shape.isClosed())
        volume = float(shape.Volume)
        center = _center_of_mass(shape)
        result = {
            **object_summary(obj, include_visibility=False),
            "bop_check": bop_check,
            "is_valid": valid,
            "is_closed": closed,
            "shape_type": str(shape.ShapeType),
            "solid_count": len(shape.Solids),
            "shell_count": len(shape.Shells),
            "face_count": face_count,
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
        bool(valid)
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


def _same_body_target(document: Any, obj: Any) -> tuple[Any, Any] | None:
    for body in document.Objects:
        if getattr(body, "TypeId", "") != "PartDesign::Body":
            continue
        members = list(getattr(body, "Group", [])) or list(
            getattr(body, "OutList", [])
        )
        if obj is body or obj in members or body in getattr(obj, "InList", []):
            tip = getattr(body, "Tip", None)
            return body, tip if tip is not None else body
    return None


def _measure_endpoint(
    document: Any,
    endpoint: Any,
    field_name: str,
) -> tuple[str, Any]:
    if not isinstance(endpoint, dict):
        raise WalterRpcError("INVALID_REQUEST", f"{field_name} must be an object")
    object_name = endpoint.get("object_name")
    if not isinstance(object_name, str) or not object_name.strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{field_name}.object_name must be a non-empty string",
        )
    obj_name = object_name.strip()
    obj = document.getObject(obj_name)
    if obj is None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {obj_name!r} was not found",
            data={"object_name": obj_name, "field": field_name},
        )
    world_shape = world_shape_copy(obj)
    sub_raw = endpoint.get("sub_element")
    if sub_raw is None or sub_raw == "":
        return obj.Name, world_shape
    if not isinstance(sub_raw, str) or not sub_raw.strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{field_name}.sub_element must be a non-empty string when provided",
        )
    sub_name = sub_raw.strip()
    try:
        sub_shape = extract_sub_element_shape(world_shape, sub_name)
    except WalterRpcError as exc:
        raise WalterRpcError(
            exc.error_code,
            str(exc),
            data={"object_name": obj.Name, "sub_element": sub_name, "field": field_name},
        ) from exc
    return f"{obj.Name}.{sub_name}", sub_shape


def _measure_pairs(
    document: Any,
    value: Any,
) -> list[dict[str, Any]] | None:
    if value is None:
        return None
    if not isinstance(value, list) or not value or len(value) > MAX_MEASURE_PAIRS:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"measure_pairs must be a non-empty list of at most {MAX_MEASURE_PAIRS} pairs",
        )
    measurements: list[dict[str, Any]] = []
    for index, pair in enumerate(value):
        if not isinstance(pair, dict):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"measure_pairs[{index}] must be an object with 'first' and 'second'",
            )
        first_label, first_shape = _measure_endpoint(
            document,
            pair.get("first"),
            f"measure_pairs[{index}].first",
        )
        second_label, second_shape = _measure_endpoint(
            document,
            pair.get("second"),
            f"measure_pairs[{index}].second",
        )
        measurements.append(
            measure_shape_distance(first_label, first_shape, second_label, second_shape)
        )
    return measurements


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
    distance_measurements = _measure_pairs(document, params.get("measure_pairs"))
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
    groups: dict[str, list[tuple[Any, Any, Any | None]]] = {}
    warnings: list[dict[str, Any]] = []
    for obj in objects:
        body_target = _same_body_target(document, obj)
        if body_target is None:
            groups[f"object:{obj.Name}"] = [(obj, obj, None)]
            continue
        body, target = body_target
        groups.setdefault(f"body:{body.Name}", []).append((obj, target, body))
    canonical_objects: list[Any] = []
    for members in groups.values():
        body = members[0][2]
        target = members[0][1]
        if body is not None:
            requested_names = sorted(member[0].Name for member in members)
            history_names = [
                name
                for name in requested_names
                if name != getattr(target, "Name", None) and name != body.Name
            ]
            if len(members) > 1 or history_names:
                warnings.append(
                    {
                        "code": "SAME_BODY_HISTORY_SKIPPED",
                        "body_name": body.Name,
                        "tip_name": getattr(target, "Name", body.Name),
                        "requested_object_names": requested_names,
                        "skipped_object_names": history_names,
                        "message": (
                            "PartDesign feature history in one Body is represented "
                            "by its Tip for collision checks"
                        ),
                    }
                )
        canonical_objects.append(target)
    pair_world_objects = [
        (obj, world_shape_copy(obj))
        for obj in canonical_objects
    ]
    selected_world_objects = [
        (obj, world_shape_copy(obj))
        for obj in objects
    ]
    force_bop_check = bool(params.get("force_bop_check", False))
    object_results = [
        _shape_result(obj, shape, force_bop_check=force_bop_check)
        for obj, shape in selected_world_objects
    ]
    for item in object_results:
        if item["bop_check"].get("skipped"):
            warnings.append(
                {
                    "code": "BOP_CHECK_SKIPPED_HIGH_FACE_COUNT",
                    "object_name": item["Name"],
                    "face_count": item["face_count"],
                    "max_faces": MAX_BOP_CHECK_FACES,
                    "message": item["bop_check"]["messages"][0],
                }
            )
    pairs = [
        _pair_result(first, first_shape, second, second_shape, threshold)
        for (first, first_shape), (second, second_shape) in combinations(
            pair_world_objects,
            2,
        )
    ]
    result: dict[str, Any] = {
        "doc_name": document.Name,
        "file_path": sanitize_model_string(getattr(document, "FileName", "") or "") or None,
        "state_revision": state_revision,
        "interference_threshold": threshold,
        "objects": object_results,
        "pairs": pairs,
        "valid_geometry": all(item["valid_geometry"] for item in object_results),
        "interference": any(item["interference"] for item in pairs),
        "tree_hygiene_warnings": tree_hygiene_warnings(document),
        "warnings": sorted(
            warnings,
            key=lambda warning: (
                warning["code"],
                warning.get("body_name", ""),
                warning.get("object_name", ""),
            ),
        ),
    }
    if distance_measurements is not None:
        result["distance_measurements"] = distance_measurements
    return result
