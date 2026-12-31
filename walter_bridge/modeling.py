"""Native PartDesign, VarSet, and Sketcher modeling primitives."""

from __future__ import annotations

import re
from dataclasses import dataclass
from math import tau
from typing import Any

from walter_bridge.inspector import (
    compact_value,
    expression_value,
    object_summary,
    qualified_object_name,
    resolve_object_reference,
    sanitize_model_string,
    validate_cross_document_link,
)
from walter_bridge.protocol import WalterRpcError

_PROPERTY_TYPES = {
    "length": "App::PropertyLength",
    "angle": "App::PropertyAngle",
    "float": "App::PropertyFloat",
    "integer": "App::PropertyInteger",
    "boolean": "App::PropertyBool",
    "string": "App::PropertyString",
}
_ORIGIN_PLANES = {"XY_Plane", "XZ_Plane", "YZ_Plane"}
_ORIGIN_AXES = {"X_Axis", "Y_Axis", "Z_Axis"}
_DRESSUP_TYPES = {"PartDesign::Fillet", "PartDesign::Chamfer", "PartDesign::Draft"}
_PARAMETER_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_FACE_NAME = re.compile(r"^Face([1-9][0-9]*)$")
_EDGE_NAME = re.compile(r"^Edge([1-9][0-9]*)$")
_SUB_ELEMENT_NAMES = {"Edge": _EDGE_NAME, "Face": _FACE_NAME}
_SKETCH_FAILURES: dict[tuple[str, str], int] = {}


@dataclass
class _DressupInsertion:
    structural_base: Any
    final_tip: Any
    first_dressup: Any
    dressups: tuple[Any, ...]
    sub_elements: tuple[str, ...]
    inserted_objects: list[Any]
    last_structural_feature: Any


def _name(params: dict[str, Any], key: str, default: str | None = None) -> str:
    value = params.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise WalterRpcError("INVALID_REQUEST", f"{key} must be a non-empty string")
    return value.strip()


def _label(params: dict[str, Any], default: str) -> str:
    value = params.get("label", default)
    if not isinstance(value, str) or not value.strip():
        raise WalterRpcError("INVALID_REQUEST", "label must be a non-empty string")
    return value.strip()


def _number(
    params: dict[str, Any],
    key: str,
    *,
    default: float | None = None,
    positive: bool = False,
) -> float:
    value = params.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WalterRpcError("INVALID_REQUEST", f"{key} must be a number")
    result = float(value)
    if positive and result <= 0:
        raise WalterRpcError("INVALID_REQUEST", f"{key} must be greater than zero")
    return result


def _index(value: Any, key: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise WalterRpcError("INVALID_REQUEST", f"{key} must be an integer >= {minimum}")
    return value


def _point(value: Any, key: str) -> Any:
    from FreeCAD import Vector

    if (
        not isinstance(value, (list, tuple))
        or len(value) not in (2, 3)
        or any(isinstance(item, bool) or not isinstance(item, (int, float)) for item in value)
    ):
        raise WalterRpcError("INVALID_REQUEST", f"{key} must be a numeric 2D or 3D point")
    coordinates = list(value)
    if len(coordinates) == 2:
        coordinates.append(0.0)
    return Vector(*(float(item) for item in coordinates))


def _object(document: Any, name: str, expected_types: set[str] | None = None) -> Any:
    obj = document.getObject(name)
    if obj is None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {name!r} was not found")
    if expected_types is not None and obj.TypeId not in expected_types:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {name!r} has type {obj.TypeId!r}",
            data={
                "object_name": name,
                "expected_types": sorted(expected_types),
                "actual_type": obj.TypeId,
            },
        )
    return obj


def _body(document: Any, params: dict[str, Any]) -> Any:
    body_name = _name(params, "body_name")
    body = _object(document, body_name, {"PartDesign::Body"})
    return body


def _assert_single_solid(document: Any, body: Any) -> None:
    document.recompute()
    shape = getattr(body, "Shape", None)
    solids = list(getattr(shape, "Solids", [])) if shape is not None else []
    if len(solids) != 1:
        raise WalterRpcError(
            "RECOMPUTE_FAILED",
            f"Body {body.Name!r} must contain exactly one solid after the feature",
            data={"body_name": body.Name, "solid_count": len(solids)},
        )
    if shape is None or not shape.isValid():
        raise WalterRpcError(
            "RECOMPUTE_FAILED",
            f"Body {body.Name!r} has invalid geometry after the feature",
            data={"body_name": body.Name},
        )
    tip = getattr(body, "Tip", None)
    tip_shape = getattr(tip, "Shape", None)
    tip_solids = list(getattr(tip_shape, "Solids", [])) if tip_shape is not None else []
    if len(tip_solids) != 1 or tip_shape is None or not tip_shape.isValid():
        raise WalterRpcError(
            "RECOMPUTE_FAILED",
            f"Body tip {getattr(tip, 'Name', None)!r} has invalid or non-solid geometry",
            data={
                "body_name": body.Name,
                "tip_name": getattr(tip, "Name", None),
                "tip_solid_count": len(tip_solids),
            },
        )


def _assert_feature_single_solid(feature: Any) -> None:
    feature.recompute()
    shape = getattr(feature, "Shape", None)
    solids = list(getattr(shape, "Solids", [])) if shape is not None else []
    if len(solids) != 1 or shape is None or not shape.isValid():
        raise WalterRpcError(
            "RECOMPUTE_FAILED",
            f"Inserted feature {feature.Name!r} must produce one valid solid",
            data={
                "object_name": feature.Name,
                "solid_count": len(solids),
                "valid": bool(shape.isValid()) if shape is not None else False,
            },
        )


def _hide_consumed_sketch(sketch: Any) -> None:
    if hasattr(sketch, "Visibility"):
        sketch.Visibility = False
    import FreeCAD

    if bool(FreeCAD.GuiUp) and getattr(sketch, "ViewObject", None) is not None:
        sketch.ViewObject.Visibility = False


def _sketch_diagnostics(sketch: Any) -> dict[str, Any]:
    solver_messages = getattr(sketch, "SolverMessages", None)
    dof = int(getattr(sketch, "DoF", -1))
    if isinstance(solver_messages, dict):
        dof = int(solver_messages.get("dof", dof))
    solver_code = int(sketch.solve())
    return {
        "solver_ok": solver_code == 0,
        "solver_status": "ok" if solver_code == 0 else "failed",
        "fully_constrained": bool(sketch.FullyConstrained),
        "dof": dof,
        "conflicting_constraints": [int(item) for item in sketch.ConflictingConstraints],
        "redundant_constraints": [int(item) for item in sketch.RedundantConstraints],
        "partially_redundant_constraints": [
            int(item) for item in sketch.PartiallyRedundantConstraints
        ],
    }


def _sketch_failure_key(document: Any, sketch_name: str) -> tuple[str, str]:
    return str(document.Name), sketch_name


def _reset_sketch_failures(document: Any, sketch_name: str) -> None:
    _SKETCH_FAILURES.pop(_sketch_failure_key(document, sketch_name), None)


def _assert_sketch_fully_constrained(
    document: Any,
    sketch: Any,
    diagnostics: dict[str, Any],
) -> None:
    key = _sketch_failure_key(document, sketch.Name)
    if diagnostics["solver_ok"] and diagnostics["fully_constrained"]:
        _SKETCH_FAILURES.pop(key, None)
        return
    consecutive_failures = _SKETCH_FAILURES.get(key, 0) + 1
    _SKETCH_FAILURES[key] = consecutive_failures
    data = {
        "sketch_name": sketch.Name,
        "dof": int(diagnostics["dof"]),
        "conflicting_constraints": diagnostics["conflicting_constraints"],
        "redundant_constraints": diagnostics["redundant_constraints"],
        "consecutive_failures": consecutive_failures,
        "circuit_breaker_tripped": consecutive_failures >= 2,
    }
    if consecutive_failures >= 2:
        data["recommended_action"] = "handoff_to_engineer_or_simplify"
    raise WalterRpcError(
        "SKETCH_CONFLICT",
        f"Sketch {sketch.Name!r} is not fully constrained",
        data=data,
    )


def _result(obj: Any, **extra: Any) -> dict[str, Any]:
    return {"object": object_summary(obj, include_visibility=False), **extra}


def _plane_basis(obj: Any) -> dict[str, list[float]]:
    from FreeCAD import Vector

    placement_getter = getattr(obj, "getGlobalPlacement", None)
    placement = (
        placement_getter()
        if callable(placement_getter)
        else getattr(obj, "Placement", None)
    )
    if placement is None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {obj.Name!r} has no placement for plane basis resolution",
        )
    rotation = placement.Rotation

    def world_vector(vector: Any) -> list[float]:
        rotated = rotation.multVec(vector)
        return [float(rotated.x), float(rotated.y), float(rotated.z)]

    return {
        "local_x_world": world_vector(Vector(1.0, 0.0, 0.0)),
        "local_y_world": world_vector(Vector(0.0, 1.0, 0.0)),
        "normal_world": world_vector(Vector(0.0, 0.0, 1.0)),
    }


