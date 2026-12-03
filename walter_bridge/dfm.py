"""Read-only native FDM design-for-manufacture audits."""

from __future__ import annotations

import math
from itertools import combinations
from typing import Any

from walter_bridge.analysis import audit_geometry, world_shape_copy
from walter_bridge.protocol import WalterRpcError

DEFAULT_INTERFERENCE_THRESHOLD = 0.05
DEFAULT_MAX_OVERHANG_ANGLE = 45.0
DEFAULT_MIN_WALL_THICKNESS = 0.8
_PLANAR_FACE_TYPE = "Part::GeomPlane"
_DISTANCE_EPSILON = 1e-7
_OPPOSING_NORMAL_TOLERANCE = -0.999


def _finite_number(
    params: dict[str, Any],
    name: str,
    default: float,
    *,
    maximum: float | None = None,
    allow_zero: bool = False,
) -> float:
    value = params.get(name, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be a number")
    result = float(value)
    below_minimum = result < 0 if allow_zero else result <= 0
    if not math.isfinite(result) or below_minimum:
        qualifier = "non-negative" if allow_zero else "positive"
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{name} must be finite and {qualifier}",
        )
    if maximum is not None and result > maximum:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{name} must be less than or equal to {maximum:g}",
        )
    return result


def _face_normal(face: Any) -> Any:
    parameter_range = face.ParameterRange
    u = (float(parameter_range[0]) + float(parameter_range[1])) / 2.0
    v = (float(parameter_range[2]) + float(parameter_range[3])) / 2.0
    normal = face.normalAt(u, v)
    length = float(normal.Length)
    if not math.isfinite(length) or length <= 0:
        raise WalterRpcError("INVALID_REQUEST", "A planar face returned an invalid normal")
    return normal / length


def _planar_faces(shape: Any) -> list[tuple[int, Any, Any]]:
    result: list[tuple[int, Any, Any]] = []
    for index, face in enumerate(shape.Faces, start=1):
        surface = getattr(face, "Surface", None)
        if getattr(surface, "TypeId", None) != _PLANAR_FACE_TYPE:
            continue
        try:
            result.append((index, face, _face_normal(face)))
        except Exception as exc:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Unable to evaluate planar face Face{index}: {exc}",
                data={"sub_element": f"Face{index}"},
            ) from exc
    return result


def _wall_violations(
    object_name: str,
    shape: Any,
    minimum: float,
) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    for first, second in combinations(_planar_faces(shape), 2):
        first_index, first_face, first_normal = first
        second_index, second_face, second_normal = second
        if float(first_normal.dot(second_normal)) > _OPPOSING_NORMAL_TOLERANCE:
            continue
        try:
            distance = float(first_face.distToShape(second_face)[0])
        except Exception as exc:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Wall-distance measurement failed for {object_name!r}: {exc}",
                data={
                    "object_name": object_name,
                    "sub_elements": [f"Face{first_index}", f"Face{second_index}"],
                },
            ) from exc
        if not math.isfinite(distance):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Wall-distance measurement failed for {object_name!r}",
                data={
                    "object_name": object_name,
                    "sub_elements": [f"Face{first_index}", f"Face{second_index}"],
                },
            )
        if distance <= _DISTANCE_EPSILON or distance >= minimum:
            continue
        violations.append(
            {
                "code": "MIN_WALL_THICKNESS",
                "object_name": object_name,
                "sub_elements": [f"Face{first_index}", f"Face{second_index}"],
                "measured": distance,
                "threshold": minimum,
                "unit": "mm",
                "message": (
                    f"Opposing planar faces are {distance:g} mm apart, "
                    f"below the {minimum:g} mm minimum."
                ),
            }
        )
    return violations


def _overhang_violations(
    object_name: str,
    shape: Any,
    maximum: float,
) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    for index, _face, normal in _planar_faces(shape):
        downward = -float(normal.z)
        if downward <= 0:
            continue
        angle = math.degrees(math.asin(max(0.0, min(1.0, downward))))
        if angle <= maximum:
            continue
        violations.append(
            {
                "code": "MAX_OVERHANG_ANGLE",
                "object_name": object_name,
                "sub_elements": [f"Face{index}"],
                "measured": angle,
                "threshold": maximum,
                "unit": "deg",
                "message": (
                    f"Downward planar face has an effective {angle:g} deg overhang, "
                    f"above the {maximum:g} deg maximum."
                ),
            }
        )
    return violations


