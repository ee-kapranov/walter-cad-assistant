"""Bounded topology sub-element querying and native selection inspection."""

from __future__ import annotations

import math
from typing import Any

from walter_bridge.inspector_metrics import (
    MAX_SUB_ELEMENT_SCAN,
    _round_numbers,
    compact_value,
    extract_sub_element_shape,
    face_normal,
    global_placement,
    measure_shape_distance,
    object_summary,
    owner_body,
    resolve_document,
    sanitize_model_string,
    transformed_shape_copy,
    validate_coordinate_space,
)
from walter_bridge.protocol import WalterRpcError


def query_sub_elements(
    app: Any,
    state_revision: int,
    *,
    object_name: Any,
    sub_element_types: Any = None,
    geometry_types: Any = None,
    min_area: Any = None,
    max_area: Any = None,
    min_length: Any = None,
    max_length: Any = None,
    x_range: Any = None,
    y_range: Any = None,
    z_range: Any = None,
    normal_direction: Any = None,
    min_normal_alignment: Any = None,
    sort_by: Any = None,
    compact: Any = True,
    coordinate_space: Any = "object_shape",
    offset: Any = 0,
    limit: Any = 100,
    doc_name: Any = None,
) -> dict[str, Any]:
    """Query stable Face, Edge, and Vertex topology metadata for one object."""
    if not isinstance(object_name, str) or not object_name:
        raise WalterRpcError("INVALID_REQUEST", "object_name must be a non-empty string")
    parsed_space = validate_coordinate_space(coordinate_space)

    def optional_number(value: Any, name: str, *, minimum: float = 0.0) -> float | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise WalterRpcError("INVALID_REQUEST", f"{name} must be a finite number")
        result = float(value)
        if not math.isfinite(result) or result < minimum:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"{name} must be finite and at least {minimum:g}",
            )
        return result

    def optional_range(value: Any, name: str) -> list[float] | None:
        if value is None:
            return None
        if (
            isinstance(value, bool)
            or not isinstance(value, (list, tuple))
            or len(value) != 2
            or any(
                isinstance(component, bool) or not isinstance(component, (int, float))
                for component in value
            )
        ):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"{name} must be a [min, max] pair of finite numbers",
            )
        lo, hi = float(value[0]), float(value[1])
        if not math.isfinite(lo) or not math.isfinite(hi):
            raise WalterRpcError("INVALID_REQUEST", f"{name} bounds must be finite numbers")
        if lo > hi:
            raise WalterRpcError("INVALID_REQUEST", f"{name} min must not exceed max")
        return [lo, hi]

    def optional_names(
        value: Any,
        name: str,
        *,
        allowed: set[str],
        maximum: int,
    ) -> list[str] | None:
        if value is None:
            return None
        if (
            isinstance(value, bool)
            or not isinstance(value, list)
            or not value
            or len(value) > maximum
            or any(not isinstance(item, str) or not item for item in value)
            or len(set(value)) != len(value)
        ):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"{name} must be a unique non-empty string list",
            )
        unsupported = sorted(set(value) - allowed)
        if unsupported:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"{name} contains unsupported values: {unsupported}",
            )
        return value

    kinds = optional_names(
        sub_element_types,
        "sub_element_types",
        allowed={"face", "edge", "vertex"},
        maximum=3,
    ) or ["face", "edge"]
    selected_geometry_types = optional_names(
        geometry_types,
        "geometry_types",
        allowed={"plane", "cylinder", "line", "circle", "other"},
        maximum=5,
    )
    minimum_area = optional_number(min_area, "min_area")
    maximum_area = optional_number(max_area, "max_area")
    minimum_length = optional_number(min_length, "min_length")
    maximum_length = optional_number(max_length, "max_length")
    parsed_x_range = optional_range(x_range, "x_range")
    parsed_y_range = optional_range(y_range, "y_range")
    parsed_z_range = optional_range(z_range, "z_range")
    allowed_sort_by = {
        "index",
        "area_desc",
        "area_asc",
        "length_desc",
        "length_asc",
        "z_max_desc",
        "z_min_asc",
    }
    if sort_by is not None and (
        not isinstance(sort_by, str) or sort_by not in allowed_sort_by
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"sort_by must be one of {sorted(allowed_sort_by)}",
        )
    if not isinstance(compact, bool):
        raise WalterRpcError("INVALID_REQUEST", "compact must be a boolean")
    if minimum_area is not None and maximum_area is not None and minimum_area > maximum_area:
        raise WalterRpcError("INVALID_REQUEST", "min_area must not exceed max_area")
    if (
        minimum_length is not None
        and maximum_length is not None
        and minimum_length > maximum_length
    ):
        raise WalterRpcError("INVALID_REQUEST", "min_length must not exceed max_length")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise WalterRpcError("INVALID_REQUEST", "offset must be a non-negative integer")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
        raise WalterRpcError("INVALID_REQUEST", "limit must be an integer from 1 to 500")
    direction: list[float] | None = None
    if normal_direction is not None:
        if (
            isinstance(normal_direction, bool)
            or not isinstance(normal_direction, (list, tuple))
            or len(normal_direction) != 3
            or any(
                isinstance(component, bool) or not isinstance(component, (int, float))
                for component in normal_direction
            )
        ):
            raise WalterRpcError(
                "INVALID_REQUEST",
                "normal_direction must contain three finite numbers",
            )
        direction = [float(component) for component in normal_direction]
        magnitude = math.sqrt(sum(component * component for component in direction))
        if not math.isfinite(magnitude) or magnitude == 0:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "normal_direction must be finite and non-zero",
            )
        direction = [component / magnitude for component in direction]
    alignment = optional_number(
        min_normal_alignment,
        "min_normal_alignment",
        minimum=-1.0,
    )
    if alignment is not None and alignment > 1.0:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "min_normal_alignment must be at most 1",
        )
    if direction is None and alignment is not None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "min_normal_alignment requires normal_direction",
        )

    document = resolve_document(app, doc_name)
    obj = document.getObject(object_name)
    if obj is None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {object_name!r} was not found",
            data={"object_name": object_name},
        )
    shape = getattr(obj, "Shape", None)
    if shape is None or getattr(shape, "isNull", lambda: True)():
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {object_name!r} has no topology to query",
            data={"object_name": object_name, "object_type": obj.TypeId},
        )
    query_shape = transformed_shape_copy(obj, parsed_space)

    def geometry_kind(item: dict[str, Any]) -> str:
        geometry = item.get("geometry", {})
        geometry_type = str(geometry.get("type", "")).lower()
        if "plane" in geometry_type:
            return "plane"
        if "cylinder" in geometry_type:
            return "cylinder"
        if "circle" in geometry_type:
            return "circle"
        if "line" in geometry_type:
            return "line"
        return "other"

    def in_range(bbox: dict[str, float] | None, axis: str, bounds: list[float] | None) -> bool:
        if bounds is None:
            return True
        if bbox is None:
            return False
        tol = 1e-6
        return (
            bbox[f"{axis}_min"] >= bounds[0] - tol
            and bbox[f"{axis}_max"] <= bounds[1] + tol
        )

    matches: list[dict[str, Any]] = []
    groups = (
        ("face", "Face", list(getattr(query_shape, "Faces", []))),
        ("edge", "Edge", list(getattr(query_shape, "Edges", []))),
        ("vertex", "Vertex", list(getattr(query_shape, "Vertexes", []))),
    )
    total_raw = sum(len(elements) for kind, _prefix, elements in groups if kind in kinds)
    has_filters = any(
        value is not None
        for value in (
            selected_geometry_types,
            minimum_area,
            maximum_area,
            minimum_length,
            maximum_length,
            parsed_x_range,
            parsed_y_range,
            parsed_z_range,
            direction,
            alignment,
        )
    )
    needs_full_scan = sort_by is not None and sort_by != "index"
    truncated_scan = False
    scanned = 0
    for kind, prefix, elements in groups:
        if kind not in kinds:
            continue
        for index, element in enumerate(elements, start=1):
            if total_raw > MAX_SUB_ELEMENT_SCAN and (
                (not needs_full_scan and len(matches) >= offset + limit)
                or scanned >= MAX_SUB_ELEMENT_SCAN
            ):
                truncated_scan = True
                break
            scanned += 1
            area = float(getattr(element, "Area", 0.0)) if kind == "face" else None
            length = (
                float(getattr(element, "Length", 0.0))
                if kind == "edge"
                else None
            )
            if minimum_area is not None and (area is None or area < minimum_area):
                continue
            if maximum_area is not None and (area is None or area > maximum_area):
                continue
            if minimum_length is not None and (length is None or length < minimum_length):
                continue
            if maximum_length is not None and (length is None or length > maximum_length):
                continue
            bbox = _bounding_box(element)
            if not (
                in_range(bbox, "x", parsed_x_range)
                and in_range(bbox, "y", parsed_y_range)
                and in_range(bbox, "z", parsed_z_range)
            ):
                continue
            item: dict[str, Any] = {
                "sub_element": f"{prefix}{index}",
                "kind": kind,
                "shape_type": str(getattr(element, "ShapeType", "")),
                "bounding_box": bbox,
                "center_of_mass": compact_value(
                    getattr(element, "CenterOfMass", None)
                ),
                "geometry": _geometry(element),
            }
            if area is not None:
                item["area"] = area
            if length is not None:
                item["length"] = length
            item["geometry_type"] = geometry_kind(item)
            if (
                selected_geometry_types is not None
                and item["geometry_type"] not in selected_geometry_types
            ):
                continue
            normal = item["geometry"].get("normal")
            if direction is not None and normal is not None:
                normal_alignment = sum(
                    float(component) * expected
                    for component, expected in zip(normal, direction, strict=True)
                )
                item["normal_alignment"] = normal_alignment
                if alignment is not None and normal_alignment < alignment:
                    continue
            elif direction is not None:
                continue
            matches.append(item)
        if truncated_scan:
            break

    if sort_by is not None and sort_by != "index":
        def _sort_key(entry: dict[str, Any]) -> tuple[int, float]:
            if sort_by in {"area_desc", "area_asc"}:
                val = entry.get("area")
                if val is None:
                    return (1, 0.0)
                return (0, -float(val) if sort_by == "area_desc" else float(val))
            if sort_by in {"length_desc", "length_asc"}:
                val = entry.get("length")
                if val is None:
                    return (1, 0.0)
                return (0, -float(val) if sort_by == "length_desc" else float(val))
            bbox_entry = entry.get("bounding_box")
            if not isinstance(bbox_entry, dict):
                return (1, 0.0)
            if sort_by == "z_max_desc":
                return (0, -float(bbox_entry["z_max"]))
            return (0, float(bbox_entry["z_min"]))

        matches.sort(key=_sort_key)

    page = matches[offset : offset + limit]
    if compact:
        include_kind = len(kinds) > 1
        compact_page: list[dict[str, Any]] = []
        for entry in page:
            bbox_entry = entry.get("bounding_box")
            compact_item: dict[str, Any] = {
                "sub_element": entry["sub_element"],
            }
            if include_kind:
                compact_item["kind"] = entry["kind"]
            compact_item["geometry_type"] = entry["geometry_type"]
            compact_item["bbox"] = (
                [
                    round(bbox_entry["x_min"], 4),
                    round(bbox_entry["y_min"], 4),
                    round(bbox_entry["z_min"], 4),
                    round(bbox_entry["x_max"], 4),
                    round(bbox_entry["y_max"], 4),
                    round(bbox_entry["z_max"], 4),
                ]
                if isinstance(bbox_entry, dict)
                else None
            )
            if "area" in entry:
                compact_item["area"] = round(float(entry["area"]), 4)
            if "length" in entry:
                compact_item["length"] = round(float(entry["length"]), 4)
            geom = entry.get("geometry", {})
            if isinstance(geom, dict):
                if geom.get("normal") is not None:
                    compact_item["normal"] = _round_numbers(geom["normal"], digits=4)
                if geom.get("radius") is not None:
                    compact_item["radius"] = round(float(geom["radius"]), 4)
            if "normal_alignment" in entry:
                compact_item["normal_alignment"] = round(float(entry["normal_alignment"]), 4)
            compact_page.append(compact_item)
        page = compact_page

    obj_info: dict[str, Any] = (
        {
            "Name": sanitize_model_string(obj.Name),
            "Label": sanitize_model_string(obj.Label),
            "TypeId": sanitize_model_string(obj.TypeId),
        }
        if compact
        else object_summary(obj, include_visibility=False)
    )
    raw_filters: dict[str, Any] = {
        "sub_element_types": kinds,
        "geometry_types": selected_geometry_types,
        "min_area": minimum_area,
        "max_area": maximum_area,
        "min_length": minimum_length,
        "max_length": maximum_length,
        "x_range": parsed_x_range,
        "y_range": parsed_y_range,
        "z_range": parsed_z_range,
        "normal_direction": direction,
        "min_normal_alignment": alignment,
        "sort_by": sort_by,
        "compact": compact,
        "coordinate_space": (
            parsed_space if (parsed_space != "object_shape" or not compact) else None
        ),
    }
    if compact:
        raw_filters = {key: value for key, value in raw_filters.items() if value is not None}
    result: dict[str, Any] = {
        "schema_version": 1,
        "doc_name": sanitize_model_string(document.Name),
        "untrusted_model_metadata": True,
        "state_revision": int(state_revision),
        "object": obj_info,
        "coordinate_space": parsed_space,
        "filters": raw_filters,
        "total_count": total_raw if truncated_scan and not has_filters else len(matches),
        "returned_count": len(page),
        "offset": offset,
        "limit": limit,
        "sub_elements": page,
    }
    if truncated_scan:
        result["truncated_scan"] = True
        result["scanned_count"] = scanned
        result["total_elements_in_shape"] = total_raw
        if has_filters:
            result["total_count_is_lower_bound"] = True
    return result


