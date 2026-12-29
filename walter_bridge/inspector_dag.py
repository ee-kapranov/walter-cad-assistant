"""Live DAG inspection and bounded semantic document querying."""

from __future__ import annotations

from typing import Any

from walter_bridge.inspector_metrics import (
    _matches_object_filter,
    _round_numbers,
    build_revision_snapshot,
    is_edit_mode_active,
    mesh_metrics,
    object_summary,
    parameter_sets,
    relationship_names,
    resolve_document,
    sanitize_model_string,
    tree_hygiene_warnings,
)
from walter_bridge.project import resolve_project_root
from walter_bridge.protocol import WalterRpcError


def _inspector_module() -> Any:
    import walter_bridge.inspector as inspector_mod

    return inspector_mod


def inspect_document(
    app: Any,
    state_revision: int,
    *,
    doc_name: Any = None,
    depth: Any = 2,
    object_filter: Any = None,
    offset: Any = 0,
    limit: Any = 200,
    since_revision: Any = None,
    revision_observer: Any = None,
) -> dict[str, Any]:
    """Return a bounded compact DAG snapshot or revision delta."""
    if isinstance(depth, bool) or not isinstance(depth, int) or not 0 <= depth <= 20:
        raise WalterRpcError("INVALID_REQUEST", "depth must be an integer from 0 to 20")
    if object_filter is not None and (
        not isinstance(object_filter, str) or not object_filter
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "filter must be a non-empty string when provided",
        )
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise WalterRpcError("INVALID_REQUEST", "offset must be a non-negative integer")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
        raise WalterRpcError("INVALID_REQUEST", "limit must be an integer from 1 to 500")
    if since_revision is not None and (
        isinstance(since_revision, bool)
        or not isinstance(since_revision, int)
        or since_revision < 0
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "since_revision must be a non-negative integer",
        )
    if doc_name is None and app.ActiveDocument is None:
        empty: dict[str, Any] = {
            "has_active_document": False,
            "document_name": None,
            "file_path": None,
            "in_edit_mode": False,
            "project_root": None,
            "project_memory_dir": None,
            "state_revision": 0,
        }
        if since_revision is not None:
            empty.update(
                {
                    "since_revision": since_revision,
                    "delta": True,
                    "changed": since_revision != 0,
                    "added": [],
                    "modified": [],
                    "removed": [],
                }
            )
        return empty
    document = resolve_document(app, doc_name)
    file_path = sanitize_model_string(document.FileName or "") or None
    if since_revision is not None and since_revision == state_revision:
        if (
            revision_observer is not None
            and revision_observer.get_snapshot(document.Name, state_revision) is None
        ):
            revision_observer.record_snapshot(
                document.Name,
                state_revision,
                build_revision_snapshot(document, depth=depth),
            )
        return {
            "has_active_document": True,
            "document_name": sanitize_model_string(document.Name),
            "file_path": file_path,
            "in_edit_mode": is_edit_mode_active(app, document),
            "DocumentModified": bool(document.isSaved() is False),
            "state_revision": state_revision,
            "since_revision": since_revision,
            "delta": True,
            "changed": False,
            "added": [],
            "modified": [],
            "removed": [],
            "untrusted_model_metadata": True,
        }
    project_root = None
    project_memory_dir = None
    if file_path is not None:
        scaffold = _inspector_module().ensure_project_memory_scaffold(file_path)
        resolved_root = resolve_project_root(file_path)
        project_root = str(resolved_root)
        project_memory_dir = str(scaffold) if scaffold is not None else None
    current_snap: dict[str, dict[str, Any]] | None = None
    if revision_observer is not None or since_revision is not None:
        current_snap = build_revision_snapshot(document, depth=depth)
        if revision_observer is not None:
            revision_observer.record_snapshot(
                document.Name,
                state_revision,
                current_snap,
            )
    if since_revision is not None and current_snap is not None:
        prev_snap = (
            revision_observer.get_snapshot(document.Name, since_revision)
            if revision_observer is not None
            else None
        )
        if prev_snap is not None and since_revision < state_revision:
            dirty_names = revision_observer.dirty_objects_since(
                document.Name,
                since_revision,
                state_revision,
            )
            added: list[dict[str, Any]] = []
            modified: list[dict[str, Any]] = []
            removed: list[dict[str, Any]] = []
            changed_names: set[str] = set()
            for name, entry in current_snap.items():
                if name not in prev_snap:
                    changed_names.add(name)
                    if _matches_object_filter(entry["summary"], object_filter):
                        added.append({**entry["summary"], "untrusted_model_metadata": True})
                elif (
                    name in dirty_names
                    or entry["fingerprint"] != prev_snap[name]["fingerprint"]
                ):
                    changed_names.add(name)
                    if _matches_object_filter(entry["summary"], object_filter):
                        modified.append({**entry["summary"], "untrusted_model_metadata": True})
            for name, entry in prev_snap.items():
                if name not in current_snap and _matches_object_filter(
                    entry["summary"], object_filter
                ):
                    removed.append({**entry["summary"], "untrusted_model_metadata": True})
            return {
                "has_active_document": True,
                "document_name": sanitize_model_string(document.Name),
                "file_path": file_path,
                "in_edit_mode": is_edit_mode_active(app, document),
                "project_root": project_root,
                "project_memory_dir": project_memory_dir,
                "Name": sanitize_model_string(document.Name),
                "Label": sanitize_model_string(document.Label),
                "FileName": sanitize_model_string(document.FileName or ""),
                "untrusted_model_metadata": True,
                "DocumentModified": bool(document.isSaved() is False),
                "state_revision": state_revision,
                "since_revision": since_revision,
                "delta": True,
                "changed": True,
                "added": added,
                "modified": modified,
                "removed": removed,
                "parameter_sets": [
                    {**item, "untrusted_model_metadata": True}
                    for item in parameter_sets(document, changed_names)
                ],
                "tree_hygiene_warnings": tree_hygiene_warnings(document),
            }
    matched = []
    for obj in document.Objects:
        text = f"{obj.Name}\n{obj.Label}\n{obj.TypeId}".lower()
        if object_filter is not None and object_filter.lower() not in text:
            continue
        matched.append(obj)
    page = matched[offset : offset + limit]
    objects = []
    for obj in page:
        summary = object_summary(obj)
        if depth == 0:
            summary.pop("Parents")
            summary.pop("Children")
        else:
            summary["Parents"] = relationship_names(obj, "InList", depth)
            summary["Children"] = relationship_names(obj, "OutList", depth)
        mesh = mesh_metrics(obj)
        if mesh is not None:
            summary.update(mesh)
        objects.append(summary)
    bodies = [obj for obj in document.Objects if obj.TypeId == "PartDesign::Body"]
    payload: dict[str, Any] = {
        "has_active_document": True,
        "document_name": sanitize_model_string(document.Name),
        "file_path": file_path,
        "in_edit_mode": is_edit_mode_active(app, document),
        "project_root": project_root,
        "project_memory_dir": project_memory_dir,
        "Name": sanitize_model_string(document.Name),
        "Label": sanitize_model_string(document.Label),
        "FileName": sanitize_model_string(document.FileName or ""),
        "untrusted_model_metadata": True,
        "DocumentModified": bool(document.isSaved() is False),
        "state_revision": state_revision,
        "active_body": (
            sanitize_model_string(bodies[-1].Name) if bodies else None
        ),
        "total_count": len(matched),
        "returned_count": len(objects),
        "offset": offset,
        "limit": limit,
        "objects": [
            {**item, "untrusted_model_metadata": True}
            for item in objects
        ],
        "parameter_sets": [
            {**item, "untrusted_model_metadata": True}
            for item in parameter_sets(document, {obj.Name for obj in page})
        ],
        "tree_hygiene_warnings": tree_hygiene_warnings(document),
    }
    if since_revision is not None:
        payload["since_revision"] = since_revision
        payload["delta"] = False
        payload["changed"] = True
        payload["delta_fallback_reason"] = (
            "since_revision_ahead"
            if since_revision > state_revision
            else "baseline_unavailable"
        )
    return payload


