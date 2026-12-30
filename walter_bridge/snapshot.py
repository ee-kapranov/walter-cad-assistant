"""Deterministic semantic snapshots of the live FreeCAD document DAG."""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any

from walter_bridge.inspector import (
    expression_value,
    mesh_metrics,
    qualified_object_name,
    sanitize_model_string,
)
from walter_bridge.protocol import WalterRpcError

SNAPSHOT_SUFFIX = ".fcstd.snapshot.json"
MAX_IS_VALID_FACES = 1500

_IGNORED_PROPERTIES = {
    "ExpressionEngine",
    "Label",
    "Label2",
    "Placement",
    "Proxy",
    "Shape",
    "Visibility",
}


def _json_number(value: Any) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise WalterRpcError(
            "VERIFICATION_FAILED",
            "Snapshot geometry contains a non-finite number",
        )
    return 0.0 if number == 0 else number


def _compact_value(value: Any) -> Any:
    if isinstance(value, str):
        return sanitize_model_string(value)
    if value is None or isinstance(value, (int, bool)):
        return value
    if isinstance(value, float):
        return _json_number(value)
    if hasattr(value, "Value") and hasattr(value, "Unit"):
        preferred = (
            value.getUserPreferred()
            if hasattr(value, "getUserPreferred")
            else None
        )
        if isinstance(preferred, tuple) and len(preferred) >= 3:
            factor = float(preferred[1])
            return {
                "value": _json_number(float(value.Value) * factor),
                "unit": sanitize_model_string(preferred[2]),
            }
        return {
            "value": _json_number(value.Value),
            "unit": sanitize_model_string(value.Unit),
        }
    if (
        hasattr(value, "x")
        and hasattr(value, "y")
        and hasattr(value, "z")
    ):
        return [
            _json_number(value.x),
            _json_number(value.y),
            _json_number(value.z),
        ]
    if isinstance(value, (list, tuple)):
        return [_compact_value(item) for item in value]
    return None


def _reference_names(
    value: Any,
    *,
    owner_document: Any = None,
) -> list[str] | str | None:
    if isinstance(value, str):
        return sanitize_model_string(value)
    if (
        isinstance(value, tuple)
        and len(value) == 2
        and hasattr(value[0], "Name")
        and isinstance(value[1], str)
    ):
        target_name = qualified_object_name(value[0], owner_document)
        return (
            sanitize_model_string(f"{target_name}::{value[1]}")
            if value[1]
            else target_name
        )
    if not isinstance(value, (list, tuple)):
        return (
            qualified_object_name(value, owner_document)
            if getattr(value, "Name", None) is not None
            else None
        )
    references: list[str] = []
    for item in value:
        if isinstance(item, tuple) and item and hasattr(item[0], "Name"):
            references.append(
                sanitize_model_string(
                    "::".join(
                        [
                            qualified_object_name(item[0], owner_document),
                            *[str(part) for part in item[1:] if part],
                        ]
                    )
                )
            )
        elif hasattr(item, "Name"):
            references.append(qualified_object_name(item, owner_document))
        else:
            return None
    return references


def _property_value(obj: Any, property_name: str) -> Any:
    property_type = str(obj.getTypeIdOfProperty(property_name))
    lowered = property_type.lower()
    try:
        value = getattr(obj, property_name)
    except (AttributeError, RuntimeError):
        return None
    if "link" in lowered:
        return _reference_names(value, owner_document=getattr(obj, "Document", None))
    if "placement" in lowered:
        placement = value
        rotation = placement.Rotation
        axis = rotation.Axis
        return {
            "base": [
                _json_number(placement.Base.x),
                _json_number(placement.Base.y),
                _json_number(placement.Base.z),
            ],
            "axis": [
                _json_number(axis.x),
                _json_number(axis.y),
                _json_number(axis.z),
            ],
            "angle_degrees": _json_number(math.degrees(rotation.Angle)),
        }
    if isinstance(value, (str, int, float, bool)):
        return _compact_value(value)
    if hasattr(value, "Value") and hasattr(value, "Unit"):
        return _compact_value(value)
    return None