def create_body(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    body_name = _name(params, "body_name", "Body")
    existing = document.getObject(body_name)
    if existing is not None:
        if existing.TypeId != "PartDesign::Body":
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Object {body_name!r} is not a PartDesign Body",
                data={"object_type": existing.TypeId},
            )
        return _result(existing, created=False)
    body = document.addObject("PartDesign::Body", body_name)
    body.Label = _label(params, body_name)
    return _result(body, created=True)


def create_varset(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    varset_name = _name(params, "varset_name", "Parameters")
    existing = document.getObject(varset_name)
    if existing is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {varset_name!r} already exists")
    varset = document.addObject("App::VarSet", varset_name)
    varset.Label = _label(params, varset_name)
    created = []
    parameters = params.get("parameters", [])
    if not isinstance(parameters, list):
        raise WalterRpcError("INVALID_REQUEST", "parameters must be an array")
    for index, parameter in enumerate(parameters):
        if not isinstance(parameter, dict):
            raise WalterRpcError(
                "INVALID_REQUEST", f"parameters[{index}] must be an object"
            )
        parameter_name = _name(parameter, "name")
        if not _PARAMETER_NAME.fullmatch(parameter_name):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"parameter name {parameter_name!r} is not a valid identifier",
            )
        property_type = parameter.get("type")
        if property_type not in _PROPERTY_TYPES:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"parameters[{index}].type is unsupported",
                data={"supported_types": sorted(_PROPERTY_TYPES)},
            )
        if parameter_name in varset.PropertiesList:
            raise WalterRpcError(
                "INVALID_REQUEST", f"Parameter {parameter_name!r} already exists"
            )
        varset.addProperty(_PROPERTY_TYPES[property_type], parameter_name, "WALTER")
        if "value" not in parameter:
            raise WalterRpcError(
                "INVALID_REQUEST", f"parameters[{index}].value is required"
            )
        value = parameter["value"]
        try:
            setattr(varset, parameter_name, value)
        except (TypeError, ValueError, RuntimeError) as exc:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Parameter {parameter_name!r} has an invalid value",
            ) from exc
        expression = parameter.get("expression")
        if expression is not None:
            _set_expression(varset, parameter_name, expression)
        created.append(parameter_name)
    return _result(varset, created_parameters=created)


def _set_expression(obj: Any, property_name: str, expression: Any) -> None:
    if not isinstance(expression, str) or not expression.strip():
        raise WalterRpcError("INVALID_REQUEST", "expression must be a non-empty string")
    try:
        obj.setExpression(property_name, expression.strip())
    except (AttributeError, TypeError, ValueError, RuntimeError) as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Expression for {property_name!r} is invalid",
            data={"property": property_name, "expression": expression},
        ) from exc


def set_parameter(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    container = _object(
        document,
        _name(params, "container_name"),
        {"App::VarSet", "Spreadsheet::Sheet"},
    )
    parameter_name = _name(params, "parameter_name")
    if "value" not in params and "expression" not in params:
        raise WalterRpcError("INVALID_REQUEST", "value or expression is required")
    if container.TypeId == "App::VarSet":
        if parameter_name not in container.PropertiesList:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Parameter {parameter_name!r} does not exist on {container.Name!r}",
            )
        if "value" in params:
            try:
                setattr(container, parameter_name, params["value"])
            except (TypeError, ValueError, RuntimeError) as exc:
                raise WalterRpcError(
                    "INVALID_REQUEST", f"Parameter {parameter_name!r} has an invalid value"
                ) from exc
        if "expression" in params:
            _set_expression(container, parameter_name, params["expression"])
        value = getattr(container, parameter_name)
    else:
        if "expression" in params:
            raise WalterRpcError(
                "INVALID_REQUEST", "Spreadsheet parameters do not accept property expressions"
            )
        cell = container.getCellFromAlias(parameter_name)
        if not cell:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Spreadsheet alias {parameter_name!r} does not exist on {container.Name!r}",
            )
        if "value" not in params:
            raise WalterRpcError("INVALID_REQUEST", "value is required for a Spreadsheet parameter")
        container.set(cell, str(params["value"]))
        value = container.get(cell)
    return _result(container, parameter=parameter_name, value=compact_value(value))


def _dressup_insertion(document: Any, body: Any) -> _DressupInsertion | None:
    tip = getattr(body, "Tip", None)
    if tip is None or tip.TypeId not in _DRESSUP_TYPES:
        return None

    dressups: list[Any] = []
    current = tip
    first_base: Any | None = None
    first_sub_elements: tuple[str, ...] = ()
    visited: set[str] = set()
    while current is not None and current.TypeId in _DRESSUP_TYPES:
        if current.Name in visited:
            raise WalterRpcError(
                "RECOMPUTE_FAILED",
                f"Body {body.Name!r} contains a cyclic dress-up chain",
                data={"body_name": body.Name, "dressup_name": current.Name},
            )
        visited.add(current.Name)
        base_link = getattr(current, "Base", None)
        if (
            not isinstance(base_link, tuple)
            or len(base_link) != 2
            or base_link[0] is None
            or not isinstance(base_link[1], (list, tuple))
        ):
            raise WalterRpcError(
                "RECOMPUTE_FAILED",
                f"Dress-up {current.Name!r} does not expose a supported Base link",
                data={"body_name": body.Name, "dressup_name": current.Name},
            )
        base = base_link[0]
        sub_elements = tuple(str(item) for item in base_link[1])
        dressups.append(current)
        first_base = base
        first_sub_elements = sub_elements
        current = base

    if first_base is None or not dressups:
        raise WalterRpcError(
            "RECOMPUTE_FAILED",
            f"Body {body.Name!r} has an invalid dress-up tail",
            data={"body_name": body.Name},
        )
    for dressup in dressups:
        body.removeObject(dressup)
    body.Tip = first_base
    return _DressupInsertion(
        structural_base=first_base,
        final_tip=tip,
        first_dressup=dressups[-1],
        dressups=tuple(reversed(dressups)),
        sub_elements=first_sub_elements,
        inserted_objects=[],
        last_structural_feature=first_base,
    )


def _new_body_object(
    document: Any,
    body: Any,
    type_id: str,
    object_name: str,
    insertion: _DressupInsertion | None = None,
) -> Any:
    if insertion is None:
        return body.newObject(type_id, object_name)
    obj = body.newObject(type_id, object_name)
    insertion.inserted_objects.append(obj)
    if type_id != "Sketcher::SketchObject":
        insertion.last_structural_feature = obj
    return obj


def _reject_dressup_dependency(
    obj: Any, insertion: _DressupInsertion | None, *, role: str
) -> None:
    if insertion is None:
        return
    attachment = getattr(obj, "AttachmentSupport", None)
    support = attachment[0] if isinstance(attachment, tuple) and attachment else None
    if support is not None and support in insertion.dressups:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{role} {obj.Name!r} depends on a trailing dress-up and cannot be inserted before it",
            data={
                "object_name": obj.Name,
                "dressup_name": support.Name,
                "dressup_names": [item.Name for item in insertion.dressups],
            },
        )
    if obj in insertion.dressups:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{role} {obj.Name!r} is a trailing dress-up and cannot seed a new structural feature",
            data={"object_name": obj.Name},
        )


def _sub_element_shape(shape: Any, sub_element: str) -> tuple[str, Any]:
    canonical_name = sub_element.removeprefix("?")
    for kind, pattern in _SUB_ELEMENT_NAMES.items():
        match = pattern.fullmatch(canonical_name)
        if match is None:
            continue
        index = int(match.group(1)) - 1
        elements = list(getattr(shape, f"{kind}s", []))
        if index >= len(elements):
            break
        return kind, elements[index]
    raise WalterRpcError(
        "RECOMPUTE_FAILED",
        f"Sub-element {sub_element!r} cannot be resolved on the dress-up base",
        data={"sub_element": sub_element},
    )


def _map_sub_elements(
    old_shape: Any,
    new_shape: Any,
    sub_elements: tuple[str, ...],
    *,
    tolerance: float = 1.0e-7,
) -> tuple[list[str], list[dict[str, str]]]:
    mapped: list[str] = []
    mappings: list[dict[str, str]] = []
    for old_name in sub_elements:
        kind, old_element = _sub_element_shape(old_shape, old_name)
        old_size = float(getattr(old_element, "Length" if kind == "Edge" else "Area"))
        old_center = old_element.CenterOfMass
        old_box = old_element.BoundBox
        candidates: list[str] = []
        for index, candidate in enumerate(getattr(new_shape, f"{kind}s", []), start=1):
            new_size = float(getattr(candidate, "Length" if kind == "Edge" else "Area"))
            if abs(new_size - old_size) > tolerance:
                continue
            if float(old_center.distanceToPoint(candidate.CenterOfMass)) > tolerance:
                continue
            candidate_box = candidate.BoundBox
            bounds_delta = max(
                abs(float(old_box.XMin) - float(candidate_box.XMin)),
                abs(float(old_box.YMin) - float(candidate_box.YMin)),
                abs(float(old_box.ZMin) - float(candidate_box.ZMin)),
                abs(float(old_box.XMax) - float(candidate_box.XMax)),
                abs(float(old_box.YMax) - float(candidate_box.YMax)),
                abs(float(old_box.ZMax) - float(candidate_box.ZMax)),
            )
            if bounds_delta > tolerance:
                continue
            if kind == "Edge":
                old_vertices = list(old_element.Vertexes)
                new_vertices = list(candidate.Vertexes)
                if len(old_vertices) != len(new_vertices):
                    continue
                vertex_distances = [
                    min(
                        float(vertex.Point.distanceToPoint(other.Point))
                        for other in new_vertices
                    )
                    for vertex in old_vertices
                ]
                if vertex_distances and max(vertex_distances) > tolerance:
                    continue
            distance = float(old_element.distToShape(candidate)[0])
            if distance <= tolerance and f"{kind}{index}" not in mapped:
                candidates.append(f"{kind}{index}")
        if len(candidates) != 1:
            raise WalterRpcError(
                "RECOMPUTE_FAILED",
                f"Cannot safely rebase dress-up sub-element {old_name!r}",
                data={
                    "sub_element": old_name,
                    "candidate_sub_elements": candidates,
                    "mapping_tolerance": tolerance,
                },
            )
        mapped.append(candidates[0])
        mappings.append({"before": old_name, "after": candidates[0]})
    return mapped, mappings