def _bounding_box(shape: Any) -> dict[str, float] | None:
    if shape is None or not hasattr(shape, "BoundBox"):
        return None
    box = shape.BoundBox
    return {
        "x_min": float(box.XMin),
        "y_min": float(box.YMin),
        "z_min": float(box.ZMin),
        "x_max": float(box.XMax),
        "y_max": float(box.YMax),
        "z_max": float(box.ZMax),
    }


def _geometry(shape: Any) -> dict[str, Any]:
    if shape is None:
        return {}
    result: dict[str, Any] = {}
    curve_or_surface = None
    for attribute in ("Surface", "Curve"):
        if hasattr(shape, attribute):
            curve_or_surface = getattr(shape, attribute)
            if curve_or_surface is not None:
                break
    if curve_or_surface is None:
        return result
    result["type"] = type(curve_or_surface).__name__
    if hasattr(curve_or_surface, "Radius"):
        result["radius"] = float(curve_or_surface.Radius)
    if hasattr(curve_or_surface, "Axis"):
        result["axis"] = compact_value(curve_or_surface.Axis)
    if hasattr(curve_or_surface, "Center"):
        result["center"] = compact_value(curve_or_surface.Center)
    if getattr(shape, "ShapeType", "") == "Face":
        normal = face_normal(shape)
        if normal is not None:
            result["normal"] = normal
    if hasattr(shape, "Area"):
        result["area"] = float(shape.Area)
    return result