def _expressions(
    obj: Any,
    property_names: set[str] | None = None,
) -> list[dict[str, str]]:
    names = (
        sorted(property_names)
        if property_names is not None
        else sorted(
            str(item[0])
            for item in getattr(obj, "ExpressionEngine", [])
            if isinstance(item, (list, tuple)) and len(item) >= 2
        )
    )
    return sorted(
        [
            {
                "property": sanitize_model_string(name),
                "expression": sanitize_model_string(expression),
            }
            for name in names
            if (expression := expression_value(obj, name)) is not None
        ],
        key=lambda item: item["property"],
    )


def _shape_metrics(obj: Any) -> dict[str, Any] | None:
    shape = getattr(obj, "Shape", None)
    if shape is None or getattr(shape, "isNull", lambda: True)():
        return None
    box = shape.BoundBox
    face_count = len(shape.Faces)
    skip_validity = face_count > MAX_IS_VALID_FACES
    result: dict[str, Any] = {
        "bounding_box": {
            "x_min": _json_number(box.XMin),
            "y_min": _json_number(box.YMin),
            "z_min": _json_number(box.ZMin),
            "x_max": _json_number(box.XMax),
            "y_max": _json_number(box.YMax),
            "z_max": _json_number(box.ZMax),
            "x_length": _json_number(box.XLength),
            "y_length": _json_number(box.YLength),
            "z_length": _json_number(box.ZLength),
        },
        "area": _json_number(getattr(shape, "Area", 0.0)),
        "volume": _json_number(getattr(shape, "Volume", 0.0)),
        "is_valid": None if skip_validity else bool(shape.isValid()),
        "is_closed": bool(shape.isClosed()),
        "solid_count": len(shape.Solids),
        "face_count": face_count,
        "edge_count": len(shape.Edges),
        "vertex_count": len(shape.Vertexes),
    }
    if skip_validity:
        result["validity_check_skipped"] = True
    return result


def _constraint_value(constraint: Any) -> dict[str, Any]:
    result: dict[str, Any] = {"type": str(constraint.Type)}
    for name in (
        "First",
        "FirstPos",
        "Second",
        "SecondPos",
        "Third",
        "ThirdPos",
        "isDriving",
        "isInVirtualSpace",
        "isActive",
    ):
        value = getattr(constraint, name, None)
        if value is not None:
            result[name] = _compact_value(value)
    value = getattr(constraint, "Value", None)
    if value is not None:
        result["value"] = _json_number(value)
    return result


def _sketch_dof(sketch: Any) -> int | None:
    if isinstance(getattr(sketch, "SolverMessages", None), dict):
        return int(sketch.SolverMessages.get("dof", getattr(sketch, "DoF", -1)))
    if hasattr(sketch, "DoF"):
        return int(sketch.DoF)
    return None


def _sketch_summary(sketch: Any) -> dict[str, Any] | None:
    if not sketch.TypeId.startswith("Sketcher::"):
        return None
    return {
        "geometry_count": int(sketch.GeometryCount),
        "constraint_count": int(sketch.ConstraintCount),
        "fully_constrained": bool(sketch.FullyConstrained),
        "solver_dof": _sketch_dof(sketch),
    }


_DIMENSIONAL_CONSTRAINT_TYPES = frozenset(
    {
        "Distance",
        "DistanceX",
        "DistanceY",
        "Radius",
        "Diameter",
        "Angle",
        "Weight",
        "SnellsLaw",
    }
)


def _constraint_name(sketch: Any, constraint: Any, index: int) -> str:
    """Read a sketch constraint's name across FreeCAD 1.x and 26.x APIs."""
    raw_name = getattr(constraint, "Name", None)
    if not raw_name:
        getter = getattr(sketch, "getConstraintName", None)
        if callable(getter):
            try:
                raw_name = getter(index)
            except (AttributeError, RuntimeError):
                raw_name = None
    return sanitize_model_string(raw_name) if raw_name else ""