def _finish_dressup_insertion(
    document: Any,
    body: Any,
    inserted_feature: Any,
    insertion: _DressupInsertion | None,
) -> dict[str, Any] | None:
    if insertion is None:
        return None
    old_shape = insertion.structural_base.Shape
    body.Tip = inserted_feature
    document.recompute()
    mapped, mappings = _map_sub_elements(
        old_shape,
        inserted_feature.Shape,
        insertion.sub_elements,
    )
    insertion.first_dressup.Base = (inserted_feature, mapped)
    for dressup in insertion.dressups:
        body.addObject(dressup)
    body.Tip = insertion.final_tip
    document.recompute()
    _assert_single_solid(document, body)
    return {
        "inserted_before": [item.Name for item in insertion.dressups],
        "restored_tip": insertion.final_tip.Name,
        "sub_elements": mappings,
    }


def _origin_feature(document: Any, body: Any | None, role_name: str) -> Any:
    origin = getattr(body, "Origin", None) if body is not None else None
    features = list(getattr(origin, "OriginFeatures", []) or [])
    for feat in features:
        if getattr(feat, "Role", None) == role_name:
            return feat
    for feat in features:
        if getattr(feat, "Name", None) == role_name:
            return feat
    return document.getObject(role_name)


def _resolve_axis(document: Any, axis_name: str, body: Any | None = None) -> Any:
    if axis_name not in _ORIGIN_AXES:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Axis {axis_name!r} is unsupported",
            data={"supported_axes": sorted(_ORIGIN_AXES)},
        )
    axis = _origin_feature(document, body, axis_name)
    if axis is None:
        raise WalterRpcError("INVALID_REQUEST", f"Origin axis {axis_name!r} was not found")
    return axis


def _resolve_mirror_plane(
    document: Any,
    body: Any,
    plane_name: str,
    insertion: _DressupInsertion | None = None,
) -> Any:
    if plane_name in _ORIGIN_PLANES:
        plane = _origin_feature(document, body, plane_name)
        if plane is None:
            raise WalterRpcError(
                "INVALID_REQUEST", f"Origin plane {plane_name!r} was not found"
            )
        return plane
    plane = _object(document, plane_name)
    if plane.TypeId != "PartDesign::Plane":
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Mirror plane {plane.Name!r} must be an Origin plane or PartDesign::Plane",
            data={"type_id": plane.TypeId},
        )
    if body not in plane.InList:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Mirror plane {plane.Name!r} is not inside body {body.Name!r}",
        )
    _reject_dressup_dependency(plane, insertion, role="Mirror plane")
    return plane


def _resolve_pattern_originals(
    document: Any,
    body: Any,
    params: dict[str, Any],
    insertion: _DressupInsertion | None,
) -> list[Any]:
    has_single = "original_name" in params and params.get("original_name") is not None
    has_multi = "original_names" in params and params.get("original_names") is not None
    if has_single and has_multi:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Provide either original_name or original_names, not both",
        )
    if not has_single and not has_multi:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "original_name or original_names is required",
        )
    if has_single:
        names = [_name(params, "original_name")]
    else:
        raw_names = params.get("original_names")
        if not isinstance(raw_names, list) or not raw_names:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "original_names must be a non-empty list of non-empty strings",
            )
        names = []
        seen: set[str] = set()
        for index, raw_name in enumerate(raw_names):
            if not isinstance(raw_name, str) or not raw_name.strip():
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"original_names[{index}] must be a non-empty string",
                )
            stripped = raw_name.strip()
            if stripped in seen:
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"Duplicate feature {stripped!r} in original_names",
                )
            seen.add(stripped)
            names.append(stripped)
    originals: list[Any] = []
    for name in names:
        feature = _object(document, name)
        if body not in feature.InList:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Feature {feature.Name!r} is not inside body {body.Name!r}",
            )
        _reject_dressup_dependency(feature, insertion, role="Original feature")
        originals.append(feature)
    return originals


_PATTERN_TYPE_IDS = {
    "linear": "PartDesign::LinearPattern",
    "polar": "PartDesign::PolarPattern",
    "mirrored": "PartDesign::Mirrored",
}


def _pattern_type_id(pattern_type: str) -> str:
    try:
        return _PATTERN_TYPE_IDS[pattern_type]
    except KeyError as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "pattern_type must be linear, polar, or mirrored",
        ) from exc


def _configure_pattern_transform(
    document: Any,
    body: Any,
    transform: Any,
    spec: dict[str, Any],
    *,
    insertion: _DressupInsertion | None,
) -> dict[str, Any]:
    pattern_type = _name(spec, "pattern_type", "linear")
    _pattern_type_id(pattern_type)
    if pattern_type == "mirrored":
        if spec.get("reversed") is True:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "reversed is not supported for mirrored patterns",
            )
        if "occurrences_expression" in spec and spec.get("occurrences_expression") is not None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "occurrences_expression is not supported for mirrored patterns",
            )
        mirror_plane = _resolve_mirror_plane(
            document,
            body,
            _name(spec, "mirror_plane_name"),
            insertion,
        )
        transform.MirrorPlane = (mirror_plane, [""])
        return {
            "pattern_type": "mirrored",
            "mirror_plane": {
                "Name": mirror_plane.Name,
                "Label": mirror_plane.Label,
                "TypeId": mirror_plane.TypeId,
            },
        }
    occurrences = _index(spec.get("occurrences", 2), "occurrences", minimum=2)
    reversed_flag = spec.get("reversed", False)
    if not isinstance(reversed_flag, bool):
        raise WalterRpcError("INVALID_REQUEST", "reversed must be a boolean")
    axis = _resolve_axis(document, _name(spec, "axis_name", "X_Axis"), body=body)
    transform.Occurrences = occurrences
    if "occurrences_expression" in spec and spec.get("occurrences_expression") is not None:
        _set_expression(transform, "Occurrences", spec["occurrences_expression"])
    if hasattr(transform, "Reversed"):
        transform.Reversed = reversed_flag
    if pattern_type == "linear":
        transform.Direction = (axis, [""])
        if "length" in spec and spec.get("length") is not None:
            transform.Length = _number(spec, "length", positive=True)
        elif "length_expression" not in spec or spec.get("length_expression") is None:
            raise WalterRpcError("INVALID_REQUEST", "length or length_expression is required")
        else:
            transform.Length = 1.0
        if "length_expression" in spec and spec.get("length_expression") is not None:
            _set_expression(transform, "Length", spec["length_expression"])
    else:
        transform.Axis = (axis, [""])
        if "angle" in spec and spec.get("angle") is not None:
            angle = _number(spec, "angle", positive=True)
            if angle > 360:
                raise WalterRpcError("INVALID_REQUEST", "angle must not exceed 360 degrees")
            transform.Angle = angle
        else:
            transform.Angle = 360.0
        if "angle_expression" in spec and spec.get("angle_expression") is not None:
            _set_expression(transform, "Angle", spec["angle_expression"])
    return {
        "pattern_type": pattern_type,
        "axis": {"Name": axis.Name, "TypeId": axis.TypeId},
        "reversed": reversed_flag,
    }


def _support_result(
    support: Any,
    sub_element: str | None,
    generated_face: bool,
) -> dict[str, Any]:
    result = {
        "Name": support.Name,
        "Label": support.Label,
        "TypeId": support.TypeId,
        "SubElement": sub_element,
    }
    if generated_face:
        result["TNP_WARNING"] = (
            "Generated-face attachment is explicitly enabled; upstream topology changes "
            "may invalidate this reference."
        )
    return result


