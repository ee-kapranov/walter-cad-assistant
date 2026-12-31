"""Document/object metrics, metadata sanitization, and tree hygiene helpers."""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import unicodedata
from itertools import combinations
from typing import Any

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


def qualified_object_name(obj: Any, owner_document: Any = None) -> str:
    """Return 'DocName#ObjectName' for cross-document objects, else 'ObjectName'."""
    name = sanitize_model_string(getattr(obj, "Name", obj))
    if owner_document is None:
        return name
    owner_name = getattr(owner_document, "Name", None)
    obj_document = getattr(obj, "Document", None)
    obj_doc_name = getattr(obj_document, "Name", None)
    if (
        isinstance(owner_name, str)
        and owner_name
        and isinstance(obj_doc_name, str)
        and obj_doc_name
        and obj_doc_name != owner_name
    ):
        return sanitize_model_string(f"{obj_doc_name}#{getattr(obj, 'Name', obj)}")
    return name


def resolve_object_reference(
    document: Any,
    object_name: Any,
    *,
    app: Any = None,
    source_doc_name: Any = None,
    expected_types: set[str] | None = None,
) -> tuple[Any, Any]:
    """Resolve an object in document or another open document via source_doc_name or 'Doc#Obj'."""
    if not isinstance(object_name, str) or not object_name.strip():
        raise WalterRpcError("INVALID_REQUEST", "object_name must be a non-empty string")
    raw_name = object_name.strip()
    parsed_source_doc: str | None = None
    if source_doc_name is not None:
        if not isinstance(source_doc_name, str) or not source_doc_name.strip():
            raise WalterRpcError(
                "INVALID_REQUEST",
                "source_doc_name must be a non-empty string",
            )
        parsed_source_doc = source_doc_name.strip()
    if "#" in raw_name:
        parts = raw_name.split("#")
        if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Invalid cross-document object reference {raw_name!r}; "
                "expected 'DocName#ObjectName'",
            )
        parsed_doc, parsed_obj = parts[0].strip(), parts[1].strip()
        if parsed_source_doc is not None and parsed_doc != parsed_source_doc:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Conflicting source document names {parsed_source_doc!r} and {parsed_doc!r}",
                data={
                    "source_doc_name": parsed_source_doc,
                    "reference_doc_name": parsed_doc,
                    "object_name": raw_name,
                },
            )
        effective_doc_name, effective_obj_name = parsed_doc, parsed_obj
    else:
        effective_doc_name, effective_obj_name = parsed_source_doc, raw_name

    if effective_doc_name is None or effective_doc_name == getattr(document, "Name", None):
        target_document = document
    else:
        if app is None:
            try:
                import FreeCAD as app  # type: ignore[no-redef]
            except ImportError as exc:
                raise WalterRpcError(
                    "NO_ACTIVE_DOCUMENT",
                    f"Document {effective_doc_name!r} is not open",
                    data={"doc_name": effective_doc_name},
                ) from exc
        target_document = resolve_document(app, effective_doc_name)

    obj = target_document.getObject(effective_obj_name)
    if obj is None:
        if target_document is not document:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Object {effective_obj_name!r} was not found in document "
                f"{target_document.Name!r}",
                data={
                    "doc_name": target_document.Name,
                    "object_name": effective_obj_name,
                },
            )
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {effective_obj_name!r} was not found",
        )
    if expected_types is not None and obj.TypeId not in expected_types:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {effective_obj_name!r} has type {obj.TypeId!r}",
            data={
                "object_name": effective_obj_name,
                "expected_types": sorted(expected_types),
                "actual_type": obj.TypeId,
            },
        )
    return target_document, obj


def validate_cross_document_link(owner_document: Any, source_document: Any) -> None:
    """Validate that both documents are saved to disk before creating an App::PropertyXLink."""
    if source_document is owner_document:
        return
    if hasattr(owner_document, "FileName") and not str(
        getattr(owner_document, "FileName", "") or ""
    ).strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Target document {owner_document.Name!r} must be saved to disk "
            "before creating cross-document links",
            data={"doc_name": owner_document.Name, "unsaved_document": "target"},
        )
    if hasattr(source_document, "FileName") and not str(
        getattr(source_document, "FileName", "") or ""
    ).strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Source document {source_document.Name!r} must be saved to disk "
            "before creating cross-document links",
            data={
                "source_doc_name": source_document.Name,
                "unsaved_document": "source",
            },
        )