def query_document(
    app: Any,
    state_revision: int,
    *,
    doc_name: Any = None,
    object_names: Any = None,
    type_ids: Any = None,
    type_id_contains: Any = None,
    name_contains: Any = None,
    name_patterns: Any = None,
    fields: Any = None,
    property_names: Any = None,
    shape_fields: Any = None,
    compact: Any = True,
    offset: Any = 0,
    limit: Any = 50,
) -> dict[str, Any]:
    """Query selected semantic DAG data without returning the entire document."""
    from walter_bridge.snapshot import semantic_object

    def string_list(value: Any, name: str, *, maximum: int) -> list[str] | None:
        if value is None:
            return None
        if (
            isinstance(value, bool)
            or not isinstance(value, list)
            or not value
            or len(value) > maximum
            or any(not isinstance(item, str) or not item for item in value)
        ):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"{name} must be a non-empty list of at most {maximum} strings",
            )
        if len(set(value)) != len(value):
            raise WalterRpcError("INVALID_REQUEST", f"{name} must not contain duplicates")
        return value

    exact_names = string_list(object_names, "object_names", maximum=200)
    selected_type_ids = string_list(type_ids, "type_ids", maximum=50)
    selected_type_patterns = string_list(type_id_contains, "type_id_contains", maximum=50)
    selected_name_patterns = string_list(name_patterns, "name_patterns", maximum=50)
    selected_properties = string_list(property_names, "property_names", maximum=100)
    selected_shape_fields = string_list(shape_fields, "shape_fields", maximum=9)
    allowed_shape_fields = {
        "bounding_box",
        "area",
        "volume",
        "is_valid",
        "is_closed",
        "solid_count",
        "face_count",
        "edge_count",
        "vertex_count",
    }
    if selected_shape_fields is not None:
        unsupported_shape_fields = sorted(set(selected_shape_fields) - allowed_shape_fields)
        if unsupported_shape_fields:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"shape_fields contains unsupported values: {unsupported_shape_fields}",
            )
    selected_fields = string_list(fields, "fields", maximum=6)
    allowed_fields = {
        "identity",
        "properties",
        "expressions",
        "shape",
        "sketch",
        "sketch_summary",
    }
    if selected_fields is not None:
        unsupported_fields = sorted(set(selected_fields) - allowed_fields)
        if unsupported_fields:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"fields contains unsupported values: {unsupported_fields}",
            )
    else:
        selected_fields = ["identity"]
    if not isinstance(compact, bool):
        raise WalterRpcError("INVALID_REQUEST", "compact must be a boolean")
    if name_contains is not None and (
        not isinstance(name_contains, str) or not name_contains
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "name_contains must be a non-empty string when provided",
        )
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise WalterRpcError("INVALID_REQUEST", "offset must be a non-negative integer")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
        raise WalterRpcError("INVALID_REQUEST", "limit must be an integer from 1 to 200")

    document = resolve_document(app, doc_name)
    exact_name_set = set(exact_names or [])
    type_id_set = set(selected_type_ids or [])
    type_patterns = [pattern.casefold() for pattern in (selected_type_patterns or [])]
    name_pats = [pattern.casefold() for pattern in (selected_name_patterns or [])]
    contains = name_contains.casefold() if name_contains is not None else None
    matched: list[Any] = []
    for obj in document.Objects:
        if exact_name_set and obj.Name not in exact_name_set:
            continue
        if type_id_set and obj.TypeId not in type_id_set:
            continue
        if type_patterns:
            type_text = obj.TypeId.casefold()
            if not any(pattern in type_text for pattern in type_patterns):
                continue
        if name_pats:
            name_text = f"{obj.Name}\n{obj.Label}".casefold()
            if not any(pattern in name_text for pattern in name_pats):
                continue
        identity_text = f"{obj.Name}\n{obj.Label}\n{obj.TypeId}".casefold()
        if contains is not None and contains not in identity_text:
            continue
        matched.append(obj)

    page_objects = matched[offset : offset + limit]
    page: list[dict[str, Any]] = []
    for obj in page_objects:
        item = semantic_object(
            obj,
            fields=set(selected_fields),
            property_names=(
                set(selected_properties) if selected_properties is not None else None
            ),
        )
        result: dict[str, Any] = {
            "Name": item["Name"],
            "Label": item["Label"],
            "TypeId": item["TypeId"],
        }
        if "identity" in selected_fields and not compact:
            result.update(
                {
                    "Parents": item["Parents"],
                    "Children": item["Children"],
                }
            )
        if "properties" in selected_fields:
            properties = item.get("properties", {})
            result["properties"] = (
                {
                    name: properties[name]
                    for name in selected_properties
                    if name in properties
                }
                if selected_properties is not None
                else properties
            )
        if "expressions" in selected_fields:
            expressions = item.get("expressions", [])
            result["expressions"] = (
                [
                    expression
                    for expression in expressions
                    if expression.get("property") in selected_properties
                ]
                if selected_properties is not None
                else expressions
            )
        if "shape" in selected_fields and "shape" in item:
            shape_payload = item["shape"]
            if selected_shape_fields is not None:
                shape_payload = {
                    field_name: shape_payload[field_name]
                    for field_name in selected_shape_fields
                    if field_name in shape_payload
                }
            result["shape"] = _round_numbers(shape_payload) if compact else shape_payload
        if "shape" in selected_fields and "mesh" in item:
            result["mesh"] = _round_numbers(item["mesh"]) if compact else item["mesh"]
        if "sketch" in selected_fields and "sketch" in item:
            result["sketch"] = item["sketch"]
        if "sketch_summary" in selected_fields and "sketch_summary" in item:
            result["sketch_summary"] = item["sketch_summary"]
        page.append(result)
    raw_filters: dict[str, Any] = {
        "object_names": exact_names,
        "type_ids": selected_type_ids,
        "type_id_contains": selected_type_patterns,
        "name_contains": name_contains,
        "name_patterns": selected_name_patterns,
        "fields": selected_fields,
        "property_names": selected_properties,
        "shape_fields": selected_shape_fields,
        "compact": compact,
    }
    if compact:
        raw_filters = {key: value for key, value in raw_filters.items() if value is not None}
    return {
        "schema_version": 1,
        "document": {
            "Name": sanitize_model_string(document.Name),
            "Label": sanitize_model_string(document.Label),
            "FileName": sanitize_model_string(document.FileName or ""),
            "saved": bool(document.isSaved()),
            "state_revision": int(state_revision),
        },
        "untrusted_model_metadata": True,
        "filters": raw_filters,
        "total_count": len(matched),
        "returned_count": len(page),
        "offset": offset,
        "limit": limit,
        "objects": [
            {**item, "untrusted_model_metadata": True}
            for item in page
        ],
    }