def _geometry_violations(geometry_audit: dict[str, Any]) -> list[dict[str, Any]]:
    violations = [
        {
            "code": "INVALID_GEOMETRY",
            "object_name": result["Name"],
            "sub_elements": [],
            "measured": False,
            "threshold": True,
            "unit": None,
            "message": f"Object {result['Name']!r} failed native geometry validation.",
        }
        for result in geometry_audit["objects"]
        if not result["valid_geometry"]
    ]
    violations.extend(
        {
            "code": "ASSEMBLY_INTERFERENCE",
            "object_name": pair["first"],
            "sub_elements": [],
            "related_object_name": pair["second"],
            "measured": pair["common_volume"],
            "threshold": pair["interference_threshold"],
            "unit": "mm^3",
            "message": (
                f"Objects {pair['first']!r} and {pair['second']!r} share "
                f"{pair['common_volume']:g} mm^3."
            ),
        }
        for pair in geometry_audit["pairs"]
        if pair["interference"]
    )
    return violations


def _scope_limitations(shapes: list[tuple[Any, Any]]) -> list[dict[str, Any]]:
    limitations: list[dict[str, Any]] = []
    for obj, shape in shapes:
        planar_count = sum(
            getattr(getattr(face, "Surface", None), "TypeId", None) == _PLANAR_FACE_TYPE
            for face in shape.Faces
        )
        non_planar_count = len(shape.Faces) - planar_count
        if non_planar_count:
            limitations.append(
                {
                    "code": "NON_PLANAR_FACES_NOT_EVALUATED",
                    "object_name": obj.Name,
                    "face_count": non_planar_count,
                    "message": (
                        f"{non_planar_count} non-planar face(s) in {obj.Name!r} "
                        "are outside the initial FDM DFM rule scope."
                    ),
                }
            )
    return limitations


def _violation_sort_key(violation: dict[str, Any]) -> tuple[Any, ...]:
    return (
        str(violation["object_name"]),
        str(violation["code"]),
        tuple(str(item) for item in violation["sub_elements"]),
        str(violation.get("related_object_name", "")),
    )


def highlight_dfm(
    gui: Any,
    document: Any,
    violations: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Add exact violating sub-elements to native FreeCAD selection."""
    selections = sorted(
        {
            (str(violation["object_name"]), str(sub_element))
            for violation in violations
            for sub_element in violation["sub_elements"]
        }
    )
    highlighted = [
        {
            "doc_name": document.Name,
            "object_name": object_name,
            "sub_element": sub_element,
        }
        for object_name, sub_element in selections
    ]
    for selection in highlighted:
        gui.Selection.addSelection(
            selection["doc_name"],
            selection["object_name"],
            selection["sub_element"],
        )
    return highlighted


def audit_dfm(
    gui: Any | None,
    document: Any,
    state_revision: int,
    params: dict[str, Any],
) -> dict[str, Any]:
    """Audit native planar FDM geometry without mutating the FreeCAD document."""
    process = params.get("process", "fdm")
    if process != "fdm":
        raise WalterRpcError(
            "INVALID_REQUEST",
            "process must be 'fdm'",
            data={"process": process},
        )
    minimum = _finite_number(
        params,
        "min_wall_thickness",
        DEFAULT_MIN_WALL_THICKNESS,
    )
    maximum = _finite_number(
        params,
        "max_overhang_angle",
        DEFAULT_MAX_OVERHANG_ANGLE,
        maximum=90.0,
        allow_zero=True,
    )
    highlight = params.get("highlight", False)
    if not isinstance(highlight, bool):
        raise WalterRpcError("INVALID_REQUEST", "highlight must be a boolean")
    if highlight and gui is None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "highlight=true requires a running FreeCAD GUI",
        )
    interference_threshold = params.get(
        "interference_threshold",
        DEFAULT_INTERFERENCE_THRESHOLD,
    )
    geometry_audit = audit_geometry(
        document,
        state_revision,
        {
            "object_names": params.get("object_names"),
            "interference_threshold": interference_threshold,
        },
    )
    shapes: list[tuple[Any, Any]] = []
    for name in params["object_names"]:
        obj = document.getObject(name)
        if obj is None:
            raise AssertionError(f"Validated geometry object {name!r} disappeared")
        shapes.append((obj, world_shape_copy(obj)))

    violations = _geometry_violations(geometry_audit)
    for obj, shape in shapes:
        violations.extend(_wall_violations(obj.Name, shape, minimum))
        violations.extend(_overhang_violations(obj.Name, shape, maximum))
    violations.sort(key=_violation_sort_key)
    scope_limitations = _scope_limitations(shapes)
    highlighted = (
        highlight_dfm(gui, document, violations)
        if highlight and gui is not None
        else []
    )
    return {
        "doc_name": document.Name,
        "state_revision": state_revision,
        "process": process,
        "rules": {
            "min_wall_thickness": minimum,
            "max_overhang_angle": maximum,
            "interference_threshold": geometry_audit["interference_threshold"],
        },
        "geometry": geometry_audit,
        "violations": violations,
        "violation_count": len(violations),
        "scope_limitations": scope_limitations,
        "highlighted": highlighted,
        "valid": geometry_audit["valid_geometry"]
        and not geometry_audit["interference"]
        and not violations
        and not scope_limitations,
    }
