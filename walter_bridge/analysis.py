"""Read-only native geometry validity and interference audits."""

from __future__ import annotations

import math
import time
from itertools import combinations
from typing import Any

from walter_bridge.assembly_audit import (
    DEFAULT_CLEARANCE_FIT_MAX_MM,
    DEFAULT_CONTACT_MAX_MM,
    DEFAULT_TIGHT_FIT_MAX_MM,
)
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
MAX_LOCAL_CLEARANCE_OBJECTS = 16
DEFAULT_SECTION_TOLERANCE_MM = 1e-4
VALID_AUDIT_SCOPES = frozenset({"full", "validity_only", "bbox_prefiltered"})
MIN_AUDIT_TIMEOUT_S = 1.0
MAX_AUDIT_TIMEOUT_S = 120.0
COTS_COMPOUND_FACE_THRESHOLD = 500


def _validate_scope(value: Any) -> str:
    if value is None:
        return "full"
    if not isinstance(value, str) or value not in VALID_AUDIT_SCOPES:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"scope must be one of {sorted(VALID_AUDIT_SCOPES)}",
            data={"scope": value},
        )
    return value


def _validate_timeout_s(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "timeout_s must be a finite number between 1.0 and 120.0",
        )
    result = float(value)
    if not math.isfinite(result) or result < MIN_AUDIT_TIMEOUT_S or result > MAX_AUDIT_TIMEOUT_S:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"timeout_s must be between {MIN_AUDIT_TIMEOUT_S} and {MAX_AUDIT_TIMEOUT_S}",
            data={"timeout_s": result},
        )
    return result


def _bboxes_overlap(first_shape: Any, second_shape: Any) -> bool:
    first_box = getattr(first_shape, "BoundBox", None)
    second_box = getattr(second_shape, "BoundBox", None)
    if first_box is None or second_box is None:
        return True
    try:
        return not (
            float(first_box.XMax) < float(second_box.XMin)
            or float(second_box.XMax) < float(first_box.XMin)
            or float(first_box.YMax) < float(second_box.YMin)
            or float(second_box.YMax) < float(first_box.YMin)
            or float(first_box.ZMax) < float(second_box.ZMin)
            or float(second_box.ZMax) < float(first_box.ZMin)
        )
    except Exception:
        return True


