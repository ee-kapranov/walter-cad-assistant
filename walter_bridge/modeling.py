"""Native PartDesign, VarSet, and Sketcher modeling primitives."""

from __future__ import annotations

import re
from typing import Any

from walter_bridge.inspector import compact_value, object_summary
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
_PARAMETER_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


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


def _sketch_diagnostics(sketch: Any) -> dict[str, Any]:
    return {
        "solver_ok": int(sketch.solve()) == 0,
        "fully_constrained": bool(sketch.FullyConstrained),
        "conflicting_constraints": [int(item) for item in sketch.ConflictingConstraints],
        "redundant_constraints": [int(item) for item in sketch.RedundantConstraints],
        "partially_redundant_constraints": [
            int(item) for item in sketch.PartiallyRedundantConstraints
        ],
    }


def _result(obj: Any, **extra: Any) -> dict[str, Any]:
    return {"object": object_summary(obj, include_visibility=False), **extra}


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


def _resolve_support(document: Any, body: Any, support_name: str) -> Any:
    if support_name in _ORIGIN_PLANES:
        support = document.getObject(support_name)
        if support is None:
            raise WalterRpcError(
                "INVALID_REQUEST", f"Origin plane {support_name!r} was not found"
            )
        return support
    support = _object(document, support_name, {"PartDesign::Plane"})
    if body not in support.InList:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Datum plane {support_name!r} does not belong to body {body.Name!r}",
        )
    return support


def create_sketch(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    body = _body(document, params)
    sketch_name = _name(params, "object_name", "Sketch")
    if document.getObject(sketch_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {sketch_name!r} already exists")
    support = _resolve_support(document, body, _name(params, "support_name", "XY_Plane"))
    sketch = body.newObject("Sketcher::SketchObject", sketch_name)
    sketch.Label = _label(params, sketch_name)
    sketch.AttachmentSupport = (support, [""])
    sketch.MapMode = "FlatFace"
    return _result(sketch, support={"Name": support.Name, "TypeId": support.TypeId})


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
        elif geometry_type == "point":
            geometry = Part.Point(_point(item.get("position"), f"geometry[{index}].position"))
        else:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"geometry[{index}].type is unsupported",
                data={"supported_types": ["line", "circle", "point"]},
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
    geometry_indices = _add_geometry(sketch, geometry)
    constraint_indices: list[int] = []
    try:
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
    except KeyError as exc:
        raise WalterRpcError(
            "INVALID_REQUEST", f"Constraint is missing required field {exc.args[0]!r}"
        ) from exc
    except (TypeError, ValueError, RuntimeError) as exc:
        raise WalterRpcError("INVALID_REQUEST", "FreeCAD rejected a sketch constraint") from exc
    diagnostics = _sketch_diagnostics(sketch)
    if not diagnostics["solver_ok"] or not diagnostics["fully_constrained"]:
        raise WalterRpcError(
            "RECOMPUTE_FAILED",
            f"Sketch {sketch.Name!r} is not fully constrained",
            data={"sketch": diagnostics},
        )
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
    support = _resolve_support(document, body, _name(params, "support_name", "XY_Plane"))
    datum = body.newObject("PartDesign::Plane", object_name)
    datum.Label = _label(params, object_name)
    datum.AttachmentSupport = (support, [""])
    datum.MapMode = "FlatFace"
    if "offset_z" in params:
        datum.AttachmentOffset.Base.z = _number(params, "offset_z")
    if "offset_expression" in params:
        _set_expression(datum, "AttachmentOffset.Base.z", params["offset_expression"])
    return _result(datum, support={"Name": support.Name, "TypeId": support.TypeId})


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
    feature = body.newObject(type_id, object_name)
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
    document.recompute()
    _assert_single_solid(document, body)
    body.Tip = feature
    return _result(feature, body={"Name": body.Name, "Label": body.Label}, sketch=diagnostics)


def add_pad(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    return _add_feature(document, params, "PartDesign::Pad")


def add_pocket(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    return _add_feature(document, params, "PartDesign::Pocket")


_METHODS = {
    "create_body": create_body,
    "create_varset": create_varset,
    "set_parameter": set_parameter,
    "create_sketch": create_sketch,
    "add_sketch_geometry_and_constraints": add_sketch_geometry_and_constraints,
    "add_datum_plane": add_datum_plane,
    "add_pad": add_pad,
    "add_pocket": add_pocket,
}


def execute_modeling(method: str, params: dict[str, Any], document: Any) -> dict[str, Any]:
    """Execute one registered Sprint 2A modeling method."""
    try:
        handler = _METHODS[method]
    except KeyError as exc:
        raise AssertionError(f"Unhandled modeling method {method}") from exc
    return handler(document, params)