def resolve_document(app: Any, doc_name: Any = None) -> Any:
    """Resolve an explicit document or the active one."""
    if doc_name is not None and (not isinstance(doc_name, str) or not doc_name):
        raise WalterRpcError("INVALID_REQUEST", "doc_name must be a non-empty string")
    list_docs = getattr(app, "listDocuments", None)
    open_documents = (
        sorted(str(name) for name in list_docs()) if callable(list_docs) else []
    )
    if doc_name is not None:
        if doc_name not in open_documents:
            raise WalterRpcError(
                "NO_ACTIVE_DOCUMENT",
                f"Document {doc_name!r} is not open",
                data={"doc_name": doc_name, "open_documents": open_documents},
            )
        return app.getDocument(doc_name)
    document = app.ActiveDocument
    if document is None:
        raise WalterRpcError(
            "NO_ACTIVE_DOCUMENT",
            "FreeCAD has no active document",
            data={"open_documents": open_documents},
        )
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
    owner_document = getattr(obj, "Document", None)
    return {
        "Name": sanitize_model_string(obj.Name),
        "Label": sanitize_model_string(obj.Label),
        "TypeId": sanitize_model_string(obj.TypeId),
        "State": [sanitize_model_string(state) for state in obj.State],
        "Parents": list(
            dict.fromkeys(
                qualified_object_name(parent, owner_document) for parent in obj.InList
            )
        ),
        "Children": list(
            dict.fromkeys(
                qualified_object_name(child, owner_document) for child in obj.OutList
            )
        ),
        "Visibility": visibility,
        "Status": [sanitize_model_string(item) for item in status],
    }


def relationship_names(obj: Any, attribute: str, depth: int) -> list[str]:
    """Return relationship names in deterministic breadth-first order."""
    owner_document = getattr(obj, "Document", None)
    names: list[str] = []
    seen = {(getattr(owner_document, "Name", None), obj.Name)}
    pending = [(related, 1) for related in getattr(obj, attribute, [])]
    while pending:
        related, level = pending.pop(0)
        related_key = (
            getattr(getattr(related, "Document", None), "Name", None),
            related.Name,
        )
        if related_key in seen:
            continue
        seen.add(related_key)
        names.append(qualified_object_name(related, owner_document))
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
    if bool(getattr(document, "Partial", False)):
        warnings.append(
            {
                "code": "PARTIAL_DOCUMENT",
                "object_name": sanitize_model_string(document.Name),
                "label": sanitize_model_string(getattr(document, "Label", document.Name)),
                "message": (
                    "Document is partially loaded (FreeCAD PartialDoc); unreferenced "
                    "objects may be omitted and recomputes are blocked. Call "
                    "open_document or activate_document to load it fully."
                ),
                "recommended_rpc": "open_document",
                "file_path": sanitize_model_string(getattr(document, "FileName", "") or ""),
            }
        )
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
    if hasattr(obj, "LinkedObject"):
        with contextlib.suppress(AttributeError, RuntimeError):
            owner_doc = getattr(obj, "Document", None)
            linked = getattr(obj, "LinkedObject", None)
            if linked is None:
                linked_repr: Any = None
            elif (
                isinstance(linked, tuple)
                and len(linked) == 2
                and hasattr(linked[0], "Name")
            ):
                sub = linked[1]
                sub_repr: Any = (
                    tuple(str(item) for item in sub)
                    if isinstance(sub, (list, tuple))
                    else str(sub)
                )
                linked_repr = (qualified_object_name(linked[0], owner_doc), sub_repr)
            elif hasattr(linked, "Name"):
                linked_repr = qualified_object_name(linked, owner_doc)
            else:
                linked_repr = sanitize_model_string(linked)
            parts.append(("linked_object", linked_repr))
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



def _clean_round(value: float, digits: int = 4) -> float:
    rounded = round(float(value), digits)
    return 0.0 if rounded == 0 else rounded