def _is_cots_or_step_object(
    document: Any,
    obj: Any,
    shape: Any | None = None,
) -> tuple[bool, str | None]:
    if _same_body_target(document, obj) is not None:
        return False, None
    linked_obj = getattr(obj, "LinkedObject", None)
    linked_doc = getattr(linked_obj, "Document", None) if linked_obj is not None else None
    linked_file = str(getattr(linked_doc, "FileName", "") or "")
    name_label = f"{getattr(obj, 'Name', '')} {getattr(obj, 'Label', '')}".casefold()
    combined = f"{linked_file.casefold()} {name_label}"
    if "90_library_cots" in combined:
        return True, "COTS_LIBRARY_REFERENCE"
    if ".step" in combined or ".stp" in combined:
        return True, "STEP_REFERENCE"
    type_id = str(getattr(obj, "TypeId", "") or "")
    if type_id.startswith("App::Link") or type_id.startswith("Part::Feature"):
        target_shape = shape if shape is not None else getattr(obj, "Shape", None)
        if target_shape is not None and not getattr(target_shape, "isNull", lambda: True)():
            face_count = len(getattr(target_shape, "Faces", ()))
            shape_type = str(getattr(target_shape, "ShapeType", ""))
            if face_count > MAX_BOP_CHECK_FACES:
                return True, "HIGH_FACE_COUNT_EXTERNAL_OR_PART_FEATURE"
            if shape_type == "Compound" and face_count >= COTS_COMPOUND_FACE_THRESHOLD:
                return True, "HEAVY_COMPOUND_EXTERNAL_OR_PART_FEATURE"
    return False, None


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
    scope = _validate_scope(params.get("scope", "full"))
    skip_cots_step = bool(params.get("skip_cots_step", False))
    timeout_s = _validate_timeout_s(params.get("timeout_s"))
    deadline = (time.monotonic() + timeout_s) if timeout_s is not None else None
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
    warnings: list[dict[str, Any]] = []
    skipped_objects: list[dict[str, Any]] = []
    if skip_cots_step:
        kept_objects = []
        for obj in objects:
            is_cots, reason = _is_cots_or_step_object(document, obj)
            if is_cots:
                skipped_objects.append({"Name": obj.Name, "reason": reason})
                warnings.append(
                    {
                        "code": "COTS_STEP_OBJECT_SKIPPED",
                        "object_name": obj.Name,
                        "reason": reason,
                        "message": (
                            f"Skipped heavy COTS/STEP object {obj.Name!r} "
                            "because skip_cots_step=True."
                        ),
                    }
                )
            else:
                kept_objects.append(obj)
        objects = kept_objects
    groups: dict[str, list[tuple[Any, Any, Any | None]]] = {}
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
    degraded = False
    object_results: list[dict[str, Any]] = []
    for obj, shape in selected_world_objects:
        if deadline is not None and time.monotonic() >= deadline:
            degraded = True
            break
        object_results.append(
            _shape_result(obj, shape, force_bop_check=force_bop_check)
        )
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
    pairs: list[dict[str, Any]] = []
    all_pairs = list(combinations(pair_world_objects, 2))
    total_pair_count = 0 if scope == "validity_only" else len(all_pairs)
    if scope == "validity_only":
        warnings.append(
            {
                "code": "PAIRWISE_INTERFERENCE_SKIPPED_BY_SCOPE",
                "message": (
                    "Pairwise solid interference checks were skipped because "
                    "scope='validity_only'."
                ),
            }
        )
    else:
        for (first, first_shape), (second, second_shape) in all_pairs:
            if deadline is not None and time.monotonic() >= deadline:
                degraded = True
                break
            if scope == "bbox_prefiltered" and not _bboxes_overlap(
                first_shape, second_shape
            ):
                pairs.append(
                    {
                        "first": first.Name,
                        "second": second.Name,
                        "common_volume": 0.0,
                        "interference_threshold": threshold,
                        "classification": "clear",
                        "interference": False,
                        "prefiltered_by_bbox": True,
                    }
                )
            else:
                pairs.append(
                    _pair_result(first, first_shape, second, second_shape, threshold)
                )
    if degraded:
        warnings.append(
            {
                "code": "AUDIT_TIME_BUDGET_EXCEEDED",
                "timeout_s": timeout_s,
                "completed_object_count": len(object_results),
                "total_object_count": len(selected_world_objects),
                "completed_pair_count": len(pairs),
                "total_pair_count": total_pair_count,
                "message": (
                    "Geometry audit reached its cooperative time budget and "
                    "returned a partial result."
                ),
                "hint": (
                    "Narrow scope with scope='bbox_prefiltered' or "
                    "scope='validity_only', set skip_cots_step=True for heavy "
                    "COTS/STEP nodes, or inspect a targeted 3D ROI with "
                    "brep_local_clearance."
                ),
            }
        )
    result: dict[str, Any] = {
        "doc_name": document.Name,
        "file_path": sanitize_model_string(getattr(document, "FileName", "") or "") or None,
        "state_revision": state_revision,
        "interference_threshold": threshold,
        "scope": scope,
        "degraded": degraded,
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
    if degraded:
        result["partial"] = True
        result["timeout_s"] = timeout_s
        result["completed_object_count"] = len(object_results)
        result["total_object_count"] = len(selected_world_objects)
        result["completed_pair_count"] = len(pairs)
        result["total_pair_count"] = total_pair_count
        result["skipped_pairs_count"] = max(0, total_pair_count - len(pairs))
    if skipped_objects:
        result["skipped_objects"] = skipped_objects
    if distance_measurements is not None:
        result["distance_measurements"] = distance_measurements
    return result


def _finite_vector(value: Any, name: str, length: int) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) != length:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{name} must be a sequence of {length} numbers",
        )
    result: list[float] = []
    for index, item in enumerate(value):
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"{name}[{index}] must be a number",
            )
        num = float(item)
        if not math.isfinite(num):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"{name}[{index}] must be finite",
            )
        result.append(num)
    return result