def _resolve_support(
    document: Any,
    body: Any,
    support_name: str,
    *,
    support_sub_element: str | None = None,
    allow_generated_face: bool = False,
) -> tuple[Any, list[str], bool]:
    if support_name in _ORIGIN_PLANES:
        if support_sub_element is not None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "support_sub_element cannot be used with an Origin plane",
            )
        support = document.getObject(support_name)
        if support is None:
            raise WalterRpcError(
                "INVALID_REQUEST", f"Origin plane {support_name!r} was not found"
            )
        return support, [""], False
    support = _object(document, support_name)
    if support.TypeId == "PartDesign::Plane":
        if support_sub_element is not None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "support_sub_element cannot be used with a DatumPlane",
            )
        if body not in support.InList:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Datum plane {support_name!r} does not belong to body {body.Name!r}",
            )
        return support, [""], False
    if not allow_generated_face:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Support {support_name!r} is not an Origin plane or DatumPlane",
            data={
                "tnp_warning": "Generated-face attachment requires allow_generated_face",
                "support_name": support.Name,
                "support_type": support.TypeId,
            },
        )
    match = _FACE_NAME.fullmatch(support_sub_element or "")
    if match is None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "allow_generated_face requires support_sub_element matching FaceN",
        )
    if body not in support.InList:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Generated face support {support_name!r} does not belong to body {body.Name!r}",
        )
    face_index = int(match.group(1))
    face_count = len(getattr(getattr(support, "Shape", None), "Faces", []))
    if face_index > face_count:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{support_sub_element!r} does not exist on {support.Name!r}",
            data={"face_count": face_count},
        )
    return support, [support_sub_element], True


def _property_expression(obj: Any, property_name: str) -> str | None:
    try:
        expression = expression_value(obj, property_name)
    except (AttributeError, RuntimeError):
        return None
    return str(expression) if expression else None


def _expression_recompute_diagnostics(obj: Any) -> list[str]:
    obj.recompute()
    status = obj.getStatusString() if hasattr(obj, "getStatusString") else []
    if isinstance(status, str):
        status = [status] if status else []
    diagnostics = [str(item) for item in status]
    error_markers = ("error", "not found", "invalid", "failed")
    return [
        item
        for item in diagnostics
        if any(marker in item.lower() for marker in error_markers)
    ]


def _property_value_for_assignment(
    obj: Any,
    property_name: str,
    value: Any,
) -> Any:
    property_type = str(obj.getTypeIdOfProperty(property_name)).lower()
    if "vector" in property_type:
        if (
            not isinstance(value, (list, tuple))
            or len(value) != 3
            or any(isinstance(item, bool) or not isinstance(item, (int, float)) for item in value)
        ):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Property {property_name!r} requires a three-component numeric vector",
            )
        from FreeCAD import Vector

        return Vector(*(float(item) for item in value))
    if "placement" in property_type:
        if not isinstance(value, dict):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Property {property_name!r} requires a placement object",
            )
        if set(value) != {"base", "axis", "angle_degrees"}:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "Placement value must contain exactly base, axis, and angle_degrees",
            )
        base = value["base"]
        axis = value["axis"]
        angle = value["angle_degrees"]
        if (
            not isinstance(base, (list, tuple))
            or len(base) != 3
            or not isinstance(axis, (list, tuple))
            or len(axis) != 3
            or any(
                isinstance(item, bool) or not isinstance(item, (int, float))
                for item in [*base, *axis]
            )
            or isinstance(angle, bool)
            or not isinstance(angle, (int, float))
        ):
            raise WalterRpcError(
                "INVALID_REQUEST",
                "Placement coordinates, axis, and angle_degrees must be numeric",
            )
        from FreeCAD import Placement, Rotation, Vector

        return Placement(
            Vector(*(float(item) for item in base)),
            Rotation(Vector(*(float(item) for item in axis)), float(angle)),
        )
    return value


def _format_link_value(document: Any, value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, tuple) and len(value) == 2 and hasattr(value[0], "Name"):
        sub = value[1]
        if isinstance(sub, (list, tuple)):
            return [
                qualified_object_name(value[0], document),
                [sanitize_model_string(item) for item in sub],
            ]
        return [
            qualified_object_name(value[0], document),
            sanitize_model_string(sub),
        ]
    if isinstance(value, (list, tuple)):
        return [_format_link_value(document, item) for item in value]
    if hasattr(value, "Name"):
        return qualified_object_name(value, document)
    return compact_value(value)


def _format_property_value(document: Any, obj: Any, property_name: str) -> Any:
    if property_name not in obj.PropertiesList:
        return None
    value = getattr(obj, property_name)
    get_type = getattr(obj, "getTypeIdOfProperty", None)
    if callable(get_type) and "link" in str(get_type(property_name)).lower():
        return _format_link_value(document, value)
    return compact_value(value)


def _property_reference_value(
    document: Any,
    property_name: str,
    references: Any,
    *,
    property_type: str,
    property_type_raw: str | None = None,
    app: Any = None,
) -> Any:
    if not isinstance(references, list) or not references:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "references must be a non-empty list in reference mode",
        )
    is_list = "list" in property_type
    if not is_list and len(references) != 1:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Property {property_name!r} accepts exactly one reference",
        )
    raw_type = property_type_raw or property_type
    converted = []
    for index, reference in enumerate(references):
        if not isinstance(reference, dict):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"references[{index}] must be an object",
            )
        reference_name = _name(reference, "object_name")
        source_doc_name = reference.get("source_doc_name")
        target_document, target = resolve_object_reference(
            document,
            reference_name,
            app=app,
            source_doc_name=source_doc_name,
        )
        if target_document is not document:
            if "xlink" not in property_type:
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"Property {property_name!r} ({raw_type}) does not support "
                    "cross-document references",
                    data={
                        "property": property_name,
                        "property_type": raw_type,
                        "source_doc_name": target_document.Name,
                        "object_name": target.Name,
                    },
                )
            validate_cross_document_link(document, target_document)
        sub_elements = reference.get("sub_elements", [])
        if (
            not isinstance(sub_elements, list)
            or any(
                not isinstance(item, str) or not item.strip()
                for item in sub_elements
            )
        ):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"references[{index}].sub_elements must be a list of names",
            )
        sub_elements = [item.strip() for item in sub_elements]
        if sub_elements:
            if "linksub" in property_type:
                converted.append((target, sub_elements))
            elif "xlink" in property_type and not is_list:
                if len(sub_elements) != 1:
                    raise WalterRpcError(
                        "INVALID_REQUEST",
                        f"Property {property_name!r} accepts at most one sub-element",
                    )
                converted.append((target, sub_elements[0]))
            else:
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"Property {property_name!r} does not accept sub-elements",
                )
        else:
            converted.append(target)
    return converted if is_list else converted[0]


def set_object_property(
    document: Any,
    params: dict[str, Any],
    *,
    app: Any = None,
) -> dict[str, Any]:
    obj = _object(document, _name(params, "object_name"))
    property_name = _name(params, "property_name")
    mode = params.get("mode")
    if mode not in {"value", "expression", "clear_expression", "reference"}:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "mode must be value, expression, clear_expression, or reference",
        )
    mode_fields = {
        "value": {"value"},
        "expression": {"expression"},
        "clear_expression": set(),
        "reference": {"references"},
    }[mode]
    supplied_fields = {
        field for field in ("value", "expression", "references") if field in params
    }
    if supplied_fields != mode_fields:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{mode} mode requires exactly {sorted(mode_fields)}",
            data={"supplied_fields": sorted(supplied_fields)},
        )
    if mode in {"value", "reference"} and property_name not in obj.PropertiesList:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Property {property_name!r} does not exist on {obj.Name!r}",
        )
    if property_name in obj.PropertiesList:
        statuses = [str(item) for item in obj.getPropertyStatus(property_name)]
        if "ReadOnly" in statuses:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Property {property_name!r} is read-only",
                data={"object_name": obj.Name, "property": property_name},
            )
    before = _format_property_value(document, obj, property_name)
    before_expression = _property_expression(obj, property_name)
    try:
        if mode == "value":
            value = _property_value_for_assignment(
                obj,
                property_name,
                params["value"],
            )
            setattr(obj, property_name, value)
        elif mode == "expression":
            _set_expression(obj, property_name, params["expression"])
            expression_errors = _expression_recompute_diagnostics(obj)
            if expression_errors:
                raise WalterRpcError(
                    "RECOMPUTE_FAILED",
                    f"Expression for {property_name!r} could not be evaluated",
                    data={
                        "object_name": obj.Name,
                        "property": property_name,
                        "status": expression_errors,
                    },
                )
        elif mode == "clear_expression":
            obj.setExpression(property_name, None)
        else:
            property_type_raw = str(obj.getTypeIdOfProperty(property_name))
            property_type = property_type_raw.lower()
            if "link" not in property_type:
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"Property {property_name!r} is not a link property",
                )
            value = _property_reference_value(
                document,
                property_name,
                params["references"],
                property_type=property_type,
                property_type_raw=property_type_raw,
                app=app,
            )
            setattr(obj, property_name, value)
    except WalterRpcError:
        raise
    except (AttributeError, TypeError, ValueError, RuntimeError) as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Property {property_name!r} rejected the requested update",
            data={
                "object_name": obj.Name,
                "property": property_name,
                "mode": mode,
                "reason": sanitize_model_string(exc),
            },
        ) from exc
    return _result(
        obj,
        property=property_name,
        mode=mode,
        before=before,
        after=_format_property_value(document, obj, property_name),
        expression_before=before_expression,
        expression_after=_property_expression(obj, property_name),
    )