def _round_numbers(value: Any, *, digits: int = 4) -> Any:
    if isinstance(value, float):
        return _clean_round(value, digits)
    if isinstance(value, list):
        return [_round_numbers(item, digits=digits) for item in value]
    if isinstance(value, dict):
        return {key: _round_numbers(item, digits=digits) for key, item in value.items()}
    return value


COORDINATE_SPACES = frozenset({"object_shape", "body_local", "world"})
_INTERIOR_UV_FRACTIONS = (
    (0.25, 0.25),
    (0.75, 0.25),
    (0.25, 0.75),
    (0.75, 0.75),
    (0.25, 0.5),
    (0.75, 0.5),
    (0.5, 0.25),
    (0.5, 0.75),
    (0.125, 0.125),
    (0.875, 0.125),
    (0.125, 0.875),
    (0.875, 0.875),
)


def validate_coordinate_space(value: Any) -> str:
    """Validate and normalize coordinate_space to object_shape, body_local, or world."""
    if value is None:
        return "object_shape"
    if not isinstance(value, str) or value not in COORDINATE_SPACES:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"coordinate_space must be one of {sorted(COORDINATE_SPACES)}",
        )
    return value


def owner_body(obj: Any) -> Any | None:
    """Return the owning PartDesign::Body for obj, or None if not inside a Body."""
    if obj is None:
        return None
    if getattr(obj, "TypeId", "") == "PartDesign::Body":
        return obj
    get_parent = getattr(obj, "getParentGeoFeatureGroup", None)
    if callable(get_parent):
        try:
            parent = get_parent()
        except Exception:
            parent = None
        if parent is not None and getattr(parent, "TypeId", "") == "PartDesign::Body":
            return parent
    for parent in getattr(obj, "InList", ()) or ():
        if getattr(parent, "TypeId", "") == "PartDesign::Body":
            return parent
    doc = getattr(obj, "Document", None)
    if doc is not None:
        for candidate in getattr(doc, "Objects", ()) or ():
            if getattr(candidate, "TypeId", "") != "PartDesign::Body":
                continue
            group = getattr(candidate, "Group", ()) or ()
            out_list = getattr(candidate, "OutList", ()) or ()
            if obj in group or obj in out_list:
                return candidate
    return None


def global_placement(obj: Any) -> Any | None:
    """Return global Placement for obj, walking parent groups for App::Link."""
    if obj is None:
        return None
    get_gp = getattr(obj, "getGlobalPlacement", None)
    if callable(get_gp):
        try:
            return get_gp()
        except Exception:
            pass
    placement = getattr(obj, "Placement", None)
    if placement is None:
        return None
    acc = placement
    seen: set[int] = {id(obj)}
    current = obj
    while True:
        get_parent = getattr(current, "getParentGeoFeatureGroup", None)
        if not callable(get_parent):
            break
        try:
            parent = get_parent()
        except Exception:
            break
        if parent is None or id(parent) in seen:
            break
        seen.add(id(parent))
        parent_gp = getattr(parent, "getGlobalPlacement", None)
        if callable(parent_gp):
            try:
                return parent_gp().multiply(acc)
            except Exception:
                pass
        parent_placement = getattr(parent, "Placement", None)
        if parent_placement is not None:
            acc = parent_placement.multiply(acc)
        current = parent
    return acc


def transformed_shape_copy(
    obj: Any,
    coordinate_space: str,
    *,
    body: Any = None,
) -> Any:
    """Return obj's shape in object_shape, body_local, or world coordinates."""
    shape = getattr(obj, "Shape", None)
    if shape is None or getattr(shape, "isNull", lambda: True)():
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {obj.Name!r} has no auditable shape",
            data={"object_name": obj.Name, "object_type": getattr(obj, "TypeId", "")},
        )
    if coordinate_space == "object_shape":
        return shape
    copy_shape = getattr(shape, "copy", None)
    if not callable(copy_shape):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {obj.Name!r} shape does not support private copying",
            data={"object_name": obj.Name, "object_type": getattr(obj, "TypeId", "")},
        )
    shape_copy = copy_shape()
    if coordinate_space == "world":
        gp = global_placement(obj)
        if gp is not None:
            shape_copy.Placement = gp
        return shape_copy
    target_body = body if body is not None else owner_body(obj)
    if target_body is None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {obj.Name!r} does not belong to a PartDesign::Body; "
            "coordinate_space='body_local' requires an owning Body",
            data={
                "object_name": obj.Name,
                "coordinate_space": "body_local",
            },
        )
    body_gp = global_placement(target_body)
    obj_gp = global_placement(obj)
    if body_gp is not None and obj_gp is not None:
        shape_copy.Placement = body_gp.inverse().multiply(obj_gp)
    return shape_copy