def _provenance(obj: Any) -> list[dict[str, str]]:
    seen = {obj.Name}
    pending = list(obj.InList)
    result: list[dict[str, str]] = []
    while pending and len(result) < 32:
        parent = pending.pop(0)
        if parent.Name in seen:
            continue
        seen.add(parent.Name)
        result.append(
            {
                "Name": sanitize_model_string(parent.Name),
                "Label": sanitize_model_string(parent.Label),
                "TypeId": sanitize_model_string(parent.TypeId),
            }
        )
        pending.extend(parent.InList)
    return result


def _resolve_selection_shape(
    obj: Any,
    subname: str,
    space: str,
    *,
    body: Any = None,
) -> Any:
    raw_shape = getattr(obj, "Shape", None)
    has_copyable_shape = (
        raw_shape is not None
        and not getattr(raw_shape, "isNull", lambda: True)()
        and callable(getattr(raw_shape, "copy", None))
    )
    if not subname:
        if has_copyable_shape:
            try:
                return transformed_shape_copy(obj, space, body=body)
            except WalterRpcError:
                return raw_shape
        return raw_shape
    if "." not in subname and has_copyable_shape:
        try:
            base = transformed_shape_copy(obj, space, body=body)
            return extract_sub_element_shape(base, subname)
        except WalterRpcError:
            pass
    sub_shape = obj.getSubObject(subname)
    if sub_shape is None:
        return None
    if space == "object_shape" or not callable(getattr(sub_shape, "copy", None)):
        return sub_shape
    try:
        copied = sub_shape.copy()
        obj_gp = global_placement(obj)
        if space == "world" and obj_gp is not None:
            copied.Placement = obj_gp.multiply(copied.Placement)
            return copied
        if space == "body_local" and body is not None:
            body_gp = global_placement(body)
            if body_gp is not None and obj_gp is not None:
                copied.Placement = body_gp.inverse().multiply(
                    obj_gp.multiply(copied.Placement)
                )
                return copied
        return sub_shape
    except Exception:
        return sub_shape


