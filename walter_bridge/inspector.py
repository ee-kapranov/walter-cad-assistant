"""Compact live-document and native selection inspection."""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import unicodedata
from itertools import combinations
from typing import Any

from knowledge.index import ensure_project_memory_scaffold
from walter_bridge.project import resolve_project_root
from walter_bridge.protocol import WalterRpcError

_COMMON_PROPERTIES = {
    "ExpressionEngine",
    "Label",
    "Label2",
    "Placement",
    "Proxy",
    "Shape",
    "Visibility",
}
MAX_METADATA_LENGTH = 512
MAX_SUB_ELEMENT_SCAN = 2000


def sanitize_model_string(value: Any, *, limit: int = MAX_METADATA_LENGTH) -> str:
    """Bound and strip control and invisible formatting from CAD metadata."""
    text = str(value)
    return "".join(
        character
        for character in text
        if unicodedata.category(character) not in {"Cc", "Cf", "Cs"}
    )[:limit]


def resolve_document(app: Any, doc_name: Any = None) -> Any:
    """Resolve an explicit document or the active one."""
    if doc_name is not None and (not isinstance(doc_name, str) or not doc_name):
        raise WalterRpcError("INVALID_REQUEST", "doc_name must be a non-empty string")
    if doc_name is not None:
        if doc_name not in app.listDocuments():
            raise WalterRpcError(
                "NO_ACTIVE_DOCUMENT",
                f"Document {doc_name!r} is not open",
                data={"doc_name": doc_name},
            )
        return app.getDocument(doc_name)
    document = app.ActiveDocument
    if document is None:
        raise WalterRpcError("NO_ACTIVE_DOCUMENT", "FreeCAD has no active document")
    return document


def compact_value(value: Any) -> Any:
    """Return JSON-safe FreeCAD property values."""
    if isinstance(value, str):
        return sanitize_model_string(value)
    if value is None or isinstance(value, (int, float, bool)):
        return value
    if hasattr(value, "Value") and hasattr(value, "Unit"):
        return {
            "value": float(value.Value),
            "unit": sanitize_model_string(value.Unit),
        }
    if hasattr(value, "x") and hasattr(value, "y") and hasattr(value, "z"):
        return [float(value.x), float(value.y), float(value.z)]
    if isinstance(value, (list, tuple)):
        return [compact_value(item) for item in value]
    return sanitize_model_string(value)


def expression_value(obj: Any, property_name: str) -> str | None:
    """Read one expression across FreeCAD 1.x and 26.x property APIs."""
    for item in getattr(obj, "ExpressionEngine", []):
        if (
            isinstance(item, (list, tuple))
            and len(item) >= 2
            and str(item[0]) == property_name
        ):
            return str(item[1]) or None
    get_expression = getattr(obj, "getExpression", None)
    if callable(get_expression):
        expression = get_expression(property_name)
        return str(expression) if expression else None
    return None