def extract_sub_element_shape(shape: Any, sub_element: str) -> Any:
    """Extract a Face/Edge/Vertex sub-shape by name from shape."""
    if not isinstance(sub_element, str) or not sub_element.strip():
        raise WalterRpcError("INVALID_REQUEST", "sub_element must be a non-empty string")
    name = sub_element.strip()
    get_element = getattr(shape, "getElement", None)
    if callable(get_element):
        try:
            sub = get_element(name)
        except Exception as exc:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Sub-element {name!r} was not found: {exc}",
                data={"sub_element": name},
            ) from exc
        if sub is None or getattr(sub, "isNull", lambda: False)():
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Sub-element {name!r} was not found",
                data={"sub_element": name},
            )
        return sub
    for prefix, attr in (("Face", "Faces"), ("Edge", "Edges"), ("Vertex", "Vertexes")):
        if name.startswith(prefix) and name[len(prefix) :].isdigit():
            index = int(name[len(prefix) :])
            elements = list(getattr(shape, attr, ()) or ())
            if 1 <= index <= len(elements):
                return elements[index - 1]
            break
    raise WalterRpcError(
        "INVALID_REQUEST",
        f"Sub-element {name!r} was not found",
        data={"sub_element": name},
    )


def _unit_vec(vec: Any) -> list[float] | None:
    if vec is None:
        return None
    if isinstance(vec, (list, tuple)):
        if len(vec) != 3:
            return None
        coords = [float(vec[0]), float(vec[1]), float(vec[2])]
    elif all(hasattr(vec, axis) for axis in ("x", "y", "z")):
        coords = [float(vec.x), float(vec.y), float(vec.z)]
    else:
        return None
    if not all(math.isfinite(c) for c in coords):
        return None
    mag = math.sqrt(sum(c * c for c in coords))
    if not math.isfinite(mag) or mag <= 0.0:
        return None
    return [0.0 if (c / mag) == 0 else (c / mag) for c in coords]


def face_normal(face: Any) -> list[float] | None:
    """Compute unit face normal at an interior point, handling trimmed faces."""
    if face is None:
        return None
    param_range = getattr(face, "ParameterRange", None)
    if (
        isinstance(param_range, (list, tuple))
        and len(param_range) == 4
        and all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))
            for v in param_range
        )
    ):
        u0, u1, v0, v1 = (float(v) for v in param_range)
        candidates: list[tuple[float, float]] = []
        com = getattr(face, "CenterOfMass", None)
        surface = getattr(face, "Surface", None)
        param_fn = getattr(surface, "parameter", None) if surface is not None else None
        if com is not None and callable(param_fn):
            try:
                cu, cv = param_fn(com)
                cu_f, cv_f = float(cu), float(cv)
                if (
                    math.isfinite(cu_f)
                    and math.isfinite(cv_f)
                    and min(u0, u1) <= cu_f <= max(u0, u1)
                    and min(v0, v1) <= cv_f <= max(v0, v1)
                ):
                    candidates.append((cu_f, cv_f))
            except Exception:
                pass
        candidates.append(((u0 + u1) / 2.0, (v0 + v1) / 2.0))
        for fu, fv in _INTERIOR_UV_FRACTIONS:
            candidates.append((u0 + (u1 - u0) * fu, v0 + (v1 - v0) * fv))
        value_at = getattr(face, "valueAt", None)
        is_inside = getattr(face, "isInside", None)
        if callable(value_at) and callable(is_inside):
            for u, v in candidates:
                try:
                    pt = value_at(u, v)
                    if is_inside(pt, 1e-4, True):
                        normal = _unit_vec(face.normalAt(u, v))
                        if normal is not None:
                            return normal
                except Exception:
                    continue
        try:
            normal = _unit_vec(face.normalAt((u0 + u1) / 2.0, (v0 + v1) / 2.0))
            if normal is not None:
                return normal
        except Exception:
            pass
    normal_at = getattr(face, "normalAt", None)
    if callable(normal_at):
        try:
            return _unit_vec(normal_at(0.5, 0.5))
        except Exception:
            return None
    return None