def get_selection(
    gui: Any,
    *,
    doc_name: Any = None,
    coordinate_space: Any = "object_shape",
) -> dict[str, Any]:
    """Inspect native GUI selection and its subelement geometry."""
    if doc_name is not None and (not isinstance(doc_name, str) or not doc_name):
        raise WalterRpcError("INVALID_REQUEST", "doc_name must be a non-empty string")
    parsed_space = validate_coordinate_space(coordinate_space)
    active = gui.ActiveDocument
    if doc_name is None and active is None:
        raise WalterRpcError("NO_ACTIVE_DOCUMENT", "FreeCAD GUI has no active document")
    target_name = doc_name or active.Document.Name
    selected = gui.Selection.getSelectionEx(target_name)
    items: list[dict[str, Any]] = []
    tracked_world: list[tuple[str, Any]] = []
    for selection in selected:
        obj = selection.Object
        body = owner_body(obj)
        effective_space = (
            "object_shape"
            if parsed_space == "body_local" and body is None
            else parsed_space
        )
        subelements = list(selection.SubElementNames) or [""]
        for subname in subelements:
            shape = _resolve_selection_shape(obj, subname, effective_space, body=body)
            world_shape = (
                shape
                if effective_space == "world"
                else _resolve_selection_shape(obj, subname, "world", body=body)
            )
            body_local_shape = (
                shape
                if body is not None and effective_space == "body_local"
                else (
                    _resolve_selection_shape(obj, subname, "body_local", body=body)
                    if body is not None
                    else None
                )
            )
            item: dict[str, Any] = {
                "Name": sanitize_model_string(obj.Name),
                "Label": sanitize_model_string(obj.Label),
                "TypeId": sanitize_model_string(obj.TypeId),
                "untrusted_model_metadata": True,
                "SubElement": sanitize_model_string(subname) if subname else None,
                "coordinate_space": effective_space,
                "owner_body": sanitize_model_string(body.Name) if body is not None else None,
                "bounding_box": _bounding_box(shape),
                "geometry": _geometry(shape),
                "provenance": _provenance(obj),
            }
            world_bbox = _bounding_box(world_shape)
            if world_bbox is not None:
                item["world_bounding_box"] = world_bbox
            if body is not None:
                body_local_bbox = _bounding_box(body_local_shape)
                if body_local_bbox is not None:
                    item["body_local_bounding_box"] = body_local_bbox
            items.append(item)
            label = f"{obj.Name}.{subname}" if subname else obj.Name
            tracked_world.append((label, world_shape))
    payload: dict[str, Any] = {
        "doc_name": sanitize_model_string(target_name),
        "coordinate_space": parsed_space,
        "selection": items,
        "untrusted_model_metadata": True,
    }
    if len(items) == 2:
        (l1, s1), (l2, s2) = tracked_world
        if (
            s1 is not None
            and s2 is not None
            and callable(getattr(s1, "distToShape", None))
        ):
            payload["selection_distance"] = measure_shape_distance(l1, s1, l2, s2)
    return payload