def mesh_metrics(obj: Any) -> dict[str, Any] | None:
    """Return bounded, JSON-safe metrics for a native Mesh::Feature."""
    if getattr(obj, "TypeId", "") != "Mesh::Feature":
        return None
    mesh = getattr(obj, "Mesh", None)
    if mesh is None:
        raise WalterRpcError(
            "MESH_FAILED",
            f"Mesh object {obj.Name!r} has no mesh payload",
            data={"object_name": obj.Name},
        )
    try:
        box = mesh.BoundBox
        topology_points, topology_facets = mesh.Topology
        points = sorted(
            tuple(round(float(component), 9) for component in point)
            for point in topology_points
        )
        point_coordinates = [
            tuple(round(float(component), 9) for component in point)
            for point in topology_points
        ]
        canonical_facets = sorted(
            tuple(sorted(point_coordinates[int(index)] for index in facet))
            for facet in topology_facets
        )
        placement = getattr(obj, "getGlobalPlacement", None)
        world_placement = placement() if callable(placement) else obj.Placement
        rotation = world_placement.Rotation
        axis = rotation.Axis
        hash_payload = {
            "points": points,
            "facets": canonical_facets,
            "placement": {
                "base": [
                    round(float(world_placement.Base.x), 9),
                    round(float(world_placement.Base.y), 9),
                    round(float(world_placement.Base.z), 9),
                ],
                "axis": [
                    round(float(axis.x), 9),
                    round(float(axis.y), 9),
                    round(float(axis.z), 9),
                ],
                "angle_degrees": round(math.degrees(float(rotation.Angle)), 9),
            },
        }
        digest = hashlib.sha256(
            json.dumps(
                hash_payload,
                allow_nan=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        placement_payload = {
            "base": [
                float(world_placement.Base.x),
                float(world_placement.Base.y),
                float(world_placement.Base.z),
            ],
            "axis": [float(axis.x), float(axis.y), float(axis.z)],
            "angle_degrees": math.degrees(float(rotation.Angle)),
        }
        return {
            "object_type": "Mesh::Feature",
            "facet_count": int(mesh.CountFacets),
            "point_count": int(mesh.CountPoints),
            "is_solid": bool(mesh.isSolid()),
            "is_manifold": not bool(mesh.hasNonManifolds()),
            "has_non_uniform_orientation": bool(
                mesh.hasNonUniformOrientedFacets()
            ),
            "volume_mm3": float(mesh.Volume),
            "area_mm2": float(mesh.Area),
            "bounding_box_mm": {
                "x_min": float(box.XMin),
                "y_min": float(box.YMin),
                "z_min": float(box.ZMin),
                "x_max": float(box.XMax),
                "y_max": float(box.YMax),
                "z_max": float(box.ZMax),
            },
            "placement": placement_payload,
            "mesh_sha256": digest,
        }
    except WalterRpcError:
        raise
    except (AttributeError, RuntimeError, TypeError, ValueError) as exc:
        raise WalterRpcError(
            "MESH_FAILED",
            f"Mesh inspection failed for object {obj.Name!r}: {exc}",
            data={"object_name": obj.Name, "object_type": obj.TypeId},
        ) from exc


def object_summary(obj: Any, *, include_visibility: bool = True) -> dict[str, Any]:
    """Serialize the stable identity of a FreeCAD object."""
    visibility: bool | None = None
    view_object = getattr(obj, "ViewObject", None)
    if include_visibility and view_object is not None:
        visibility = bool(view_object.Visibility)
    status = obj.getStatusString() if hasattr(obj, "getStatusString") else []
    if isinstance(status, str):
        status = [status] if status else []
    return {
        "Name": sanitize_model_string(obj.Name),
        "Label": sanitize_model_string(obj.Label),
        "TypeId": sanitize_model_string(obj.TypeId),
        "State": [sanitize_model_string(state) for state in obj.State],
        "Parents": list(
            dict.fromkeys(sanitize_model_string(parent.Name) for parent in obj.InList)
        ),
        "Children": list(
            dict.fromkeys(sanitize_model_string(child.Name) for child in obj.OutList)
        ),
        "Visibility": visibility,
        "Status": [sanitize_model_string(item) for item in status],
    }


def relationship_names(obj: Any, attribute: str, depth: int) -> list[str]:
    """Return relationship names in deterministic breadth-first order."""
    names: list[str] = []
    seen = {obj.Name}
    pending = [(related, 1) for related in getattr(obj, attribute, [])]
    while pending:
        related, level = pending.pop(0)
        if related.Name in seen:
            continue
        seen.add(related.Name)
        names.append(sanitize_model_string(related.Name))
        if level < depth:
            pending.extend(
                (child, level + 1)
                for child in getattr(related, attribute, [])
            )
    return names


def parameter_sets(
    document: Any,
    object_names: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Serialize VarSet values and legacy Spreadsheet metadata."""
    result: list[dict[str, Any]] = []
    for obj in document.Objects:
        if object_names is not None and obj.Name not in object_names:
            continue
        if obj.TypeId == "App::VarSet":
            properties = {}
            for name in obj.PropertiesList:
                if name in _COMMON_PROPERTIES:
                    continue
                try:
                    properties[name] = {
                        "value": compact_value(getattr(obj, name)),
                        "expression": compact_value(expression_value(obj, name)),
                    }
                except (AttributeError, RuntimeError) as exc:
                    properties[name] = {
                        "read_error": sanitize_model_string(exc)
                    }
            result.append(
                {
                    **object_summary(obj, include_visibility=False),
                    "Properties": properties,
                }
            )
        elif obj.TypeId == "Spreadsheet::Sheet":
            cells = []
            for alias in obj.PropertiesList:
                if alias.startswith("Alias_"):
                    cells.append(alias.removeprefix("Alias_"))
            result.append(
                {
                    **object_summary(obj, include_visibility=False),
                    "LegacySpreadsheet": True,
                    "Aliases": sorted(sanitize_model_string(cell) for cell in cells),
                }
            )
    return result


def _world_bound_box(obj: Any) -> dict[str, float]:
    shape = getattr(obj, "Shape", None)
    if shape is None or shape.isNull():
        raise ValueError("shape is null")
    world_shape = shape.copy()
    get_global_placement = getattr(obj, "getGlobalPlacement", None)
    if callable(get_global_placement):
        world_shape.Placement = get_global_placement()
    box = world_shape.BoundBox
    return {
        "x_min": float(box.XMin),
        "y_min": float(box.YMin),
        "z_min": float(box.ZMin),
        "x_max": float(box.XMax),
        "y_max": float(box.YMax),
        "z_max": float(box.ZMax),
    }


def _duplicate_geometry(
    first: dict[str, Any],
    second: dict[str, Any],
) -> tuple[bool, dict[str, float]]:
    scale = max(abs(first["volume"]), abs(second["volume"]), 1e-12)
    volume_ratio = abs(first["volume"] - second["volume"]) / scale
    bounding_box_delta = max(
        abs(first["bounding_box"][key] - second["bounding_box"][key])
        for key in (
            "x_min",
            "y_min",
            "z_min",
            "x_max",
            "y_max",
            "z_max",
        )
    )
    return (
        volume_ratio <= 0.001 and bounding_box_delta <= 0.1,
        {
            "volume_ratio": volume_ratio,
            "max_bounding_box_delta_mm": bounding_box_delta,
        },
    )


def _varset_signature(obj: Any) -> str:
    properties: dict[str, Any] = {}
    for name in sorted(obj.PropertiesList):
        if name in _COMMON_PROPERTIES:
            continue
        try:
            expression = expression_value(obj, name)
            properties[name] = {
                "value": compact_value(getattr(obj, name)),
                "expression": compact_value(expression),
            }
        except (AttributeError, RuntimeError) as exc:
            properties[name] = {"read_error": sanitize_model_string(exc)}
    return json.dumps(properties, ensure_ascii=False, sort_keys=True)


def tree_hygiene_warnings(document: Any) -> list[dict[str, Any]]:
    """Return deterministic warnings for duplicate and orphaned model-tree nodes."""
    warnings: list[dict[str, Any]] = []
    bodies = [
        obj for obj in document.Objects if obj.TypeId == "PartDesign::Body"
    ]
    measurable_bodies: list[dict[str, Any]] = []
    for body in bodies:
        shape = getattr(body, "Shape", None)
        solid_count = len(getattr(shape, "Solids", [])) if shape is not None else 0
        members = list(getattr(body, "Group", []))
        if members == []:
            members = list(getattr(body, "OutList", []))
        is_empty = shape is None or shape.isNull() or solid_count == 0 or not members
        if is_empty:
            warnings.append(
                {
                    "code": "EMPTY_BODY",
                    "object_name": body.Name,
                    "label": body.Label,
                    "message": (
                        "PartDesign Body has no measurable solid or native features"
                    ),
                    "cleanup_rpc": "cleanup_model_tree",
                    "recommended_delete_object_names": [body.Name],
                }
            )
        if not getattr(body, "InList", []) and not getattr(body, "OutList", []):
            warnings.append(
                {
                    "code": "ORPHANED_BODY",
                    "object_name": body.Name,
                    "label": body.Label,
                    "message": "PartDesign Body is not connected to the model DAG",
                    "cleanup_rpc": "cleanup_model_tree",
                    "recommended_delete_object_names": [body.Name],
                }
            )
        if shape is None or shape.isNull() or solid_count == 0:
            continue
        try:
            measurable_bodies.append(
                {
                    "name": body.Name,
                    "label": body.Label,
                    "volume": float(shape.Volume),
                    "bounding_box": _world_bound_box(body),
                }
            )
        except (AttributeError, RuntimeError, TypeError, ValueError) as exc:
            warnings.append(
                {
                    "code": "TREE_HYGIENE_INSPECTION_ERROR",
                    "object_name": body.Name,
                    "label": body.Label,
                    "message": "Body geometry could not be measured for duplicate checks",
                    "diagnostics": sanitize_model_string(exc),
                }
            )
    for first, second in combinations(measurable_bodies, 2):
        duplicate, metrics = _duplicate_geometry(first, second)
        if not duplicate:
            continue
        warnings.append(
            {
                "code": "DUPLICATE_BODY_GEOMETRY",
                "object_names": [first["name"], second["name"]],
                "labels": [first["label"], second["label"]],
                "message": (
                    "Bodies have matching volume and bounding boxes and may be "
                    "duplicate geometry"
                ),
                "metrics": metrics,
                "cleanup_rpc": "cleanup_model_tree",
                "recommended_delete_object_names": [second["name"]],
            }
        )
    varsets_by_signature: dict[str, list[Any]] = {}
    for varset in document.Objects:
        if varset.TypeId == "App::VarSet":
            varsets_by_signature.setdefault(_varset_signature(varset), []).append(
                varset
            )
    for duplicate_varsets in varsets_by_signature.values():
        for first, second in combinations(duplicate_varsets, 2):
            warnings.append(
                {
                    "code": "DUPLICATE_VARSET",
                    "object_names": [first.Name, second.Name],
                    "labels": [first.Label, second.Label],
                    "message": "VarSets expose identical property values and expressions",
                    "cleanup_rpc": "cleanup_model_tree",
                    "recommended_delete_object_names": [second.Name],
                }
            )
    return sorted(
        warnings,
        key=lambda warning: (
            warning["code"],
            warning.get("object_name", ""),
            tuple(warning.get("object_names", [])),
        ),
    )


def _is_assembly_editor(editor: Any) -> bool:
    if str(getattr(editor, "TypeId", "")) == "AssemblyGui::ViewProviderAssembly":
        return True
    edited_object = getattr(editor, "Object", None)
    is_derived_from = getattr(edited_object, "isDerivedFrom", None)
    return bool(
        callable(is_derived_from)
        and is_derived_from("Assembly::AssemblyObject")
    )


def is_edit_mode_active(
    app: Any,
    document: Any,
    gui: Any | None = None,
) -> bool:
    """Return whether a GUI modal edit state must block a bridge mutation."""
    if not bool(getattr(app, "GuiUp", False)):
        return False
    if gui is None:
        try:
            import FreeCADGui as gui
        except ImportError as exc:
            raise WalterRpcError(
                "GUI_UNAVAILABLE",
                "FreeCAD reported GUI mode but FreeCADGui could not be imported",
            ) from exc
    control = getattr(gui, "Control", None)
    active_dialog = getattr(control, "activeDialog", None)
    if callable(active_dialog):
        dialog = active_dialog()
        if dialog is not None and dialog is not False:
            return True
    gui_document = (
        getattr(gui, "getDocument", lambda _name: None)(document.Name)
        or getattr(gui, "ActiveDocument", None)
    )
    if gui_document is None:
        return False
    get_in_edit = getattr(gui_document, "getInEdit", None)
    if not callable(get_in_edit):
        return False
    editor = get_in_edit()
    return editor is not None and not _is_assembly_editor(editor)


def _object_fingerprint(obj: Any) -> tuple[Any, ...]:
    """Compute a lightweight comparable fingerprint for delta change detection."""
    summary = object_summary(obj)
    parts: list[Any] = [
        summary["Label"],
        summary["TypeId"],
        tuple(summary["State"]),
        tuple(summary["Parents"]),
        tuple(summary["Children"]),
        summary["Visibility"],
        tuple(summary["Status"]),
    ]
    type_id = getattr(obj, "TypeId", "")
    if type_id == "App::VarSet":
        var_entries = []
        for prop_name in sorted(getattr(obj, "PropertiesList", ())):
            if prop_name in _COMMON_PROPERTIES:
                continue
            try:
                val = compact_value(getattr(obj, prop_name))
                expr = compact_value(expression_value(obj, prop_name))
                var_entries.append((prop_name, repr(val), repr(expr)))
            except (AttributeError, RuntimeError):
                var_entries.append((prop_name, "<error>", ""))
        parts.append(("varset", tuple(var_entries)))
    elif type_id == "Spreadsheet::Sheet":
        aliases = sorted(
            prop_name.removeprefix("Alias_")
            for prop_name in getattr(obj, "PropertiesList", ())
            if prop_name.startswith("Alias_")
        )
        sheet_entries = []
        for alias in aliases:
            try:
                sheet_entries.append((alias, repr(compact_value(getattr(obj, alias)))))
            except (AttributeError, RuntimeError):
                sheet_entries.append((alias, "<error>"))
        parts.append(("sheet", tuple(sheet_entries)))
    else:
        shape = getattr(obj, "Shape", None)
        if shape is not None:
            try:
                is_null = shape.isNull()
                if not is_null:
                    box = shape.BoundBox
                    parts.append(
                        (
                            "shape",
                            round(float(getattr(shape, "Volume", 0.0)), 4),
                            round(float(getattr(shape, "Area", 0.0)), 4),
                            round(float(box.XMin), 4),
                            round(float(box.YMin), 4),
                            round(float(box.ZMin), 4),
                            round(float(box.XMax), 4),
                            round(float(box.YMax), 4),
                            round(float(box.ZMax), 4),
                        )
                    )
            except (AttributeError, RuntimeError, TypeError, ValueError):
                pass
        if type_id == "Sketcher::SketchObject":
            parts.append(
                (
                    "sketch",
                    getattr(obj, "GeometryCount", None),
                    getattr(obj, "ConstraintCount", None),
                )
            )
        extra_props = []
        for prop_name in ("Length", "Width", "Height", "Radius", "Angle", "Placement"):
            if hasattr(obj, prop_name):
                with contextlib.suppress(AttributeError, RuntimeError):
                    extra_props.append((prop_name, repr(compact_value(getattr(obj, prop_name)))))
        if extra_props:
            parts.append(("props", tuple(extra_props)))
    return tuple(parts)


def build_revision_snapshot(
    document: Any,
    *,
    depth: int = 2,
) -> dict[str, dict[str, Any]]:
    """Capture unfiltered per-object summaries and fingerprints for delta inspect."""
    snapshot: dict[str, dict[str, Any]] = {}
    for obj in document.Objects:
        summary = object_summary(obj)
        if depth == 0:
            summary.pop("Parents", None)
            summary.pop("Children", None)
        else:
            summary["Parents"] = relationship_names(obj, "InList", depth)
            summary["Children"] = relationship_names(obj, "OutList", depth)
        mesh = mesh_metrics(obj)
        if mesh is not None:
            summary.update(mesh)
        snapshot[obj.Name] = {
            "summary": summary,
            "fingerprint": _object_fingerprint(obj),
            "filter_text": f"{obj.Name}\n{obj.Label}\n{obj.TypeId}".lower(),
        }
    return snapshot


def _matches_object_filter(summary: dict[str, Any], object_filter: str | None) -> bool:
    if object_filter is None:
        return True
    text = f"{summary.get('Name', '')}\n{summary.get('Label', '')}\n{summary.get('TypeId', '')}"
    return object_filter.lower() in text.lower()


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
        scaffold = ensure_project_memory_scaffold(file_path)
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


def _round_numbers(value: Any, *, digits: int = 4) -> Any:
    if isinstance(value, float):
        return round(value, digits)
    if isinstance(value, list):
        return [_round_numbers(item, digits=digits) for item in value]
    if isinstance(value, dict):
        return {key: _round_numbers(item, digits=digits) for key, item in value.items()}
    return value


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
    offset: Any = 0,
    limit: Any = 100,
    doc_name: Any = None,
) -> dict[str, Any]:
    """Query stable Face, Edge, and Vertex topology metadata for one object."""
    if not isinstance(object_name, str) or not object_name:
        raise WalterRpcError("INVALID_REQUEST", "object_name must be a non-empty string")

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
        ("face", "Face", list(getattr(shape, "Faces", []))),
        ("edge", "Edge", list(getattr(shape, "Edges", []))),
        ("vertex", "Vertex", list(getattr(shape, "Vertexes", []))),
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
    }
    if compact:
        raw_filters = {key: value for key, value in raw_filters.items() if value is not None}
    result: dict[str, Any] = {
        "schema_version": 1,
        "doc_name": sanitize_model_string(document.Name),
        "untrusted_model_metadata": True,
        "state_revision": int(state_revision),
        "object": obj_info,
        "coordinate_space": "object_shape",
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
        result["normal"] = compact_value(shape.normalAt(0.5, 0.5))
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


def get_selection(gui: Any, *, doc_name: Any = None) -> dict[str, Any]:
    """Inspect native GUI selection and its subelement geometry."""
    if doc_name is not None and (not isinstance(doc_name, str) or not doc_name):
        raise WalterRpcError("INVALID_REQUEST", "doc_name must be a non-empty string")
    active = gui.ActiveDocument
    if doc_name is None and active is None:
        raise WalterRpcError("NO_ACTIVE_DOCUMENT", "FreeCAD GUI has no active document")
    target_name = doc_name or active.Document.Name
    selected = gui.Selection.getSelectionEx(target_name)
    items: list[dict[str, Any]] = []
    for selection in selected:
        obj = selection.Object
        subelements = list(selection.SubElementNames) or [""]
        for subname in subelements:
            shape = obj.getSubObject(subname) if subname else getattr(obj, "Shape", None)
            items.append(
                {
                    "Name": sanitize_model_string(obj.Name),
                    "Label": sanitize_model_string(obj.Label),
                    "TypeId": sanitize_model_string(obj.TypeId),
                    "untrusted_model_metadata": True,
                    "SubElement": sanitize_model_string(subname) if subname else None,
                    "bounding_box": _bounding_box(shape),
                    "geometry": _geometry(shape),
                    "provenance": _provenance(obj),
                }
            )
    return {
        "doc_name": sanitize_model_string(target_name),
        "selection": items,
        "untrusted_model_metadata": True,
    }