def _rotate_axis(rotation: Any, x: float, y: float, z: float) -> list[float]:
    try:
        from FreeCAD import Vector

        vec = Vector(x, y, z)
    except ImportError:
        from types import SimpleNamespace

        vec = SimpleNamespace(x=x, y=y, z=z)
    rotated = rotation.multVec(vec)
    coords = [float(rotated.x), float(rotated.y), float(rotated.z)]
    return [0.0 if c == 0 else c for c in coords]


def plane_basis_metrics(obj: Any) -> dict[str, Any] | None:
    """Return world/body-local basis for Sketcher::SketchObject and PartDesign::Plane."""
    if getattr(obj, "TypeId", "") not in {"Sketcher::SketchObject", "PartDesign::Plane"}:
        return None
    gp = global_placement(obj)
    if gp is None:
        return None
    origin_world = [
        0.0 if float(gp.Base.x) == 0 else float(gp.Base.x),
        0.0 if float(gp.Base.y) == 0 else float(gp.Base.y),
        0.0 if float(gp.Base.z) == 0 else float(gp.Base.z),
    ]
    rotation = gp.Rotation
    origin_body_local: list[float] | None = None
    body = owner_body(obj)
    if body is not None:
        body_gp = global_placement(body)
        if body_gp is not None:
            local_p = body_gp.inverse().multiply(gp)
            origin_body_local = [
                0.0 if float(local_p.Base.x) == 0 else float(local_p.Base.x),
                0.0 if float(local_p.Base.y) == 0 else float(local_p.Base.y),
                0.0 if float(local_p.Base.z) == 0 else float(local_p.Base.z),
            ]
    raw_support = getattr(obj, "AttachmentSupport", None) or getattr(obj, "Support", None)
    support: list[str] | None = None
    if isinstance(raw_support, (list, tuple)) and raw_support:
        first_ref = raw_support[0]
        if isinstance(first_ref, (list, tuple)) and len(first_ref) >= 1:
            ref_obj = first_ref[0]
            sub_raw = first_ref[1] if len(first_ref) >= 2 else ""
            if isinstance(sub_raw, (list, tuple)):
                sub_str = str(sub_raw[0]) if sub_raw else ""
            else:
                sub_str = str(sub_raw or "")
            support = [
                qualified_object_name(ref_obj, getattr(obj, "Document", None)),
                sanitize_model_string(sub_str),
            ]
    return {
        "origin_world": origin_world,
        "origin_body_local": origin_body_local,
        "local_x_world": _rotate_axis(rotation, 1.0, 0.0, 0.0),
        "local_y_world": _rotate_axis(rotation, 0.0, 1.0, 0.0),
        "normal_world": _rotate_axis(rotation, 0.0, 0.0, 1.0),
        "support": support,
    }


def _bbox_dict(shape: Any) -> dict[str, float]:
    box = shape.BoundBox
    return {
        "x_min": 0.0 if float(box.XMin) == 0 else float(box.XMin),
        "y_min": 0.0 if float(box.YMin) == 0 else float(box.YMin),
        "z_min": 0.0 if float(box.ZMin) == 0 else float(box.ZMin),
        "x_max": 0.0 if float(box.XMax) == 0 else float(box.XMax),
        "y_max": 0.0 if float(box.YMax) == 0 else float(box.YMax),
        "z_max": 0.0 if float(box.ZMax) == 0 else float(box.ZMax),
    }


def spatial_metrics(
    obj: Any,
    *,
    coordinate_space: str = "object_shape",
) -> dict[str, Any] | None:
    """Return owner_body and bounding boxes in requested and world frames."""
    shape = getattr(obj, "Shape", None)
    if (
        shape is None
        or getattr(shape, "isNull", lambda: True)()
        or not hasattr(shape, "BoundBox")
    ):
        return None
    body = owner_body(obj)
    effective_space = (
        "object_shape"
        if coordinate_space == "body_local" and body is None
        else coordinate_space
    )
    bbox = _bbox_dict(transformed_shape_copy(obj, effective_space, body=body))
    world_bbox = (
        bbox
        if effective_space == "world"
        else _bbox_dict(transformed_shape_copy(obj, "world"))
    )
    return {
        "coordinate_space": effective_space,
        "owner_body": sanitize_model_string(body.Name) if body is not None else None,
        "bounding_box": bbox,
        "world_bounding_box": world_bbox,
    }