def _sketch_dimensions(sketch: Any) -> dict[str, Any] | None:
    """Return summary plus only dimensional or named sketch constraints."""
    summary = _sketch_summary(sketch)
    if summary is None:
        return None
    dimensions: list[dict[str, Any]] = []
    for index, constraint in enumerate(sketch.Constraints):
        ctype = str(constraint.Type)
        name = _constraint_name(sketch, constraint, index)
        if ctype not in _DIMENSIONAL_CONSTRAINT_TYPES and not name:
            continue
        item: dict[str, Any] = {"index": index, "type": ctype}
        value = getattr(constraint, "Value", None)
        if value is not None:
            item["value"] = _json_number(value)
        if name:
            item["name"] = name
        if getattr(constraint, "isDriving", True) is False:
            item["isDriving"] = False
        if getattr(constraint, "isActive", True) is False:
            item["isActive"] = False
        if getattr(constraint, "isInVirtualSpace", False) is True:
            item["isInVirtualSpace"] = True
        dimensions.append(item)
    return {
        **summary,
        "dimensions": dimensions,
    }


def compact_sketch_payload(sketch_payload: dict[str, Any]) -> dict[str, Any]:
    """Strip default/sentinel fields from a sketch payload for compact queries."""
    constraints = sketch_payload.get("constraints")
    if not isinstance(constraints, list):
        return dict(sketch_payload)
    compacted_constraints: list[dict[str, Any]] = []
    for raw in constraints:
        if not isinstance(raw, dict):
            compacted_constraints.append(raw)
            continue
        item = dict(raw)
        if item.get("name") in (None, ""):
            item.pop("name", None)
        if item.get("isDriving") is True:
            item.pop("isDriving", None)
        if item.get("isInVirtualSpace") is False:
            item.pop("isInVirtualSpace", None)
        if item.get("isActive") is True:
            item.pop("isActive", None)
        if item.get("Second") == -2000:
            item.pop("Second", None)
            item.pop("SecondPos", None)
        if item.get("Third") == -2000:
            item.pop("Third", None)
            item.pop("ThirdPos", None)
        compacted_constraints.append(item)
    return {
        **sketch_payload,
        "constraints": compacted_constraints,
    }


def _sketch_metrics(sketch: Any) -> dict[str, Any] | None:
    summary = _sketch_summary(sketch)
    if summary is None:
        return None
    constraints = []
    for index, constraint in enumerate(sketch.Constraints):
        item = _constraint_value(constraint)
        item["name"] = _constraint_name(sketch, constraint, index) or None
        item["index"] = index
        constraints.append(item)
    return {
        **summary,
        "constraints": constraints,
    }


def _property_map(
    obj: Any,
    property_names: set[str] | None = None,
) -> dict[str, Any]:
    properties: dict[str, Any] = {}
    for name in sorted(obj.PropertiesList):
        if name in _IGNORED_PROPERTIES:
            continue
        if property_names is not None and name not in property_names:
            continue
        value = _property_value(obj, name)
        if value is not None:
            properties[name] = value
    return properties


def semantic_object(
    obj: Any,
    *,
    fields: set[str] | None = None,
    property_names: set[str] | None = None,
) -> dict[str, Any]:
    """Return one object's deterministic semantic payload."""
    selected_fields = fields if fields is not None else {
        "identity",
        "properties",
        "expressions",
        "shape",
        "sketch",
    }
    payload: dict[str, Any] = {
        "Name": sanitize_model_string(obj.Name),
        "Label": sanitize_model_string(obj.Label),
        "TypeId": sanitize_model_string(obj.TypeId),
    }
    if "identity" in selected_fields:
        owner_document = getattr(obj, "Document", None)
        payload.update(
            {
                "Parents": sorted(
                    qualified_object_name(parent, owner_document)
                    for parent in obj.InList
                ),
                "Children": sorted(
                    qualified_object_name(child, owner_document)
                    for child in obj.OutList
                ),
            }
        )
    if "expressions" in selected_fields:
        payload["expressions"] = _expressions(obj, property_names)
    if "properties" in selected_fields:
        payload["properties"] = _property_map(obj, property_names)
    if "shape" in selected_fields:
        shape = _shape_metrics(obj)
        if shape is not None:
            payload["shape"] = shape
        mesh = mesh_metrics(obj)
        if mesh is not None:
            payload["mesh"] = mesh
    if "sketch" in selected_fields:
        sketch = _sketch_metrics(obj)
        if sketch is not None:
            payload["sketch"] = sketch
    if "sketch_summary" in selected_fields:
        summary = _sketch_summary(obj)
        if summary is not None:
            payload["sketch_summary"] = summary
    if "sketch_dimensions" in selected_fields:
        dimensions = _sketch_dimensions(obj)
        if dimensions is not None:
            payload["sketch_dimensions"] = dimensions
    return payload