def _normalize_region_box(params: dict[str, Any]) -> dict[str, float]:
    has_box = params.get("region_box") is not None
    has_center = params.get("center") is not None
    has_half = params.get("half_extents") is not None
    has_radius = params.get("radius") is not None
    has_center_group = has_center or has_half or has_radius

    if has_box and has_center_group:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Specify either region_box or center with half_extents/radius, not both",
        )
    if not has_box and not has_center_group:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "A local ROI is required: provide region_box or center with half_extents/radius",
        )

    if has_box:
        coords = _finite_vector(params.get("region_box"), "region_box", 6)
        x_min, y_min, z_min, x_max, y_max, z_max = coords
        if not (x_min < x_max and y_min < y_max and z_min < z_max):
            raise WalterRpcError(
                "INVALID_REQUEST",
                "region_box bounds must satisfy x_min < x_max, y_min < y_max, and z_min < z_max",
                data={"region_box": coords},
            )
    else:
        if not has_center:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "center is required when using half_extents or radius",
            )
        if has_half and has_radius:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "Specify either half_extents or radius with center, not both",
            )
        if not has_half and not has_radius:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "Provide half_extents or radius together with center",
            )
        cx, cy, cz = _finite_vector(params.get("center"), "center", 3)
        if has_half:
            hx, hy, hz = _finite_vector(params.get("half_extents"), "half_extents", 3)
            if hx <= 0.0 or hy <= 0.0 or hz <= 0.0:
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    "half_extents values must be positive",
                )
        else:
            raw_radius = params.get("radius")
            if isinstance(raw_radius, bool) or not isinstance(raw_radius, (int, float)):
                raise WalterRpcError("INVALID_REQUEST", "radius must be a number")
            radius = float(raw_radius)
            if not math.isfinite(radius) or radius <= 0.0:
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    "radius must be finite and positive",
                )
            hx = hy = hz = radius
        x_min, x_max = cx - hx, cx + hx
        y_min, y_max = cy - hy, cy + hy
        z_min, z_max = cz - hz, cz + hz

    return {
        "x_min": x_min,
        "y_min": y_min,
        "z_min": z_min,
        "x_max": x_max,
        "y_max": y_max,
        "z_max": z_max,
        "x_length": x_max - x_min,
        "y_length": y_max - y_min,
        "z_length": z_max - z_min,
    }


def _normalize_section_plane(value: Any) -> dict[str, list[float]] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "section_plane must be an object with 'point' and 'normal'",
        )
    point = _finite_vector(value.get("point"), "section_plane.point", 3)
    normal = _finite_vector(value.get("normal"), "section_plane.normal", 3)
    norm_len = math.sqrt(normal[0] ** 2 + normal[1] ** 2 + normal[2] ** 2)
    if not math.isfinite(norm_len) or norm_len < 1e-9:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "section_plane.normal must be a non-zero vector",
        )
    unit_normal = [axis / norm_len for axis in normal]
    return {"point": point, "normal": unit_normal}


def _make_roi_box_shape(region_box: dict[str, float]) -> Any:
    import FreeCAD
    import Part

    return Part.makeBox(
        region_box["x_length"],
        region_box["y_length"],
        region_box["z_length"],
        FreeCAD.Vector(region_box["x_min"], region_box["y_min"], region_box["z_min"]),
    )


def _make_section_plane_shape(
    section_plane: dict[str, list[float]],
    region_box: dict[str, float],
) -> Any:
    import FreeCAD
    import Part

    diag = math.sqrt(
        region_box["x_length"] ** 2
        + region_box["y_length"] ** 2
        + region_box["z_length"] ** 2
    )
    span = max(diag * 2.0, 10.0)
    origin = FreeCAD.Vector(*section_plane["point"])
    normal = FreeCAD.Vector(*section_plane["normal"])
    plane = Part.Plane(origin, normal)
    return plane.toShape(-span, span, -span, span)


def _shape_has_geometry(shape: Any) -> bool:
    if shape is None:
        return False
    is_null = getattr(shape, "isNull", None)
    if callable(is_null) and bool(is_null()):
        return False
    volume = float(getattr(shape, "Volume", 0.0) or 0.0)
    if volume > 0.0:
        return True
    faces = getattr(shape, "Faces", None)
    if faces is not None and len(faces) > 0:
        return True
    edges = getattr(shape, "Edges", None)
    return edges is not None and len(edges) > 0