def create_sketch(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    body = _body(document, params)
    sketch_name = _name(params, "object_name", "Sketch")
    if document.getObject(sketch_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {sketch_name!r} already exists")
    support_sub_element = params.get("support_sub_element")
    if support_sub_element is not None and (
        not isinstance(support_sub_element, str) or not support_sub_element.strip()
    ):
        raise WalterRpcError(
            "INVALID_REQUEST", "support_sub_element must be a non-empty string"
        )
    support, sub_elements, generated_face = _resolve_support(
        document,
        body,
        _name(params, "support_name", "XY_Plane"),
        support_sub_element=support_sub_element,
        allow_generated_face=bool(params.get("allow_generated_face", False)),
    )
    sketch = body.newObject("Sketcher::SketchObject", sketch_name)
    sketch.Label = _label(params, sketch_name)
    sketch.AttachmentSupport = (support, sub_elements)
    sketch.MapMode = "FlatFace"
    _reset_sketch_failures(document, sketch_name)
    return _result(
        sketch,
        support=_support_result(support, support_sub_element, generated_face),
        **_plane_basis(sketch),
    )


def _add_geometry(sketch: Any, items: Any) -> list[int]:
    if not isinstance(items, list):
        raise WalterRpcError("INVALID_REQUEST", "geometry must be an array")
    import Part

    indices: list[int] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise WalterRpcError("INVALID_REQUEST", f"geometry[{index}] must be an object")
        geometry_type = item.get("type")
        if geometry_type == "line":
            geometry = Part.LineSegment(
                _point(item.get("start"), f"geometry[{index}].start"),
                _point(item.get("end"), f"geometry[{index}].end"),
            )
        elif geometry_type == "circle":
            geometry = Part.Circle(
                _point(item.get("center"), f"geometry[{index}].center"),
                __import__("FreeCAD").Vector(0, 0, 1),
                _number(item, "radius", positive=True),
            )
        elif geometry_type == "arc":
            start_angle = _number(item, "start_angle")
            end_angle = _number(item, "end_angle")
            angle_span = end_angle - start_angle
            if not 0 < angle_span <= tau:
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"geometry[{index}] arc angle span must be greater than 0 and at most 2*pi",
                )
            geometry = Part.ArcOfCircle(
                Part.Circle(
                    _point(item.get("center"), f"geometry[{index}].center"),
                    __import__("FreeCAD").Vector(0, 0, 1),
                    _number(item, "radius", positive=True),
                ),
                start_angle,
                end_angle,
            )
        elif geometry_type == "point":
            geometry = Part.Point(_point(item.get("position"), f"geometry[{index}].position"))
        else:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"geometry[{index}].type is unsupported",
                data={"supported_types": ["line", "circle", "arc", "point"]},
            )
        indices.append(int(sketch.addGeometry(geometry, bool(item.get("construction", False)))))
    return indices


def _constraint(sketch_constraint: Any, item: dict[str, Any], index: int) -> Any:
    constraint_type = item.get("type")
    if constraint_type == "coincident":
        return sketch_constraint(
            "Coincident",
            _index(item["first_geometry"], f"constraints[{index}].first_geometry"),
            _index(
                item["first_position"],
                f"constraints[{index}].first_position",
                minimum=1,
            ),
            _index(item["second_geometry"], f"constraints[{index}].second_geometry"),
            _index(
                item["second_position"],
                f"constraints[{index}].second_position",
                minimum=1,
            ),
        )
    if constraint_type in ("horizontal", "vertical"):
        return sketch_constraint(
            constraint_type.title(),
            _index(item["geometry"], f"constraints[{index}].geometry"),
        )
    if constraint_type in ("distance_x", "distance_y"):
        return sketch_constraint(
            "DistanceX" if constraint_type == "distance_x" else "DistanceY",
            _index(item["geometry"], f"constraints[{index}].geometry"),
            _index(item.get("position", 1), f"constraints[{index}].position", minimum=1),
            _number(item, "value", default=1.0),
        )
    if constraint_type == "length":
        return sketch_constraint(
            "Distance",
            _index(item["geometry"], f"constraints[{index}].geometry"),
            _number(item, "value"),
        )
    if constraint_type in ("radius", "diameter", "angle"):
        return sketch_constraint(
            constraint_type.title(),
            _index(item["geometry"], f"constraints[{index}].geometry"),
            _number(item, "value", positive=constraint_type != "angle"),
        )
    if constraint_type == "tangent":
        first_position = item.get("first_position")
        second_position = item.get("second_position")
        if (first_position is None) != (second_position is None):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"constraints[{index}] tangent endpoint positions must be provided together",
            )
        if first_position is not None and second_position is not None:
            return sketch_constraint(
                "Tangent",
                _index(item["first_geometry"], f"constraints[{index}].first_geometry"),
                _index(
                    first_position,
                    f"constraints[{index}].first_position",
                    minimum=1,
                ),
                _index(item["second_geometry"], f"constraints[{index}].second_geometry"),
                _index(
                    second_position,
                    f"constraints[{index}].second_position",
                    minimum=1,
                ),
            )
        return sketch_constraint(
            "Tangent",
            _index(item["first_geometry"], f"constraints[{index}].first_geometry"),
            _index(item["second_geometry"], f"constraints[{index}].second_geometry"),
        )
    if constraint_type == "fix":
        return sketch_constraint(
            "Block",
            _index(item["geometry"], f"constraints[{index}].geometry"),
        )
    raise WalterRpcError(
        "INVALID_REQUEST",
        f"constraints[{index}].type is unsupported",
        data={
            "supported_types": [
                "coincident",
                "horizontal",
                "vertical",
                "distance_x",
                "distance_y",
                "length",
                "radius",
                "diameter",
                "angle",
                "tangent",
                "fix",
            ]
        },
    )


def add_sketch_geometry_and_constraints(
    document: Any, params: dict[str, Any]
) -> dict[str, Any]:
    sketch = _object(document, _name(params, "object_name"), {"Sketcher::SketchObject"})
    geometry = params.get("geometry", [])
    constraints = params.get("constraints", [])
    if not isinstance(constraints, list):
        raise WalterRpcError("INVALID_REQUEST", "constraints must be an array")
    try:
        geometry_indices = _add_geometry(sketch, geometry)
        constraint_indices: list[int] = []
        from Sketcher import Constraint

        for index, item in enumerate(constraints):
            if not isinstance(item, dict):
                raise WalterRpcError(
                    "INVALID_REQUEST", f"constraints[{index}] must be an object"
                )
            constraint_index = int(sketch.addConstraint(_constraint(Constraint, item, index)))
            constraint_indices.append(constraint_index)
            constraint_name = item.get("name")
            if constraint_name is not None:
                if not isinstance(constraint_name, str) or not constraint_name.strip():
                    raise WalterRpcError(
                        "INVALID_REQUEST", f"constraints[{index}].name must be non-empty"
                    )
                sketch.renameConstraint(constraint_index, constraint_name.strip())
            if "expression" in item:
                expression = item["expression"]
                if not isinstance(expression, str) or not expression.strip():
                    raise WalterRpcError(
                        "INVALID_REQUEST", f"constraints[{index}].expression must be non-empty"
                    )
                sketch.setExpression(f"Constraints[{constraint_index}]", expression.strip())
        diagnostics = _sketch_diagnostics(sketch)
        _assert_sketch_fully_constrained(document, sketch, diagnostics)
    except BaseException as exc:
        try:
            diagnostics = _sketch_diagnostics(sketch)
        except Exception as diagnostic_exc:
            diagnostics = {
                "solver_ok": False,
                "solver_status": "failed",
                "fully_constrained": False,
                "dof": -1,
                "conflicting_constraints": [],
                "redundant_constraints": [],
                "partially_redundant_constraints": [],
                "diagnostic_error": str(diagnostic_exc),
            }
        message = str(exc)
        if isinstance(exc, KeyError):
            message = f"Constraint is missing required field {exc.args[0]!r}"
        error_code = exc.error_code if isinstance(exc, WalterRpcError) else "INVALID_REQUEST"
        error_data = dict(exc.data) if isinstance(exc, WalterRpcError) else {}
        error_data.update(
            {
                "sketch_diagnostics": diagnostics,
                "freecad_error_message": message,
                "constraint_count": len(constraints),
            }
        )
        raise WalterRpcError(
            error_code,
            (
                exc.message
                if isinstance(exc, WalterRpcError)
                else "FreeCAD rejected sketch geometry or constraints"
            ),
            data=error_data,
        ) from exc
    return _result(
        sketch,
        geometry_indices=geometry_indices,
        constraint_indices=constraint_indices,
        sketch=diagnostics,
    )


