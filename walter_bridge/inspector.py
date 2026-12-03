"""Compact live-document and native selection inspection."""

from __future__ import annotations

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
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "Value") and hasattr(value, "Unit"):
        return {
            "value": float(value.Value),
            "unit": str(value.Unit),
        }
    if hasattr(value, "x") and hasattr(value, "y") and hasattr(value, "z"):
        return [float(value.x), float(value.y), float(value.z)]
    if isinstance(value, (list, tuple)):
        return [compact_value(item) for item in value]
    return str(value)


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
        "Name": obj.Name,
        "Label": obj.Label,
        "TypeId": obj.TypeId,
        "State": [str(state) for state in obj.State],
        "Parents": list(dict.fromkeys(parent.Name for parent in obj.InList)),
        "Children": list(dict.fromkeys(child.Name for child in obj.OutList)),
        "Visibility": visibility,
        "Status": [str(item) for item in status],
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
        names.append(related.Name)
        if level < depth:
            pending.extend(
                (child, level + 1)
                for child in getattr(related, attribute, [])
            )
    return names


def parameter_sets(document: Any) -> list[dict[str, Any]]:
    """Serialize VarSet values and legacy Spreadsheet metadata."""
    result: list[dict[str, Any]] = []
    for obj in document.Objects:
        if obj.TypeId == "App::VarSet":
            properties = {}
            for name in obj.PropertiesList:
                if name in _COMMON_PROPERTIES:
                    continue
                try:
                    properties[name] = {
                        "value": compact_value(getattr(obj, name)),
                        "expression": obj.getExpression(name) or None,
                    }
                except (AttributeError, RuntimeError) as exc:
                    properties[name] = {"read_error": str(exc)}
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
                    "Aliases": sorted(cells),
                }
            )
    return result


def inspect_document(
    app: Any,
    state_revision: int,
    *,
    doc_name: Any = None,
    depth: Any = 2,
    object_filter: Any = None,
) -> dict[str, Any]:
    """Return a bounded compact DAG snapshot."""
    if isinstance(depth, bool) or not isinstance(depth, int) or not 0 <= depth <= 20:
        raise WalterRpcError("INVALID_REQUEST", "depth must be an integer from 0 to 20")
    if object_filter is not None and (
        not isinstance(object_filter, str) or not object_filter
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "filter must be a non-empty string when provided",
        )
    document = resolve_document(app, doc_name)
    objects = []
    for obj in document.Objects:
        text = f"{obj.Name}\n{obj.Label}\n{obj.TypeId}".lower()
        if object_filter is not None and object_filter.lower() not in text:
            continue
        summary = object_summary(obj)
        if depth == 0:
            summary.pop("Parents")
            summary.pop("Children")
        else:
            summary["Parents"] = relationship_names(obj, "InList", depth)
            summary["Children"] = relationship_names(obj, "OutList", depth)
        objects.append(summary)
    bodies = [obj for obj in document.Objects if obj.TypeId == "PartDesign::Body"]
    return {
        "Name": document.Name,
        "Label": document.Label,
        "FileName": str(document.FileName or ""),
        "DocumentModified": bool(document.isSaved() is False),
        "state_revision": state_revision,
        "active_body": bodies[-1].Name if bodies else None,
        "objects": objects,
        "parameter_sets": parameter_sets(document),
    }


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
        result.append({"Name": parent.Name, "Label": parent.Label, "TypeId": parent.TypeId})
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
                    "Name": obj.Name,
                    "Label": obj.Label,
                    "TypeId": obj.TypeId,
                    "SubElement": subname or None,
                    "bounding_box": _bounding_box(shape),
                    "geometry": _geometry(shape),
                    "provenance": _provenance(obj),
                }
            )
    return {"doc_name": target_name, "selection": items}