def measure_shape_distance(
    first_label: str,
    first_shape: Any,
    second_label: str,
    second_shape: Any,
) -> dict[str, Any]:
    """Measure exact minimum distance and closest world points via distToShape."""
    try:
        dist, points, _info = first_shape.distToShape(second_shape)
    except Exception as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Distance measurement failed for {first_label!r} and {second_label!r}: {exc}",
            data={"first": first_label, "second": second_label},
        ) from exc
    distance_mm = float(dist)
    if not math.isfinite(distance_mm) or distance_mm < 0.0:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Distance measurement returned invalid value for {first_label!r} and {second_label!r}",
            data={"first": first_label, "second": second_label, "distance": distance_mm},
        )
    if not points:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Distance measurement returned no witness points for "
            f"{first_label!r} and {second_label!r}",
            data={"first": first_label, "second": second_label},
        )
    p1, p2 = points[0]
    result: dict[str, Any] = {
        "first": sanitize_model_string(first_label),
        "second": sanitize_model_string(second_label),
        "distance_mm": _clean_round(distance_mm, 6),
        "point_first_world": [
            _clean_round(float(p1.x), 6),
            _clean_round(float(p1.y), 6),
            _clean_round(float(p1.z), 6),
        ],
        "point_second_world": [
            _clean_round(float(p2.x), 6),
            _clean_round(float(p2.y), 6),
            _clean_round(float(p2.z), 6),
        ],
    }
    if (
        getattr(first_shape, "ShapeType", "") == "Face"
        and getattr(second_shape, "ShapeType", "") == "Face"
    ):
        n1 = face_normal(first_shape)
        n2 = face_normal(second_shape)
        if n1 is not None and n2 is not None:
            dot = max(-1.0, min(1.0, n1[0] * n2[0] + n1[1] * n2[1] + n1[2] * n2[2]))
            angle_deg = math.degrees(math.acos(dot))
            result["normal_angle_deg"] = _clean_round(angle_deg, 4)
            result["parallel"] = bool(angle_deg <= 0.01 or abs(angle_deg - 180.0) <= 0.01)
    return result


def compact_shape_summary(obj: Any) -> dict[str, Any] | None:
    """Extract compact rounded shape metrics for a mutated FreeCAD object."""
    if obj is None:
        return None
    try:
        shape = getattr(obj, "Shape", None)
        if (
            shape is None
            or getattr(shape, "isNull", lambda: True)()
            or not hasattr(shape, "BoundBox")
        ):
            return None
        summary: dict[str, Any] = {}
        box = shape.BoundBox
        bounds = {
            "x_min": float(box.XMin),
            "y_min": float(box.YMin),
            "z_min": float(box.ZMin),
            "x_max": float(box.XMax),
            "y_max": float(box.YMax),
            "z_max": float(box.ZMax),
        }
        if all(math.isfinite(val) for val in bounds.values()):
            summary["bounding_box"] = {
                key: 0.0 if val == 0 else val for key, val in bounds.items()
            }
        if hasattr(shape, "Volume"):
            volume = float(shape.Volume)
            if math.isfinite(volume):
                summary["volume"] = 0.0 if volume == 0 else volume
        if hasattr(shape, "Solids"):
            summary["solid_count"] = len(shape.Solids)
        face_count: int | None = None
        if hasattr(shape, "Faces"):
            face_count = len(shape.Faces)
            summary["face_count"] = face_count
        if face_count is not None and face_count > 1500:
            summary["is_valid"] = None
            summary["validity_check_skipped"] = True
        elif hasattr(shape, "isValid"):
            summary["is_valid"] = bool(shape.isValid())
        if not summary:
            return None
        return _round_numbers(summary)
    except (AttributeError, RuntimeError, TypeError, ValueError):
        return None