def semantic_snapshot(document: Any, state_revision: int) -> dict[str, Any]:
    """Build a JSON-safe semantic representation without mutating the document."""
    return {
        "schema_version": 1,
        "document": {
            "Name": sanitize_model_string(document.Name),
            "Label": sanitize_model_string(document.Label),
            "FileName": sanitize_model_string(document.FileName or ""),
            "saved": bool(document.isSaved()),
            "state_revision": int(state_revision),
        },
        "objects": [semantic_object(obj) for obj in document.Objects],
    }


def _output_path(document: Any, params: dict[str, Any]) -> tuple[Path, bool]:
    raw_path = params.get("output_path")
    if raw_path is None:
        source_name = str(document.FileName or "")
        if not source_name:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "Unsaved documents require an explicit output_path",
            )
        output_path = Path(source_name).with_suffix(SNAPSHOT_SUFFIX)
    elif not isinstance(raw_path, str) or not raw_path.strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "output_path must be a non-empty string when provided",
        )
    else:
        output_path = Path(raw_path).expanduser().resolve()
    output_path = output_path.resolve()
    if not output_path.name.lower().endswith(SNAPSHOT_SUFFIX):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"output_path must end with {SNAPSHOT_SUFFIX}",
            data={"output_path": str(output_path)},
        )
    if not output_path.parent.is_dir():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "output_path parent directory does not exist",
            data={"output_path": str(output_path)},
        )
    overwrite = params.get("overwrite", False)
    if not isinstance(overwrite, bool):
        raise WalterRpcError("INVALID_REQUEST", "overwrite must be a boolean")
    if output_path.exists() and not overwrite:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "output_path already exists; set overwrite=true to replace it",
            data={"output_path": str(output_path)},
        )
    return output_path, overwrite


def _temporary_path(output_path: Path) -> Path:
    descriptor, raw_path = tempfile.mkstemp(
        prefix=f".{output_path.stem}.walter-",
        suffix=".tmp",
        dir=output_path.parent,
    )
    os.close(descriptor)
    return Path(raw_path)


def export_semantic_snapshot(
    document: Any,
    state_revision: int,
    params: dict[str, Any],
) -> dict[str, Any]:
    """Serialize and atomically publish one deterministic semantic snapshot."""
    output_path, overwrite = _output_path(document, params)
    payload = json.dumps(
        semantic_snapshot(document, state_revision),
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        indent=2,
    ).encode("utf-8") + b"\n"
    digest = hashlib.sha256(payload).hexdigest()
    temporary_path = _temporary_path(output_path)
    try:
        temporary_path.write_bytes(payload)
        if output_path.exists() and not overwrite:
            raise WalterRpcError(
                "EXPORT_FAILED",
                "output_path appeared while the snapshot was being written",
                data={"output_path": str(output_path)},
            )
        os.replace(temporary_path, output_path)
    except WalterRpcError:
        raise
    except Exception as exc:
        raise WalterRpcError(
            "EXPORT_FAILED",
            f"Semantic snapshot export failed: {exc}",
            data={"output_path": str(output_path)},
        ) from exc
    finally:
        if temporary_path.exists():
            temporary_path.unlink()
    return {
        "doc_name": document.Name,
        "state_revision": int(state_revision),
        "output_path": str(output_path),
        "byte_size": len(payload),
        "sha256": digest,
        "schema_version": 1,
        "object_count": len(document.Objects),
    }