def add_datum_plane(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    body = _body(document, params)
    object_name = _name(params, "object_name", "DatumPlane")
    if document.getObject(object_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {object_name!r} already exists")
    support_sub_element = params.get("support_sub_element")
    if support_sub_element is not None and (
        not isinstance(support_sub_element, str) or not support_sub_element.strip()
    ):
        raise WalterRpcError(
            "INVALID_REQUEST", "support_sub_element must be a non-empty string"
        )
    support, sub_elements, generated_face = _resolve_support(
        document,
        body,
        _name(params, "support_name", "XY_Plane"),
        support_sub_element=support_sub_element,
        allow_generated_face=bool(params.get("allow_generated_face", False)),
    )
    datum = body.newObject("PartDesign::Plane", object_name)
    datum.Label = _label(params, object_name)
    datum.AttachmentSupport = (support, sub_elements)
    datum.MapMode = "FlatFace"
    if "offset_z" in params:
        datum.AttachmentOffset.Base.z = _number(params, "offset_z")
    if "offset_expression" in params:
        _set_expression(datum, "AttachmentOffset.Base.z", params["offset_expression"])
    return _result(
        datum,
        support=_support_result(support, support_sub_element, generated_face),
        **_plane_basis(datum),
    )


def _add_feature(document: Any, params: dict[str, Any], type_id: str) -> dict[str, Any]:
    body = _body(document, params)
    sketch = _object(document, _name(params, "sketch_name"), {"Sketcher::SketchObject"})
    if body not in sketch.InList:
        raise WalterRpcError(
            "INVALID_REQUEST", f"Sketch {sketch.Name!r} is not inside body {body.Name!r}"
        )
    diagnostics = _sketch_diagnostics(sketch)
    if not diagnostics["fully_constrained"]:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Sketch {sketch.Name!r} must be fully constrained before feature creation",
            data={"sketch": diagnostics},
        )
    object_name = _name(params, "object_name")
    if document.getObject(object_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {object_name!r} already exists")
    insertion = _dressup_insertion(document, body)
    _reject_dressup_dependency(sketch, insertion, role="Sketch")
    feature = _new_body_object(document, body, type_id, object_name, insertion)
    feature.Label = _label(params, object_name)
    feature.Profile = sketch
    if "length" in params:
        feature.Length = _number(params, "length", positive=True)
    elif "length_expression" not in params:
        raise WalterRpcError("INVALID_REQUEST", "length or length_expression is required")
    else:
        feature.Length = 1.0
    if "length_expression" in params:
        _set_expression(feature, "Length", params["length_expression"])
    if insertion is None:
        body.Tip = feature
        document.recompute()
        _assert_single_solid(document, body)
    else:
        _assert_feature_single_solid(feature)
    dressup_insertion = _finish_dressup_insertion(document, body, feature, insertion)
    _hide_consumed_sketch(sketch)
    return _result(
        feature,
        body={"Name": body.Name, "Label": body.Label},
        sketch=diagnostics,
        dressup_insertion=dressup_insertion,
    )


def add_pad(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    return _add_feature(document, params, "PartDesign::Pad")


def add_pocket(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    return _add_feature(document, params, "PartDesign::Pocket")


def _constrained_sketch(document: Any, name: str) -> Any:
    sketch = _object(document, name, {"Sketcher::SketchObject"})
    diagnostics = _sketch_diagnostics(sketch)
    if not diagnostics["fully_constrained"]:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Sketch {sketch.Name!r} must be fully constrained before feature creation",
            data={"sketch": diagnostics},
        )
    return sketch


def add_revolution(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    body = _body(document, params)
    sketch = _constrained_sketch(document, _name(params, "sketch_name"))
    if body not in sketch.InList:
        raise WalterRpcError(
            "INVALID_REQUEST", f"Sketch {sketch.Name!r} is not inside body {body.Name!r}"
        )
    object_name = _name(params, "object_name", "Revolution")
    if document.getObject(object_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {object_name!r} already exists")
    axis_name = _name(params, "axis_name", "V_Axis")
    if axis_name not in {"H_Axis", "V_Axis", "N_Axis"}:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "axis_name must be H_Axis, V_Axis, or N_Axis",
        )
    insertion = _dressup_insertion(document, body)
    _reject_dressup_dependency(sketch, insertion, role="Sketch")
    revolution = _new_body_object(
        document,
        body,
        "PartDesign::Revolution",
        object_name,
        insertion,
    )
    revolution.Label = _label(params, object_name)
    revolution.Profile = sketch
    revolution.ReferenceAxis = (sketch, [axis_name])
    if "angle" in params:
        angle = _number(params, "angle", positive=True)
        if angle > 360:
            raise WalterRpcError("INVALID_REQUEST", "angle must not exceed 360 degrees")
        revolution.Angle = angle
    elif "angle_expression" not in params:
        revolution.Angle = 360.0
    else:
        revolution.Angle = 360.0
    if "angle_expression" in params:
        _set_expression(revolution, "Angle", params["angle_expression"])
    if insertion is None:
        body.Tip = revolution
        document.recompute()
        _assert_single_solid(document, body)
    else:
        _assert_feature_single_solid(revolution)
    dressup_insertion = _finish_dressup_insertion(document, body, revolution, insertion)
    _hide_consumed_sketch(sketch)
    return _result(
        revolution,
        body={"Name": body.Name, "Label": body.Label},
        sketch=_sketch_diagnostics(sketch),
        axis=axis_name,
        dressup_insertion=dressup_insertion,
    )


def add_loft(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    body = _body(document, params)
    profile_sketch = _constrained_sketch(document, _name(params, "profile_sketch_name"))
    if body not in profile_sketch.InList:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Sketch {profile_sketch.Name!r} is not inside body {body.Name!r}",
        )
    raw_sections = params.get("section_sketch_names")
    if (
        not isinstance(raw_sections, list)
        or not raw_sections
        or any(not isinstance(item, str) or not item.strip() for item in raw_sections)
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "section_sketch_names must be a non-empty list of sketch names",
        )
    seen_names = {profile_sketch.Name}
    section_sketches: list[Any] = []
    for raw_name in raw_sections:
        section_name = raw_name.strip()
        if section_name in seen_names:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Duplicate loft sketch {section_name!r}",
            )
        section = _constrained_sketch(document, section_name)
        if body not in section.InList:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Sketch {section.Name!r} is not inside body {body.Name!r}",
            )
        seen_names.add(section.Name)
        section_sketches.append(section)
    loft_type = _name(params, "loft_type", "additive")
    if loft_type not in {"additive", "subtractive"}:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "loft_type must be additive or subtractive",
        )
    object_name = _name(params, "object_name", "Loft")
    if document.getObject(object_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {object_name!r} already exists")
    ruled = params.get("ruled", False)
    if not isinstance(ruled, bool):
        raise WalterRpcError("INVALID_REQUEST", "ruled must be a boolean")
    closed = params.get("closed", False)
    if not isinstance(closed, bool):
        raise WalterRpcError("INVALID_REQUEST", "closed must be a boolean")
    refine = params.get("refine")
    if refine is not None and not isinstance(refine, bool):
        raise WalterRpcError("INVALID_REQUEST", "refine must be a boolean or null")
    insertion = _dressup_insertion(document, body)
    _reject_dressup_dependency(profile_sketch, insertion, role="Profile sketch")
    for section in section_sketches:
        _reject_dressup_dependency(section, insertion, role="Section sketch")
    type_id = (
        "PartDesign::AdditiveLoft" if loft_type == "additive" else "PartDesign::SubtractiveLoft"
    )
    loft = _new_body_object(document, body, type_id, object_name, insertion)
    loft.Label = _label(params, object_name)
    loft.Profile = profile_sketch
    loft.Sections = section_sketches
    loft.Ruled = ruled
    loft.Closed = closed
    if refine is not None and hasattr(loft, "Refine"):
        loft.Refine = refine
    if insertion is None:
        body.Tip = loft
        document.recompute()
        _assert_single_solid(document, body)
    else:
        _assert_feature_single_solid(loft)
    dressup_insertion = _finish_dressup_insertion(document, body, loft, insertion)
    _hide_consumed_sketch(profile_sketch)
    for section in section_sketches:
        _hide_consumed_sketch(section)
    return _result(
        loft,
        body={"Name": body.Name, "Label": body.Label},
        profile=_sketch_diagnostics(profile_sketch),
        sections=[_sketch_diagnostics(section) for section in section_sketches],
        loft_type=loft_type,
        ruled=ruled,
        closed=closed,
        dressup_insertion=dressup_insertion,
    )


def add_pattern(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    body = _body(document, params)
    insertion = _dressup_insertion(document, body)
    originals = _resolve_pattern_originals(document, body, params, insertion)
    pattern_type = _name(params, "pattern_type", "linear")
    type_id = _pattern_type_id(pattern_type)
    object_name = _name(params, "object_name", "Pattern")
    if document.getObject(object_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {object_name!r} already exists")
    secondary_spec = params.get("secondary_pattern")
    if secondary_spec is None:
        pattern = _new_body_object(document, body, type_id, object_name, insertion)
        pattern.Label = _label(params, object_name)
        pattern.Originals = originals
        transform_meta = _configure_pattern_transform(
            document, body, pattern, params, insertion=insertion
        )
        extra: dict[str, Any] = transform_meta
    else:
        if not isinstance(secondary_spec, dict):
            raise WalterRpcError(
                "INVALID_REQUEST",
                "secondary_pattern must be an object describing a second transform",
            )
        secondary_type = _name(secondary_spec, "pattern_type")
        secondary_type_id = _pattern_type_id(secondary_type)
        primary_name = f"{object_name}Primary"
        secondary_name = f"{object_name}Secondary"
        for child_name in (primary_name, secondary_name):
            if document.getObject(child_name) is not None:
                raise WalterRpcError(
                    "INVALID_REQUEST", f"Object {child_name!r} already exists"
                )
        pattern = _new_body_object(
            document, body, "PartDesign::MultiTransform", object_name, insertion
        )
        pattern.Label = _label(params, object_name)
        pattern.Originals = originals
        primary_obj = _new_body_object(document, body, type_id, primary_name, insertion)
        primary_meta = _configure_pattern_transform(
            document, body, primary_obj, params, insertion=insertion
        )
        secondary_obj = _new_body_object(
            document, body, secondary_type_id, secondary_name, insertion
        )
        secondary_meta = _configure_pattern_transform(
            document, body, secondary_obj, secondary_spec, insertion=insertion
        )
        pattern.Transformations = [primary_obj, secondary_obj]
        if insertion is not None:
            insertion.last_structural_feature = pattern
        extra = {
            "pattern_type": "multi_transform",
            "primary_pattern": primary_meta,
            "secondary_pattern": secondary_meta,
            "transformations": [primary_obj.Name, secondary_obj.Name],
        }
    if insertion is None:
        body.Tip = pattern
        document.recompute()
        if "Error" in getattr(pattern, "State", []):
            raise WalterRpcError(
                "RECOMPUTE_FAILED",
                f"Pattern {pattern.Name!r} failed to recompute",
                data={"object_name": pattern.Name, "state": list(pattern.State)},
            )
        _assert_single_solid(document, body)
    else:
        pattern.recompute()
        if "Error" in getattr(pattern, "State", []):
            raise WalterRpcError(
                "RECOMPUTE_FAILED",
                f"Pattern {pattern.Name!r} failed to recompute",
                data={"object_name": pattern.Name, "state": list(pattern.State)},
            )
        _assert_feature_single_solid(pattern)
    dressup_insertion = _finish_dressup_insertion(document, body, pattern, insertion)
    first_original = originals[0]
    return _result(
        pattern,
        body={"Name": body.Name, "Label": body.Label},
        original={"Name": first_original.Name, "Label": first_original.Label},
        originals=[{"Name": item.Name, "Label": item.Label} for item in originals],
        dressup_insertion=dressup_insertion,
        **extra,
    )


def add_dressup(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    body = _body(document, params)
    base = _object(document, _name(params, "base_name"))
    if body not in base.InList:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Feature {base.Name!r} is not inside body {body.Name!r}",
        )
    if getattr(body, "Tip", base) is not base:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Dress-up base {base.Name!r} is not the current body tip",
            data={"body_tip": getattr(body.Tip, "Name", None)},
        )
    dressup_type = _name(params, "dressup_type")
    if dressup_type not in {"fillet", "chamfer"}:
        raise WalterRpcError("INVALID_REQUEST", "dressup_type must be fillet or chamfer")
    sub_elements = params.get("sub_elements", [])
    if (
        not isinstance(sub_elements, list)
        or not sub_elements
        or any(
            not isinstance(item, str) or _EDGE_NAME.fullmatch(item) is None
            for item in sub_elements
        )
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "sub_elements must be a non-empty list of EdgeN names",
        )
    edge_count = len(getattr(getattr(base, "Shape", None), "Edges", []))
    for sub_element in sub_elements:
        edge_index = int(_EDGE_NAME.fullmatch(sub_element).group(1))
        if edge_index > edge_count:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"{sub_element!r} does not exist on {base.Name!r}",
                data={"edge_count": edge_count},
            )
    object_name = _name(params, "object_name", dressup_type.title())
    if document.getObject(object_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {object_name!r} already exists")
    type_id = "PartDesign::Fillet" if dressup_type == "fillet" else "PartDesign::Chamfer"
    dressup = body.newObject(type_id, object_name)
    dressup.Label = _label(params, object_name)
    dressup.Base = (base, sub_elements)
    size_property = "Radius" if dressup_type == "fillet" else "Size"
    size = _number(params, "size", positive=True)
    setattr(dressup, size_property, size)
    if "size_expression" in params:
        _set_expression(dressup, size_property, params["size_expression"])
    body.Tip = dressup
    document.recompute()
    _assert_single_solid(document, body)
    return _result(
        dressup,
        body={"Name": body.Name, "Label": body.Label},
        base={"Name": base.Name, "Label": base.Label},
        sub_elements=sub_elements,
        dressup_type=dressup_type,
    )


def _circle_centers(params: dict[str, Any]) -> list[Any]:
    centers = params.get("centers")
    if not isinstance(centers, list) or not centers:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "centers must be a non-empty list of 2D or 3D points",
        )
    return [_point(center, f"centers[{index}]") for index, center in enumerate(centers)]


def _create_circle_sketch(
    document: Any,
    body: Any,
    *,
    object_name: str,
    support: Any,
    sub_elements: list[str],
    centers: list[Any],
    diameter: float,
    diameter_expression: str | None,
    insertion: _DressupInsertion | None = None,
) -> Any:
    import Part
    from Sketcher import Constraint

    if document.getObject(object_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {object_name!r} already exists")
    sketch = _new_body_object(
        document,
        body,
        "Sketcher::SketchObject",
        object_name,
        insertion,
    )
    sketch.Label = object_name
    sketch.AttachmentSupport = (support, sub_elements)
    sketch.MapMode = "FlatFace"
    for index, center in enumerate(centers):
        geometry_index = int(
            sketch.addGeometry(
                Part.Circle(
                    center,
                    __import__("FreeCAD").Vector(0, 0, 1),
                    diameter / 2,
                )
            )
        )
        center_x = int(
            sketch.addConstraint(
                Constraint(
                    "DistanceX",
                    geometry_index,
                    3,
                    float(center.x),
                )
            )
        )
        center_y = int(
            sketch.addConstraint(
                Constraint(
                    "DistanceY",
                    geometry_index,
                    3,
                    float(center.y),
                )
            )
        )
        diameter_constraint = int(
            sketch.addConstraint(Constraint("Diameter", geometry_index, diameter))
        )
        sketch.renameConstraint(center_x, f"CenterX{index + 1}")
        sketch.renameConstraint(center_y, f"CenterY{index + 1}")
        sketch.renameConstraint(diameter_constraint, f"Diameter{index + 1}")
        if diameter_expression is not None:
            sketch.setExpression(
                f"Constraints[{diameter_constraint}]",
                diameter_expression,
            )
    if insertion is None:
        document.recompute()
    else:
        sketch.recompute()
    diagnostics = _sketch_diagnostics(sketch)
    _assert_sketch_fully_constrained(document, sketch, diagnostics)
    return sketch


def _countersink_pocket(
    document: Any,
    body: Any,
    *,
    sketch: Any,
    object_name: str,
    length: float | None,
    length_expression: str | None,
    through_all: bool = False,
    reversed_dir: bool = False,
    insertion: _DressupInsertion | None = None,
) -> Any:
    if document.getObject(object_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {object_name!r} already exists")
    pocket = _new_body_object(
        document,
        body,
        "PartDesign::Pocket",
        object_name,
        insertion,
    )
    pocket.Label = object_name
    pocket.Profile = sketch
    if through_all:
        pocket.Type = "ThroughAll"
    else:
        pocket.Length = length if length is not None else 1.0
        if length_expression is not None:
            _set_expression(pocket, "Length", length_expression)
    if reversed_dir:
        pocket.Reversed = True
    if insertion is None:
        body.Tip = pocket
        document.recompute()
        if "Error" in getattr(pocket, "State", []):
            raise WalterRpcError(
                "RECOMPUTE_FAILED",
                f"Pocket {pocket.Name!r} failed to recompute",
                data={"object_name": pocket.Name, "state": list(pocket.State)},
            )
        _assert_single_solid(document, body)
    else:
        pocket.recompute()
        if "Error" in getattr(pocket, "State", []):
            raise WalterRpcError(
                "RECOMPUTE_FAILED",
                f"Pocket {pocket.Name!r} failed to recompute",
                data={"object_name": pocket.Name, "state": list(pocket.State)},
            )
        _assert_feature_single_solid(pocket)
    _hide_consumed_sketch(sketch)
    return pocket


def _countersink_hole(
    document: Any,
    body: Any,
    *,
    sketch: Any,
    object_name: str,
    hole_diameter: float,
    hole_diameter_expression: str | None,
    countersink_diameter: float,
    countersink_diameter_expression: str | None,
    countersink_angle_deg: float,
    countersink_angle_expression: str | None,
    hole_depth: float | None,
    hole_depth_expression: str | None,
    through_all: bool,
    reversed_dir: bool,
    insertion: _DressupInsertion | None = None,
) -> Any:
    if document.getObject(object_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {object_name!r} already exists")
    hole = _new_body_object(
        document,
        body,
        "PartDesign::Hole",
        object_name,
        insertion,
    )
    hole.Label = object_name
    hole.Profile = sketch
    hole.Diameter = hole_diameter
    if hole_diameter_expression is not None:
        _set_expression(hole, "Diameter", hole_diameter_expression)
    hole.DrillPoint = "Flat"
    hole.HoleCutType = "Countersink"
    hole.HoleCutCustomValues = True
    hole.HoleCutDiameter = countersink_diameter
    if countersink_diameter_expression is not None:
        _set_expression(hole, "HoleCutDiameter", countersink_diameter_expression)
    hole.HoleCutCountersinkAngle = countersink_angle_deg
    if countersink_angle_expression is not None:
        _set_expression(hole, "HoleCutCountersinkAngle", countersink_angle_expression)
    if through_all:
        hole.DepthType = "ThroughAll"
    else:
        hole.DepthType = "Dimension"
        hole.Depth = hole_depth if hole_depth is not None else 1.0
        if hole_depth_expression is not None:
            _set_expression(hole, "Depth", hole_depth_expression)
    hole.Reversed = reversed_dir
    if insertion is None:
        body.Tip = hole
        document.recompute()
        if "Error" in getattr(hole, "State", []):
            raise WalterRpcError(
                "RECOMPUTE_FAILED",
                f"Hole {hole.Name!r} failed to recompute",
                data={"object_name": hole.Name, "state": list(hole.State)},
            )
        _assert_single_solid(document, body)
    else:
        hole.recompute()
        if "Error" in getattr(hole, "State", []):
            raise WalterRpcError(
                "RECOMPUTE_FAILED",
                f"Hole {hole.Name!r} failed to recompute",
                data={"object_name": hole.Name, "state": list(hole.State)},
            )
        _assert_feature_single_solid(hole)
    _hide_consumed_sketch(sketch)
    return hole


def add_countersunk_hole_pattern(
    document: Any, params: dict[str, Any]
) -> dict[str, Any]:
    body = _body(document, params)
    centers = _circle_centers(params)
    hole_cut_type = params.get("hole_cut_type", "counterbore")
    if hole_cut_type not in {"counterbore", "countersink"}:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "hole_cut_type must be 'counterbore' or 'countersink'",
        )
    through_all = params.get("through_all", False)
    if not isinstance(through_all, bool):
        raise WalterRpcError("INVALID_REQUEST", "through_all must be a boolean")
    reversed_dir = params.get("reversed", False)
    if not isinstance(reversed_dir, bool):
        raise WalterRpcError("INVALID_REQUEST", "reversed must be a boolean")

    hole_diameter = _number(params, "hole_diameter", positive=True)
    countersink_diameter = _number(params, "countersink_diameter", positive=True)
    if countersink_diameter <= hole_diameter:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "countersink_diameter must be greater than hole_diameter",
        )

    raw_hole_depth = params.get("hole_depth")
    hole_depth_expression = params.get("hole_depth_expression")
    if through_all:
        if hole_depth_expression is not None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "hole_depth_expression cannot be used when through_all is True",
            )
        hole_depth = (
            _number(params, "hole_depth", positive=True)
            if raw_hole_depth is not None
            else None
        )
    else:
        if raw_hole_depth is None and hole_depth_expression is None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "hole_depth or hole_depth_expression is required when through_all is False",
            )
        hole_depth = (
            _number(params, "hole_depth", positive=True)
            if raw_hole_depth is not None
            else 1.0
        )

    raw_cs_depth = params.get("countersink_depth")
    cs_depth_expression = params.get("countersink_depth_expression")
    raw_angle = params.get("countersink_angle_deg")
    angle_expression = params.get("countersink_angle_expression")

    if hole_cut_type == "counterbore":
        if raw_angle is not None or angle_expression is not None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                (
                    "countersink_angle_deg and countersink_angle_expression "
                    "are only valid for hole_cut_type='countersink'"
                ),
            )
        if raw_cs_depth is None and cs_depth_expression is None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                (
                    "countersink_depth or countersink_depth_expression "
                    "is required for hole_cut_type='counterbore'"
                ),
            )
        countersink_depth = (
            _number(params, "countersink_depth", positive=True)
            if raw_cs_depth is not None
            else 1.0
        )
        if (
            not through_all
            and raw_hole_depth is not None
            and raw_cs_depth is not None
            and hole_depth is not None
            and countersink_depth > hole_depth
        ):
            raise WalterRpcError(
                "INVALID_REQUEST",
                "countersink_depth must not exceed hole_depth",
            )
    else:
        if raw_cs_depth is not None or cs_depth_expression is not None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                (
                    "countersink_depth and countersink_depth_expression "
                    "are not supported for hole_cut_type='countersink'"
                ),
            )
        countersink_angle_deg = (
            _number(params, "countersink_angle_deg", positive=True)
            if raw_angle is not None
            else 90.0
        )
        if countersink_angle_deg >= 180.0:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "countersink_angle_deg must be between 0 and 180 degrees",
            )

    support_sub_element = params.get("support_sub_element")
    if support_sub_element is not None and (
        not isinstance(support_sub_element, str) or not support_sub_element.strip()
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "support_sub_element must be a non-empty string",
        )
    support, sub_elements, generated_face = _resolve_support(
        document,
        body,
        _name(params, "support_name"),
        support_sub_element=support_sub_element,
        allow_generated_face=bool(params.get("allow_generated_face", False)),
    )
    insertion = _dressup_insertion(document, body)
    _reject_dressup_dependency(support, insertion, role="Support")
    prefix = _name(params, "object_name", "CountersunkHoles")
    through_sketch = _create_circle_sketch(
        document,
        body,
        object_name=f"{prefix}HoleSketch",
        support=support,
        sub_elements=sub_elements,
        centers=centers,
        diameter=hole_diameter,
        diameter_expression=params.get("hole_diameter_expression"),
        insertion=insertion,
    )

    if hole_cut_type == "countersink":
        hole_feature = _countersink_hole(
            document,
            body,
            sketch=through_sketch,
            object_name=f"{prefix}Holes",
            hole_diameter=hole_diameter,
            hole_diameter_expression=params.get("hole_diameter_expression"),
            countersink_diameter=countersink_diameter,
            countersink_diameter_expression=params.get(
                "countersink_diameter_expression"
            ),
            countersink_angle_deg=countersink_angle_deg,
            countersink_angle_expression=angle_expression,
            hole_depth=hole_depth,
            hole_depth_expression=hole_depth_expression,
            through_all=through_all,
            reversed_dir=reversed_dir,
            insertion=insertion,
        )
        dressup_insertion = _finish_dressup_insertion(
            document,
            body,
            hole_feature,
            insertion,
        )
        return {
            "body": object_summary(body, include_visibility=False),
            "hole_cut_type": "countersink",
            "countersink_angle_deg": countersink_angle_deg,
            "through_all": through_all,
            "reversed": reversed_dir,
            "through_sketch": object_summary(through_sketch, include_visibility=False),
            "hole_feature": object_summary(hole_feature, include_visibility=False),
            "center_count": len(centers),
            "support": _support_result(support, support_sub_element, generated_face),
            "sketches": [_sketch_diagnostics(through_sketch)],
            "dressup_insertion": dressup_insertion,
        }

    through_pocket = _countersink_pocket(
        document,
        body,
        sketch=through_sketch,
        object_name=f"{prefix}Holes",
        length=hole_depth,
        length_expression=hole_depth_expression,
        through_all=through_all,
        reversed_dir=reversed_dir,
        insertion=insertion,
    )
    countersink_sketch = _create_circle_sketch(
        document,
        body,
        object_name=f"{prefix}CountersinkSketch",
        support=support,
        sub_elements=sub_elements,
        centers=centers,
        diameter=countersink_diameter,
        diameter_expression=params.get("countersink_diameter_expression"),
        insertion=insertion,
    )
    countersink_pocket = _countersink_pocket(
        document,
        body,
        sketch=countersink_sketch,
        object_name=f"{prefix}Countersinks",
        length=countersink_depth,
        length_expression=cs_depth_expression,
        through_all=False,
        reversed_dir=reversed_dir,
        insertion=insertion,
    )
    dressup_insertion = _finish_dressup_insertion(
        document,
        body,
        countersink_pocket,
        insertion,
    )
    return {
        "body": object_summary(body, include_visibility=False),
        "hole_cut_type": "counterbore",
        "through_all": through_all,
        "reversed": reversed_dir,
        "through_sketch": object_summary(through_sketch, include_visibility=False),
        "through_pocket": object_summary(through_pocket, include_visibility=False),
        "countersink_sketch": object_summary(
            countersink_sketch, include_visibility=False
        ),
        "countersink_pocket": object_summary(
            countersink_pocket, include_visibility=False
        ),
        "center_count": len(centers),
        "support": _support_result(support, support_sub_element, generated_face),
        "sketches": [
            _sketch_diagnostics(through_sketch),
            _sketch_diagnostics(countersink_sketch),
        ],
        "dressup_insertion": dressup_insertion,
    }


_METHODS = {
    "create_body": create_body,
    "create_varset": create_varset,
    "set_parameter": set_parameter,
    "set_object_property": set_object_property,
    "create_sketch": create_sketch,
    "add_sketch_geometry_and_constraints": add_sketch_geometry_and_constraints,
    "add_datum_plane": add_datum_plane,
    "add_pad": add_pad,
    "add_pocket": add_pocket,
    "add_revolution": add_revolution,
    "add_loft": add_loft,
    "add_pattern": add_pattern,
    "add_dressup": add_dressup,
    "add_countersunk_hole_pattern": add_countersunk_hole_pattern,
}


def execute_modeling(
    method: str,
    params: dict[str, Any],
    document: Any,
    *,
    app: Any = None,
) -> dict[str, Any]:
    """Execute one registered native modeling method."""
    if method == "set_object_property":
        return set_object_property(document, params, app=app)
    try:
        handler = _METHODS[method]
    except KeyError as exc:
        raise AssertionError(f"Unhandled modeling method {method}") from exc
    return handler(document, params)