def _optional_non_negative_float(value: Any, name: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be a number")
    result = float(value)
    if not math.isfinite(result) or result < 0.0:
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be finite and non-negative")
    return result


def brep_local_clearance(
    document: Any,
    state_revision: int,
    params: dict[str, Any],
) -> dict[str, Any]:
    """Verify local OpenCASCADE B-Rep clearance and interference inside a 3D ROI."""
    names = _object_names(params.get("object_names"))
    if len(names) < 2 or len(names) > MAX_LOCAL_CLEARANCE_OBJECTS:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"object_names must contain between 2 and {MAX_LOCAL_CLEARANCE_OBJECTS} objects",
            data={"object_names": names},
        )
    threshold = _threshold(
        params.get("interference_threshold", DEFAULT_INTERFERENCE_THRESHOLD)
    )
    contact_max_mm = params.get("contact_max_mm", DEFAULT_CONTACT_MAX_MM)
    tight_fit_max_mm = params.get("tight_fit_max_mm", DEFAULT_TIGHT_FIT_MAX_MM)
    clearance_fit_max_mm = params.get("clearance_fit_max_mm", DEFAULT_CLEARANCE_FIT_MAX_MM)
    # Validate fit thresholds early before running boolean clipping.
    classify_clearance(
        0.0,
        interference=False,
        contact_max_mm=contact_max_mm,
        tight_fit_max_mm=tight_fit_max_mm,
        clearance_fit_max_mm=clearance_fit_max_mm,
    )
    min_required_clearance_mm = _optional_non_negative_float(
        params.get("min_required_clearance_mm"),
        "min_required_clearance_mm",
    )
    region_box = _normalize_region_box(params)
    section_plane = _normalize_section_plane(params.get("section_plane"))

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
                            "by its Tip for local clearance checks"
                        ),
                    }
                )
        canonical_objects.append(target)

    if len(canonical_objects) < 2:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "At least 2 distinct objects or Bodies are required for brep_local_clearance",
            data={"object_names": names},
        )

    roi_box = _make_roi_box_shape(region_box)
    plane_shape = (
        _make_section_plane_shape(section_plane, region_box)
        if section_plane is not None
        else None
    )

    object_results: list[dict[str, Any]] = []
    local_items: list[tuple[Any, Any, bool]] = []
    for obj in canonical_objects:
        world_shape = world_shape_copy(obj)
        try:
            local_shape = world_shape.common(roi_box)
        except Exception as exc:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"ROI clipping failed for object {obj.Name!r}: {exc}",
                data={"object_name": obj.Name, "region_box": region_box},
            ) from exc
        in_region = _shape_has_geometry(local_shape)
        local_volume = (
            round(float(getattr(local_shape, "Volume", 0.0) or 0.0), 6)
            if in_region
            else 0.0
        )
        local_bbox = _bounding_box(local_shape) if in_region else None
        object_results.append(
            {
                **object_summary(obj, include_visibility=False),
                "in_region": in_region,
                "local_volume_mm3": local_volume,
                "local_bounding_box": local_bbox,
            }
        )
        local_items.append((obj, local_shape, in_region))

    pairs: list[dict[str, Any]] = []
    for (first, first_local, first_in), (second, second_local, second_in) in combinations(
        local_items,
        2,
    ):
        if not (first_in and second_in):
            pair_entry: dict[str, Any] = {
                "first": first.Name,
                "second": second.Name,
                "status": "outside_region",
                "first_in_region": first_in,
                "second_in_region": second_in,
                "local_distance_mm": None,
                "local_common_volume_mm3": 0.0,
                "interference": False,
                "fit_class": "outside_region",
                "meets_min_clearance": (
                    True if min_required_clearance_mm is not None else None
                ),
            }
            pairs.append(pair_entry)
            continue

        try:
            common_volume = float(first_local.common(second_local).Volume)
        except Exception as exc:
            raise WalterRpcError(
                "INVALID_REQUEST",
                (
                    f"Local B-Rep interference check failed for "
                    f"{first.Name!r} and {second.Name!r}: {exc}"
                ),
                data={"first": first.Name, "second": second.Name},
            ) from exc
        if not math.isfinite(common_volume) or common_volume < 0.0:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Local interference volume for {first.Name!r} and {second.Name!r} is invalid",
                data={
                    "first": first.Name,
                    "second": second.Name,
                    "common_volume": common_volume,
                },
            )
        is_interference = common_volume > threshold
        dist_info = measure_shape_distance(
            first.Name,
            first_local,
            second.Name,
            second_local,
        )
        local_distance_mm = float(dist_info["distance_mm"])
        fit_class = classify_clearance(
            local_distance_mm,
            interference=is_interference,
            contact_max_mm=contact_max_mm,
            tight_fit_max_mm=tight_fit_max_mm,
            clearance_fit_max_mm=clearance_fit_max_mm,
        )
        if is_interference:
            status = "interference"
        elif fit_class == "contact":
            status = "contact"
        else:
            status = "clear"

        meets_min_clearance = (
            (not is_interference) and (local_distance_mm >= min_required_clearance_mm)
            if min_required_clearance_mm is not None
            else None
        )
        pair_entry = {
            "first": first.Name,
            "second": second.Name,
            "status": status,
            "first_in_region": True,
            "second_in_region": True,
            "local_distance_mm": local_distance_mm,
            "point_first_world": dist_info["point_first_world"],
            "point_second_world": dist_info["point_second_world"],
            "local_common_volume_mm3": round(common_volume, 6),
            "interference": is_interference,
            "fit_class": fit_class,
            "meets_min_clearance": meets_min_clearance,
        }

        if plane_shape is not None:
            try:
                sec_first = first_local.section(plane_shape)
                sec_second = second_local.section(plane_shape)
            except Exception as exc:
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"Section-plane check failed for {first.Name!r} and {second.Name!r}: {exc}",
                    data={"first": first.Name, "second": second.Name},
                ) from exc
            first_edges = getattr(sec_first, "Edges", None)
            second_edges = getattr(sec_second, "Edges", None)
            if (
                first_edges is not None
                and second_edges is not None
                and len(first_edges) > 0
                and len(second_edges) > 0
            ):
                sec_dist = measure_shape_distance(
                    first.Name,
                    sec_first,
                    second.Name,
                    sec_second,
                )
                sec_distance_mm = float(sec_dist["distance_mm"])
                pair_entry["section_in_plane"] = True
                pair_entry["section_distance_mm"] = sec_distance_mm
                pair_entry["section_point_first_world"] = sec_dist["point_first_world"]
                pair_entry["section_point_second_world"] = sec_dist["point_second_world"]
                pair_entry["section_overlap"] = (
                    sec_distance_mm <= DEFAULT_SECTION_TOLERANCE_MM
                )
            else:
                pair_entry["section_in_plane"] = False

        pairs.append(pair_entry)

    measured_distances = [
        float(item["local_distance_mm"])
        for item in pairs
        if item["local_distance_mm"] is not None
    ]
    interference = any(bool(item["interference"]) for item in pairs)
    passed = (not interference) and all(
        item.get("meets_min_clearance", True) is not False for item in pairs
    )

    result: dict[str, Any] = {
        "doc_name": document.Name,
        "file_path": sanitize_model_string(getattr(document, "FileName", "") or "") or None,
        "state_revision": state_revision,
        "verification_scope": "brep_local_3d",
        "region_box": region_box,
        "interference_threshold": threshold,
        "objects": object_results,
        "pairs": pairs,
        "interference": interference,
        "min_clearance_mm": min(measured_distances) if measured_distances else None,
        "passed": passed,
        "warnings": sorted(
            warnings,
            key=lambda warning: (
                warning["code"],
                warning.get("body_name", ""),
                warning.get("object_name", ""),
            ),
        ),
    }
    if section_plane is not None:
        result["section_plane"] = section_plane
    if min_required_clearance_mm is not None:
        result["min_required_clearance_mm"] = min_required_clearance_mm
    return result
