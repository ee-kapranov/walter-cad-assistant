"""Read-only native design-for-manufacture audits."""

from __future__ import annotations

import math
from itertools import combinations
from typing import Any

from walter_bridge.analysis import audit_geometry, world_shape_copy
from walter_bridge.dfm_profiles import vendor_profile
from walter_bridge.inspector import sanitize_model_string
from walter_bridge.protocol import WalterRpcError

DEFAULT_INTERFERENCE_THRESHOLD = 0.05
DEFAULT_MAX_OVERHANG_ANGLE = 45.0
DEFAULT_MIN_WALL_THICKNESS = 0.8
DEFAULT_MIN_BEND_RADIUS_FACTOR = 1.0
DEFAULT_MIN_BEND_FEATURE_CLEARANCE = 1.0
DEFAULT_MIN_K_FACTOR = 0.0
DEFAULT_MAX_K_FACTOR = 1.0
DEFAULT_MIN_INTERNAL_CORNER_RADIUS = 1.0
DEFAULT_MAX_TOOL_REACH = 50.0
DEFAULT_MIN_DRAFT_ANGLE = 1.0
DEFAULT_MAX_WALL_THICKNESS_RATIO = 1.5
MAX_DFM_PLANAR_FACES = 500
MAX_DFM_TOTAL_FACES = 2000
_PLANAR_FACE_TYPE = "Part::GeomPlane"
_CYLINDER_FACE_TYPE = "Part::GeomCylinder"
_LINE_CURVE_TYPE = "Part::GeomLine"
_DISTANCE_EPSILON = 1e-7
_OPPOSING_NORMAL_TOLERANCE = -0.999
_PROPERTY_TOLERANCE = 1e-6
_FULL_CIRCLE_RADIANS = 2.0 * math.pi
_VERTICAL_AXIS_TOLERANCE = 0.999999
_ACCESS_AXIS_Z_EPSILON = 1e-9
_MAX_TOOL_TAPER_ANGLE = 89.999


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


def _optional_object_names(params: dict[str, Any], name: str) -> list[str]:
    value = params.get(name)
    if value is None:
        return []
    if not isinstance(value, list) or not value:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{name} must be a non-empty array when provided",
        )
    names: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"{name}[{index}] must be a non-empty string",
            )
        names.append(item.strip())
    if len(set(names)) != len(names):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{name} must not contain duplicates",
            data={name: names},
        )
    return names


def _optional_object_name(params: dict[str, Any], name: str) -> str | None:
    value = params.get(name)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{name} must be a non-empty string when provided",
        )
    return value.strip()


def _optional_lateral_toolpath(
    params: dict[str, Any],
) -> list[tuple[float, float]]:
    value = params.get("lateral_toolpath_points")
    if value is None:
        return []
    if not isinstance(value, list) or len(value) < 2:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "lateral_toolpath_points must contain at least two XY points",
        )
    points: list[tuple[float, float]] = []
    for index, point in enumerate(value):
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"lateral_toolpath_points[{index}] must contain exactly X and Y",
            )
        coordinates: list[float] = []
        for coordinate, label in zip(point, ("X", "Y"), strict=True):
            if isinstance(coordinate, bool) or not isinstance(
                coordinate, (int, float)
            ):
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"lateral_toolpath_points[{index}] {label} must be a number",
                )
            result = float(coordinate)
            if not math.isfinite(result):
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"lateral_toolpath_points[{index}] {label} must be finite",
                )
            coordinates.append(result)
        normalized = (coordinates[0], coordinates[1])
        if points:
            previous = points[-1]
            if math.hypot(
                normalized[0] - previous[0],
                normalized[1] - previous[1],
            ) <= _DISTANCE_EPSILON:
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    "lateral_toolpath_points must not contain duplicate "
                    "consecutive points",
                )
        points.append(normalized)
    return points


def _pull_direction(params: dict[str, Any]) -> tuple[float, float, float]:
    value = params.get("pull_direction", (0.0, 0.0, 1.0))
    if value is None:
        value = (0.0, 0.0, 1.0)
    if isinstance(value, str):
        normalized = value.strip().lower()
        aliases = {
            "+z": (0.0, 0.0, 1.0),
            "-z": (0.0, 0.0, -1.0),
            "+x": (1.0, 0.0, 0.0),
            "-x": (-1.0, 0.0, 0.0),
            "+y": (0.0, 1.0, 0.0),
            "-y": (0.0, -1.0, 0.0),
        }
        value = aliases.get(normalized)
        if value is None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "pull_direction must be +Z, -Z, +X, -X, +Y, -Y, or a 3D vector",
            )
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "pull_direction must contain exactly X, Y, and Z components",
        )
    components: list[float] = []
    for component in value:
        if isinstance(component, bool) or not isinstance(component, (int, float)):
            raise WalterRpcError(
                "INVALID_REQUEST",
                "pull_direction components must be numbers",
            )
        result = float(component)
        if not math.isfinite(result):
            raise WalterRpcError(
                "INVALID_REQUEST",
                "pull_direction components must be finite",
            )
        components.append(result)
    length = math.sqrt(sum(component * component for component in components))
    if length <= _DISTANCE_EPSILON:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "pull_direction must be a non-zero direction",
        )
    return tuple(component / length for component in components)


def _injection_molding_violations(
    object_name: str,
    shape: Any,
    pull_direction: tuple[float, float, float],
    min_draft_angle: float,
    max_wall_ratio: float,
) -> list[dict[str, Any]]:
    faces = getattr(shape, "Faces", [])
    if len(faces) > MAX_DFM_TOTAL_FACES:
        return []
    violations: list[dict[str, Any]] = []
    for index, face in enumerate(faces, 1):
        sub_element = f"Face{index}"
        try:
            normal = face.normalAt(0.0, 0.0)
            nx, ny, nz = float(normal.x), float(normal.y), float(normal.z)
            length = math.sqrt(nx * nx + ny * ny + nz * nz)
            if length <= _DISTANCE_EPSILON:
                continue
            nx, ny, nz = nx / length, ny / length, nz / length
            normal_pull = nx * pull_direction[0] + ny * pull_direction[1] + nz * pull_direction[2]

            # Angle of the wall normal away from the mold plane: zero for a
            # strictly vertical wall and 90 degrees for a plane normal to pull.
            normal_angle = math.degrees(math.acos(min(1.0, abs(normal_pull))))
            draft_angle = abs(90.0 - normal_angle)
            if abs(normal_pull) < 0.999 and draft_angle < min_draft_angle:
                violations.append(
                    {
                        "code": "draft_angle",
                        "severity": "violation",
                        "object": object_name,
                        "sub_element": sub_element,
                        "message": (
                            f"{sub_element} draft angle {draft_angle:.2f} deg is below "
                            f"the minimum {min_draft_angle:.2f} deg"
                        ),
                        "measured_value": draft_angle,
                        "limit": min_draft_angle,
                    }
                )
            if normal_pull < -0.05:
                violations.append(
                    {
                        "code": "undercut",
                        "severity": "violation",
                        "object": object_name,
                        "sub_element": sub_element,
                        "message": (
                            f"{sub_element} faces opposite the +mold-pull direction "
                            "and may be an undercut"
                        ),
                        "measured_value": normal_pull,
                        "limit": -0.05,
                    }
                )
        except (AttributeError, TypeError, ValueError, ZeroDivisionError):
            continue

    try:
        box = shape.BoundBox
        dimensions = [
            float(box.XLength),
            float(box.YLength),
            float(box.ZLength),
        ]
        positive = [dimension for dimension in dimensions if dimension > _DISTANCE_EPSILON]
        if len(positive) >= 2:
            wall_ratio = max(positive) / min(positive)
            if wall_ratio > max_wall_ratio:
                violations.append(
                    {
                        "code": "wall_thickness_ratio",
                        "severity": "violation",
                        "object": object_name,
                        "sub_element": None,
                        "message": (
                            f"Bounding wall thickness ratio {wall_ratio:.2f}x exceeds "
                            f"{max_wall_ratio:.2f}x"
                        ),
                        "measured_value": wall_ratio,
                        "limit": max_wall_ratio,
                    }
                )
    except (AttributeError, TypeError, ValueError) as exc:
        violations.append(
            {
                "rule": "wall_thickness_ratio",
                "object": None,
                "sub_element": None,
                "message": (
                    "Wall-thickness ratio could not be measured: "
                    f"{type(exc).__name__}: {exc}"
                ),
                "measured_value": None,
                "limit": max_wall_ratio,
            }
        )
    return violations


def _tool_axis(params: dict[str, Any]) -> tuple[float, float, float]:
    value = params.get("tool_axis", (0.0, 0.0, 1.0))
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "tool_axis must contain exactly X, Y, and Z components",
        )
    components: list[float] = []
    for component, label in zip(value, ("X", "Y", "Z"), strict=True):
        if isinstance(component, bool) or not isinstance(component, (int, float)):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"tool_axis {label} must be a number",
            )
        result = float(component)
        if not math.isfinite(result):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"tool_axis {label} must be finite",
            )
        components.append(result)
    length = math.sqrt(sum(component * component for component in components))
    if length <= _DISTANCE_EPSILON:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "tool_axis must be a non-zero direction",
        )
    normalized = (
        components[0] / length,
        components[1] / length,
        components[2] / length,
    )
    if normalized[2] <= _ACCESS_AXIS_Z_EPSILON:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "tool_axis must have a positive Z component toward the access plane",
        )
    return normalized


def _is_global_z_axis(axis: tuple[float, float, float]) -> bool:
    return (
        abs(axis[0]) <= _PROPERTY_TOLERANCE
        and abs(axis[1]) <= _PROPERTY_TOLERANCE
        and math.isclose(
            axis[2],
            1.0,
            rel_tol=_PROPERTY_TOLERANCE,
            abs_tol=_PROPERTY_TOLERANCE,
        )
    )


def _toolpath_plane_point(
    floor_point: Any,
    point: tuple[float, float],
    tool_axis: tuple[float, float, float],
) -> Any:
    """Project an absolute XY point onto the floor's tool-normal plane."""
    x, y = point
    z = float(floor_point.z) - (
        tool_axis[0] * (x - float(floor_point.x))
        + tool_axis[1] * (y - float(floor_point.y))
    ) / tool_axis[2]
    if not math.isfinite(z):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "lateral toolpath projection must produce finite coordinates",
            data={"point": [x, y]},
        )
    return type(floor_point)(x, y, z)


def _required_positive_number(params: dict[str, Any], name: str) -> float:
    if name not in params:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{name} is required for CNC swept-envelope checks",
        )
    return _finite_number(params, name, 1.0)


def _tool_taper_angle(params: dict[str, Any]) -> float:
    value = params.get("tool_taper_angle", 0.0)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "tool_taper_angle must be a number",
        )
    result = float(value)
    if (
        not math.isfinite(result)
        or result < 0
        or result > _MAX_TOOL_TAPER_ANGLE
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "tool_taper_angle must be finite and between 0 and 89.999 degrees",
        )
    return result


def _tool_radius_at_distance(
    diameter: float,
    taper_angle: float,
    distance: float,
) -> float:
    return diameter / 2.0 + distance * math.tan(math.radians(taper_angle))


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
    faces = getattr(shape, "Faces", [])
    if len(faces) > MAX_DFM_TOTAL_FACES:
        return []
    planar: list[tuple[int, Any, Any]] = []
    for index, face in enumerate(faces, start=1):
        surface = getattr(face, "Surface", None)
        if getattr(surface, "TypeId", None) != _PLANAR_FACE_TYPE:
            continue
        if len(planar) >= MAX_DFM_PLANAR_FACES:
            return []
        try:
            planar.append((index, face, _face_normal(face)))
        except Exception as exc:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Unable to evaluate planar face Face{index}: {exc}",
                data={"sub_element": f"Face{index}"},
            ) from exc
    violations: list[dict[str, Any]] = []
    for first, second in combinations(planar, 2):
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
    if len(getattr(shape, "Faces", [])) > MAX_DFM_TOTAL_FACES:
        return []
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
        faces = getattr(shape, "Faces", [])
        total_faces = len(faces)
        if total_faces > MAX_DFM_TOTAL_FACES:
            limitations.append(
                {
                    "code": "HIGH_FACE_COUNT_TESSELLATED_SHAPE",
                    "object_name": obj.Name,
                    "face_count": total_faces,
                    "planar_face_count": None,
                    "max_planar_faces": MAX_DFM_PLANAR_FACES,
                    "max_total_faces": MAX_DFM_TOTAL_FACES,
                    "message": (
                        f"{obj.Name!r} has {total_faces} faces (exceeds "
                        f"{MAX_DFM_TOTAL_FACES}); pairwise planar DFM checks "
                        "were skipped to keep FreeCAD responsive."
                    ),
                }
            )
            continue
        planar_count = sum(
            getattr(getattr(face, "Surface", None), "TypeId", None) == _PLANAR_FACE_TYPE
            for face in faces
        )
        if planar_count > MAX_DFM_PLANAR_FACES:
            limitations.append(
                {
                    "code": "HIGH_FACE_COUNT_TESSELLATED_SHAPE",
                    "object_name": obj.Name,
                    "face_count": total_faces,
                    "planar_face_count": planar_count,
                    "max_planar_faces": MAX_DFM_PLANAR_FACES,
                    "max_total_faces": MAX_DFM_TOTAL_FACES,
                    "message": (
                        f"{obj.Name!r} has {planar_count} planar faces (exceeds "
                        f"{MAX_DFM_PLANAR_FACES}); pairwise wall-thickness DFM "
                        "checks were skipped to keep FreeCAD responsive."
                    ),
                }
            )
        non_planar_count = total_faces - planar_count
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


def _native_number(obj: Any, names: tuple[str, ...]) -> float | None:
    for name in names:
        if not hasattr(obj, name):
            continue
        value = getattr(obj, name)
        value = getattr(value, "Value", value)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        result = float(value)
        if math.isfinite(result):
            return result
        return None
    return None


def _linked_base(obj: Any) -> Any | None:
    link = getattr(obj, "baseObject", None)
    if isinstance(link, tuple) and link:
        return link[0]
    return link


def _inherited_native_number(
    obj: Any,
    names: tuple[str, ...],
) -> tuple[float | None, str | None]:
    visited: set[int] = set()
    current = obj
    while current is not None and id(current) not in visited:
        visited.add(id(current))
        value = _native_number(current, names)
        if value is not None:
            return value, str(current.Name)
        current = _linked_base(current)
    return None, None


def _known_bend_radii(obj: Any, default_thickness: float) -> set[float]:
    radii: set[float] = set()
    visited: set[int] = set()
    current = obj
    while current is not None and id(current) not in visited:
        visited.add(id(current))
        radius = _native_number(current, ("Radius", "radius"))
        thickness = _native_number(current, ("Thickness", "thickness"))
        if radius is not None and radius > 0:
            radii.add(radius)
            radii.add(radius + (thickness or default_thickness))
        current = _linked_base(current)
    return radii


def _cylinder_faces(shape: Any) -> list[tuple[int, Any, float]]:
    result: list[tuple[int, Any, float]] = []
    for index, face in enumerate(shape.Faces, start=1):
        surface = getattr(face, "Surface", None)
        if getattr(surface, "TypeId", None) != _CYLINDER_FACE_TYPE:
            continue
        radius = getattr(surface, "Radius", None)
        if isinstance(radius, bool) or not isinstance(radius, (int, float)):
            continue
        radius = float(radius)
        if math.isfinite(radius) and radius > 0:
            result.append((index, face, radius))
    return result


def _same_radius(first: float, second: float) -> bool:
    return math.isclose(
        first,
        second,
        rel_tol=_PROPERTY_TOLERANCE,
        abs_tol=_PROPERTY_TOLERANCE,
    )


def _sheetmetal_violations(
    objects_and_shapes: list[tuple[Any, Any]],
    minimum_radius_factor: float,
    minimum_clearance: float,
    minimum_k_factor: float,
    maximum_k_factor: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    violations: list[dict[str, Any]] = []
    limitations: list[dict[str, Any]] = []
    for obj, shape in objects_and_shapes:
        thickness, thickness_source = _inherited_native_number(
            obj,
            ("Thickness", "thickness"),
        )
        radius = _native_number(obj, ("Radius", "radius"))
        if thickness is None or thickness <= 0:
            limitations.append(
                {
                    "code": "SHEET_THICKNESS_NOT_AVAILABLE",
                    "object_name": obj.Name,
                    "message": (
                        f"Object {obj.Name!r} does not expose a positive native "
                        "Thickness property on itself or its base-object chain."
                    ),
                }
            )
            continue
        if radius is None or radius <= 0:
            limitations.append(
                {
                    "code": "BEND_RADIUS_NOT_AVAILABLE",
                    "object_name": obj.Name,
                    "message": (
                        f"Object {obj.Name!r} does not expose a positive native "
                        "Radius property."
                    ),
                }
            )
            continue

        cylinder_faces = _cylinder_faces(shape)
        known_bend_radii = _known_bend_radii(obj, thickness)
        bend_faces = [
            item
            for item in cylinder_faces
            if any(_same_radius(item[2], known) for known in known_bend_radii)
        ]
        if not bend_faces:
            limitations.append(
                {
                    "code": "BEND_FACE_NOT_CLASSIFIED",
                    "object_name": obj.Name,
                    "message": (
                        f"No cylindrical face on {obj.Name!r} matches its native "
                        f"{radius:g} mm radius or {radius + thickness:g} mm outer radius."
                    ),
                }
            )

        required_radius = minimum_radius_factor * thickness
        if radius < required_radius:
            violations.append(
                {
                    "code": "MIN_BEND_RADIUS",
                    "object_name": obj.Name,
                    "sub_elements": [f"Face{index}" for index, _face, _value in bend_faces],
                    "measured": radius,
                    "threshold": required_radius,
                    "unit": "mm",
                    "radius_factor": radius / thickness,
                    "minimum_radius_factor": minimum_radius_factor,
                    "thickness": thickness,
                    "thickness_source": thickness_source,
                    "message": (
                        f"Bend radius {radius:g} mm is below the required "
                        f"{required_radius:g} mm ({minimum_radius_factor:g} × thickness)."
                    ),
                }
            )

        k_factor = _native_number(obj, ("kfactor", "KFactor"))
        if k_factor is not None:
            standard = str(getattr(obj, "KFactorStandard", "ansi")).lower()
            normalized_k_factor = k_factor / 2.0 if standard == "din" else k_factor
            if not minimum_k_factor <= normalized_k_factor <= maximum_k_factor:
                violations.append(
                    {
                        "code": "K_FACTOR_OUT_OF_RANGE",
                        "object_name": obj.Name,
                        "sub_elements": [
                            f"Face{index}" for index, _face, _value in bend_faces
                        ],
                        "measured": normalized_k_factor,
                        "threshold": [minimum_k_factor, maximum_k_factor],
                        "unit": None,
                        "native_value": k_factor,
                        "standard": standard,
                        "message": (
                            f"Normalized K-factor {normalized_k_factor:g} is outside "
                            f"[{minimum_k_factor:g}, {maximum_k_factor:g}]."
                        ),
                    }
                )
        elif getattr(getattr(obj, "Proxy", None), "__class__", type(None)).__name__ in {
            "SMBendWall",
        }:
            limitations.append(
                {
                    "code": "K_FACTOR_NOT_AVAILABLE",
                    "object_name": obj.Name,
                    "message": (
                        f"Native bend object {obj.Name!r} does not expose a K-factor "
                        "property."
                    ),
                }
            )

        bend_face_indexes = {index for index, _face, _radius in bend_faces}
        feature_faces = [
            item for item in cylinder_faces if item[0] not in bend_face_indexes
        ]
        measured_pairs: list[tuple[float, int, int]] = []
        for bend_index, bend_face, _bend_radius in bend_faces:
            for feature_index, feature_face, _feature_radius in feature_faces:
                try:
                    distance = float(bend_face.distToShape(feature_face)[0])
                except Exception as exc:
                    raise WalterRpcError(
                        "INVALID_REQUEST",
                        f"SheetMetal clearance measurement failed for {obj.Name!r}: {exc}",
                        data={
                            "object_name": obj.Name,
                            "sub_elements": [
                                f"Face{bend_index}",
                                f"Face{feature_index}",
                            ],
                        },
                    ) from exc
                if not math.isfinite(distance):
                    raise WalterRpcError(
                        "INVALID_REQUEST",
                        f"SheetMetal clearance measurement failed for {obj.Name!r}",
                        data={
                            "object_name": obj.Name,
                            "sub_elements": [
                                f"Face{bend_index}",
                                f"Face{feature_index}",
                            ],
                        },
                    )
                measured_pairs.append((distance, bend_index, feature_index))
        if measured_pairs:
            distance, bend_index, feature_index = min(measured_pairs)
            if distance < minimum_clearance:
                violations.append(
                    {
                        "code": "MIN_BEND_FEATURE_CLEARANCE",
                        "object_name": obj.Name,
                        "sub_elements": [
                            f"Face{bend_index}",
                            f"Face{feature_index}",
                        ],
                        "measured": distance,
                        "threshold": minimum_clearance,
                        "unit": "mm",
                        "message": (
                            f"Feature face Face{feature_index} is {distance:g} mm "
                            f"from bend face Face{bend_index}, below the "
                            f"{minimum_clearance:g} mm minimum."
                        ),
                    }
                )
    return violations, limitations


def _probe_distance(shape: Any) -> float:
    box = shape.BoundBox
    largest_dimension = max(
        float(box.XLength),
        float(box.YLength),
        float(box.ZLength),
    )
    return max(1e-6, largest_dimension * 1e-5)


def _edge_direction(edge: Any) -> Any | None:
    curve = getattr(edge, "Curve", None)
    if getattr(curve, "TypeId", None) != _LINE_CURVE_TYPE:
        return None
    parameter_range = edge.ParameterRange
    start = edge.valueAt(float(parameter_range[0]))
    end = edge.valueAt(float(parameter_range[1]))
    direction = end - start
    length = float(direction.Length)
    if not math.isfinite(length) or length <= _DISTANCE_EPSILON:
        return None
    return direction / length


def _cnc_sharp_corner_violations(
    object_name: str,
    shape: Any,
    minimum: float,
) -> list[dict[str, Any]]:
    if minimum <= 0:
        return []
    if not shape.Faces:
        return []
    face_type = type(shape.Faces[0])
    distance = _probe_distance(shape)
    violations: list[dict[str, Any]] = []
    for index, edge in enumerate(shape.Edges, start=1):
        direction = _edge_direction(edge)
        if direction is None or abs(float(direction.z)) < _VERTICAL_AXIS_TOLERANCE:
            continue
        try:
            adjacent_faces = list(shape.ancestorsOfType(edge, face_type))
        except Exception as exc:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Unable to classify CNC edge Edge{index}: {exc}",
                data={"object_name": object_name, "sub_element": f"Edge{index}"},
            ) from exc
        if len(adjacent_faces) != 2 or any(
            getattr(getattr(face, "Surface", None), "TypeId", None)
            != _PLANAR_FACE_TYPE
            for face in adjacent_faces
        ):
            continue
        normals = [_face_normal(face) for face in adjacent_faces]
        parameter_range = edge.ParameterRange
        point = edge.valueAt(
            (float(parameter_range[0]) + float(parameter_range[1])) / 2.0
        )
        occupied_quadrants = sum(
            shape.isInside(
                point
                + first_sign * normals[0] * distance
                + second_sign * normals[1] * distance,
                _DISTANCE_EPSILON,
                True,
            )
            for first_sign in (-1.0, 1.0)
            for second_sign in (-1.0, 1.0)
        )
        if occupied_quadrants < 3:
            continue
        violations.append(
            {
                "code": "MIN_INTERNAL_CORNER_RADIUS",
                "object_name": object_name,
                "sub_elements": [f"Edge{index}"],
                "measured": 0.0,
                "threshold": minimum,
                "unit": "mm",
                "corner_type": "sharp_planar",
                "message": (
                    f"Concave vertical edge Edge{index} has zero internal "
                    f"corner radius, below the {minimum:g} mm minimum."
                ),
            }
        )
    return violations


def _cylinder_axis_point(face: Any, surface: Any) -> Any | None:
    axis = getattr(surface, "Axis", None)
    center = getattr(surface, "Center", None)
    point = getattr(face, "CenterOfMass", None)
    if axis is None or center is None or point is None:
        return None
    axis_length = float(axis.Length)
    if not math.isfinite(axis_length) or axis_length <= 0:
        return None
    axis = axis / axis_length
    return center + axis * float(axis.dot(point - center))


def _axis_is_vertical(axis: Any) -> bool:
    if axis is None:
        return False
    length = float(axis.Length)
    return (
        math.isfinite(length)
        and length > 0
        and abs(float(axis.z) / length) >= _VERTICAL_AXIS_TOLERANCE
    )


def _cnc_fillet_corner_violations(
    object_name: str,
    shape: Any,
    minimum: float,
) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    for index, face, radius in _cylinder_faces(shape):
        parameter_range = face.ParameterRange
        angular_span = abs(float(parameter_range[1]) - float(parameter_range[0]))
        if angular_span >= _FULL_CIRCLE_RADIANS - _PROPERTY_TOLERANCE:
            continue
        axis = getattr(face.Surface, "Axis", None)
        if not _axis_is_vertical(axis):
            continue
        axis_point = _cylinder_axis_point(face, face.Surface)
        if axis_point is None:
            continue
        if shape.isInside(axis_point, _DISTANCE_EPSILON, True):
            continue
        if radius >= minimum:
            continue
        violations.append(
            {
                "code": "MIN_INTERNAL_CORNER_RADIUS",
                "object_name": object_name,
                "sub_elements": [f"Face{index}"],
                "measured": radius,
                "threshold": minimum,
                "unit": "mm",
                "corner_type": "filleted_cylindrical",
                "message": (
                    f"Concave cylindrical corner Face{index} has radius "
                    f"{radius:g} mm, below the {minimum:g} mm minimum."
                ),
            }
        )
    return violations


def _cnc_internal_floors(shape: Any) -> list[tuple[int, Any, Any, float]]:
    box = shape.BoundBox
    top_z = float(box.ZMax)
    probe = _probe_distance(shape)
    floors: list[tuple[int, Any, Any, float]] = []
    for index, face, normal in _planar_faces(shape):
        if float(normal.z) < _VERTICAL_AXIS_TOLERANCE:
            continue
        point = getattr(face, "CenterOfMass", None)
        if point is None:
            continue
        floor_z = float(point.z)
        depth = top_z - floor_z
        if not math.isfinite(depth) or depth <= probe:
            continue
        floors.append((index, face, point, depth))
    return floors


def _cnc_reach_violations(
    object_name: str,
    shape: Any,
    maximum: float,
    tool_axis: tuple[float, float, float],
) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    probe = _probe_distance(shape)
    for index, _face, point, depth in _cnc_internal_floors(shape):
        reach = depth / tool_axis[2]
        axis = type(point)(*tool_axis)
        ray_steps = max(2, math.ceil(reach / max(probe * 20.0, 0.1)))
        obstruction_distance: float | None = None
        for step in range(1, ray_steps + 1):
            sample = point + axis * (reach * step / ray_steps)
            if shape.isInside(sample, _DISTANCE_EPSILON, True):
                obstruction_distance = reach * step / ray_steps
                break
        sub_element = f"Face{index}"
        if obstruction_distance is not None:
            violations.append(
                {
                    "code": "TOOL_AXIS_OBSTRUCTION",
                    "object_name": object_name,
                    "sub_elements": [sub_element],
                    "measured": obstruction_distance,
                    "threshold": 0.0,
                    "unit": "mm",
                    "tool_axis": list(tool_axis),
                    "message": (
                        f"Upward-facing internal floor {sub_element} is obstructed "
                        f"after {obstruction_distance:g} mm along tool axis "
                        f"{list(tool_axis)}."
                    ),
                }
            )
        if maximum > 0 and reach > maximum:
            violations.append(
                {
                    "code": "MAX_TOOL_REACH",
                    "object_name": object_name,
                    "sub_elements": [sub_element],
                    "measured": reach,
                    "threshold": maximum,
                    "unit": "mm",
                    "tool_axis": list(tool_axis),
                    "message": (
                        f"Upward-facing internal floor {sub_element} requires "
                        f"{reach:g} mm of reach along tool axis "
                        f"{list(tool_axis)}, above the {maximum:g} mm maximum."
                    ),
                }
            )
    return violations


def _intersecting_envelope_faces(shape: Any, envelope: Any) -> list[str]:
    result: list[str] = []
    for index, face in enumerate(shape.Faces, start=1):
        try:
            distance = float(face.distToShape(envelope)[0])
        except Exception as exc:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Unable to classify intersecting Face{index}: {exc}",
                data={"sub_element": f"Face{index}"},
            ) from exc
        if distance <= _DISTANCE_EPSILON:
            result.append(f"Face{index}")
    return result


def _fixture_envelope_collisions(
    fixture_object: Any,
    fixture_shape: Any,
    floor_point: Any,
    start_distance: float,
    end_distance: float,
    diameter: float,
    component: str,
    threshold: float,
    workpiece_name: str,
    floor_index: int,
    tool_axis: tuple[float, float, float],
    taper_angle: float = 0.0,
) -> list[dict[str, Any]]:
    if end_distance <= start_distance:
        return []
    try:
        import Part  # type: ignore[import-not-found]

        direction = type(floor_point)(*tool_axis)
        base = floor_point + direction * start_distance
        axial_length = end_distance - start_distance
        start_radius = _tool_radius_at_distance(
            diameter,
            taper_angle,
            start_distance,
        )
        end_radius = _tool_radius_at_distance(
            diameter,
            taper_angle,
            end_distance,
        )
        if taper_angle:
            envelope = Part.makeCone(
                start_radius,
                end_radius,
                axial_length,
                base,
                direction,
            )
        else:
            envelope = Part.makeCylinder(
                start_radius,
                axial_length,
                base,
                direction,
            )
        common_volume = float(fixture_shape.common(envelope).Volume)
    except Exception as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Unable to evaluate {component} envelope against "
            f"fixture {fixture_object.Name!r}: {exc}",
            data={
                "object_name": workpiece_name,
                "related_object_name": fixture_object.Name,
                "sub_element": f"Face{floor_index}",
            },
        ) from exc
    if not math.isfinite(common_volume) or common_volume < 0:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{component.capitalize()} envelope collision volume is invalid",
            data={
                "object_name": workpiece_name,
                "related_object_name": fixture_object.Name,
                "common_volume": common_volume,
            },
        )
    if common_volume <= threshold:
        return []
    return [
        {
            "code": f"TOOL_{component.upper()}_COLLISION",
            "object_name": workpiece_name,
            "sub_elements": [f"Face{floor_index}"],
            "related_object_name": fixture_object.Name,
            "related_sub_elements": _intersecting_envelope_faces(
                fixture_shape,
                envelope,
            ),
            "measured": common_volume,
            "threshold": threshold,
            "unit": "mm^3",
            "component": component,
            "component_diameter": diameter,
            "component_diameter_min": start_radius * 2.0,
            "component_diameter_max": end_radius * 2.0,
            "component_taper_angle": taper_angle,
            "envelope_distance_min": start_distance,
            "envelope_distance_max": end_distance,
            "envelope_z_min": float(base.z)
            - start_radius
            * math.sqrt(max(0.0, 1.0 - tool_axis[2] ** 2)),
            "envelope_z_max": float(
                (base + direction * axial_length).z
            )
            + end_radius * math.sqrt(max(0.0, 1.0 - tool_axis[2] ** 2)),
            "tool_axis": list(tool_axis),
            "message": (
                f"{component.capitalize()} envelope for {workpiece_name!r} "
                f"collides with fixture {fixture_object.Name!r} by "
                f"{common_volume:g} mm^3."
            ),
        }
    ]


def _cnc_fixture_violations(
    shapes: list[tuple[Any, Any]],
    fixtures: list[tuple[Any, Any]],
    cutter_diameter: float,
    holder_diameter: float,
    tool_stickout: float,
    threshold: float,
    tool_axis: tuple[float, float, float],
    taper_angle: float,
) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    access_plane_z = max(
        *(float(shape.BoundBox.ZMax) for _obj, shape in shapes),
        *(float(shape.BoundBox.ZMax) for _obj, shape in fixtures),
    )
    for obj, shape in shapes:
        for floor_index, _face, floor_point, _depth in _cnc_internal_floors(shape):
            floor_z = float(floor_point.z)
            access_distance = (access_plane_z - floor_z) / tool_axis[2]
            cutter_end = min(tool_stickout, access_distance)
            holder_start = tool_stickout
            for fixture, fixture_shape in fixtures:
                violations.extend(
                    _fixture_envelope_collisions(
                        fixture,
                        fixture_shape,
                        floor_point,
                        0.0,
                        cutter_end,
                        cutter_diameter,
                        "cutter",
                        threshold,
                        obj.Name,
                        floor_index,
                        tool_axis,
                        taper_angle,
                    )
                )
                violations.extend(
                    _fixture_envelope_collisions(
                        fixture,
                        fixture_shape,
                        floor_point,
                        holder_start,
                        access_distance,
                        holder_diameter,
                        "holder",
                        threshold,
                        obj.Name,
                        floor_index,
                        tool_axis,
                        0.0,
                    )
                )
    return violations


def _lateral_tool_envelope(
    floor_point: Any,
    start: tuple[float, float],
    end: tuple[float, float],
    start_distance: float,
    end_distance: float,
    diameter: float,
    tool_axis: tuple[float, float, float],
    taper_angle: float = 0.0,
) -> Any:
    """Build a private exact capsule sweep for one straight path segment."""
    if end_distance <= start_distance:
        raise ValueError("Envelope axial length must be positive")
    start_center = _toolpath_plane_point(floor_point, start, tool_axis)
    end_center = _toolpath_plane_point(floor_point, end, tool_axis)
    path = end_center - start_center
    path_length = float(path.Length)
    if path_length <= _DISTANCE_EPSILON:
        raise ValueError("Path segment length must be positive")
    try:
        import Part  # type: ignore[import-not-found]

        start_radius = _tool_radius_at_distance(
            diameter,
            taper_angle,
            start_distance,
        )
        end_radius = _tool_radius_at_distance(
            diameter,
            taper_angle,
            end_distance,
        )
        axial_length = end_distance - start_distance
        axis = type(floor_point)(*tool_axis)
        start_base = start_center + axis * start_distance
        end_base = end_center + axis * start_distance
        if taper_angle:
            start_cap = Part.makeCone(
                start_radius,
                end_radius,
                axial_length,
                start_base,
                axis,
            )
            end_cap = Part.makeCone(
                start_radius,
                end_radius,
                axial_length,
                end_base,
                axis,
            )
            path_unit = path / path_length
            side = type(floor_point)(
                path_unit.y * axis.z - path_unit.z * axis.y,
                path_unit.z * axis.x - path_unit.x * axis.z,
                path_unit.x * axis.y - path_unit.y * axis.x,
            )
            side_length = float(side.Length)
            if side_length <= _DISTANCE_EPSILON:
                raise ValueError("Path direction and tool axis must be distinct")
            side /= side_length
            lower_end_center = end_center + axis * start_distance
            upper_start_center = start_center + axis * end_distance
            upper_end_center = end_center + axis * end_distance
            lower_offset = side * start_radius
            upper_offset = side * end_radius
            center_prism = Part.makeLoft(
                [
                    Part.makePolygon(
                        [
                            start_base + lower_offset,
                            lower_end_center + lower_offset,
                            lower_end_center - lower_offset,
                            start_base - lower_offset,
                            start_base + lower_offset,
                        ]
                    ),
                    Part.makePolygon(
                        [
                            upper_start_center + upper_offset,
                            upper_end_center + upper_offset,
                            upper_end_center - upper_offset,
                            upper_start_center - upper_offset,
                            upper_start_center + upper_offset,
                        ]
                    ),
                ],
                True,
                True,
            )
        else:
            start_cap = Part.makeCylinder(
                start_radius,
                axial_length,
                start_base,
                axis,
            )
            end_cap = Part.makeCylinder(
                start_radius,
                axial_length,
                end_base,
                axis,
            )
            if _is_global_z_axis(tool_axis):
                center_prism = Part.makeBox(
                    path_length,
                    diameter,
                    axial_length,
                    type(floor_point)(
                        start_base.x,
                        start_base.y - start_radius,
                        start_base.z,
                    ),
                )
                center_prism.rotate(
                    start_base,
                    axis,
                    math.degrees(
                        math.atan2(end[1] - start[1], end[0] - start[0])
                    ),
                )
            else:
                path_unit = path / path_length
                side = type(floor_point)(
                    path_unit.y * axis.z - path_unit.z * axis.y,
                    path_unit.z * axis.x - path_unit.x * axis.z,
                    path_unit.x * axis.y - path_unit.y * axis.x,
                )
                side_length = float(side.Length)
                if side_length <= _DISTANCE_EPSILON:
                    raise ValueError("Path direction and tool axis must be distinct")
                side /= side_length
                offset = side * start_radius
                profile = Part.Face(
                    Part.makePolygon(
                        [
                            start_base + offset,
                            end_base + offset,
                            end_base - offset,
                            start_base - offset,
                            start_base + offset,
                        ]
                    )
                )
                center_prism = profile.extrude(axis * axial_length)
        return center_prism.fuse(start_cap).fuse(end_cap)
    except Exception as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Unable to construct lateral tool envelope: {exc}",
        ) from exc


def _lateral_envelope_collisions(
    workpiece: Any,
    floor_index: int,
    floor_point: Any,
    path: list[tuple[float, float]],
    collision_shapes: list[tuple[Any, Any]],
    start_distance: float,
    end_distance: float,
    diameter: float,
    component: str,
    threshold: float,
    tool_axis: tuple[float, float, float],
    taper_angle: float = 0.0,
) -> list[dict[str, Any]]:
    if end_distance <= start_distance:
        return []
    violations: list[dict[str, Any]] = []
    for segment_index in range(1, len(path)):
        start = path[segment_index - 1]
        end = path[segment_index]
        envelope = _lateral_tool_envelope(
            floor_point,
            start,
            end,
            start_distance,
            end_distance,
            diameter,
            tool_axis,
            taper_angle,
        )
        for collision_object, collision_shape in collision_shapes:
            try:
                common_volume = float(collision_shape.common(envelope).Volume)
            except Exception as exc:
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    "Unable to evaluate lateral tool envelope against "
                    f"{collision_object.Name!r}: {exc}",
                    data={
                        "object_name": workpiece.Name,
                        "collision_object_name": collision_object.Name,
                        "sub_element": f"Face{floor_index}",
                    },
                ) from exc
            if not math.isfinite(common_volume) or common_volume < 0:
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"{component.capitalize()} lateral collision volume is invalid",
                    data={
                        "object_name": workpiece.Name,
                        "collision_object_name": collision_object.Name,
                        "common_volume": common_volume,
                    },
                )
            if common_volume <= threshold:
                continue
            start_plane = _toolpath_plane_point(floor_point, start, tool_axis)
            end_plane = _toolpath_plane_point(floor_point, end, tool_axis)
            violations.append(
                {
                    "code": f"TOOLPATH_{component.upper()}_COLLISION",
                    "object_name": workpiece.Name,
                    "sub_elements": [f"Face{floor_index}"],
                    "collision_object_name": collision_object.Name,
                    "collision_sub_elements": _intersecting_envelope_faces(
                        collision_shape,
                        envelope,
                    ),
                    "measured": common_volume,
                    "threshold": threshold,
                    "unit": "mm^3",
                    "component": component,
                    "component_diameter": diameter,
                    "component_diameter_min": _tool_radius_at_distance(
                        diameter,
                        taper_angle,
                        start_distance,
                    )
                    * 2.0,
                    "component_diameter_max": _tool_radius_at_distance(
                        diameter,
                        taper_angle,
                        end_distance,
                    )
                    * 2.0,
                    "component_taper_angle": taper_angle,
                    "path_segment": segment_index,
                    "path_points": [[start[0], start[1]], [end[0], end[1]]],
                    "envelope_distance_min": start_distance,
                    "envelope_distance_max": end_distance,
                    "envelope_z_min": min(
                        float(start_plane.z),
                        float(end_plane.z),
                    )
                    + start_distance * tool_axis[2]
                    - _tool_radius_at_distance(
                        diameter,
                        taper_angle,
                        start_distance,
                    )
                    * math.sqrt(max(0.0, 1.0 - tool_axis[2] ** 2)),
                    "envelope_z_max": max(
                        float(start_plane.z),
                        float(end_plane.z),
                    )
                    + end_distance * tool_axis[2]
                    + _tool_radius_at_distance(
                        diameter,
                        taper_angle,
                        end_distance,
                    )
                    * math.sqrt(max(0.0, 1.0 - tool_axis[2] ** 2)),
                    "tool_axis": list(tool_axis),
                    "message": (
                        f"{component.capitalize()} lateral envelope segment "
                        f"{segment_index} for {workpiece.Name!r} collides with "
                        f"{collision_object.Name!r} by {common_volume:g} mm^3."
                    ),
                }
            )
    return violations


def _cnc_lateral_violations(
    shapes: list[tuple[Any, Any]],
    fixtures: list[tuple[Any, Any]],
    path: list[tuple[float, float]],
    cutter_diameter: float,
    holder_diameter: float,
    tool_stickout: float,
    threshold: float,
    tool_axis: tuple[float, float, float],
    taper_angle: float,
) -> list[dict[str, Any]]:
    collision_shapes = [*shapes, *fixtures]
    access_plane_z = max(
        float(shape.BoundBox.ZMax) for _obj, shape in collision_shapes
    )
    violations: list[dict[str, Any]] = []
    for obj, shape in shapes:
        for floor_index, _face, floor_point, _depth in _cnc_internal_floors(shape):
            floor_z = float(floor_point.z)
            access_distance = (access_plane_z - floor_z) / tool_axis[2]
            cutter_end = min(tool_stickout, access_distance)
            holder_start = tool_stickout
            violations.extend(
                _lateral_envelope_collisions(
                    obj,
                    floor_index,
                    floor_point,
                    path,
                    collision_shapes,
                    0.0,
                    cutter_end,
                    cutter_diameter,
                    "cutter",
                    threshold,
                    tool_axis,
                    taper_angle,
                )
            )
            violations.extend(
                _lateral_envelope_collisions(
                    obj,
                    floor_index,
                    floor_point,
                    path,
                    collision_shapes,
                    holder_start,
                    access_distance,
                    holder_diameter,
                    "holder",
                    threshold,
                    tool_axis,
                    0.0,
                )
            )
    return violations


def _cnc_violations(
    shapes: list[tuple[Any, Any]],
    minimum: float,
    maximum_reach: float,
    tool_axis: tuple[float, float, float],
) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    for obj, shape in shapes:
        violations.extend(_cnc_sharp_corner_violations(obj.Name, shape, minimum))
        violations.extend(_cnc_fillet_corner_violations(obj.Name, shape, minimum))
        violations.extend(
            _cnc_reach_violations(obj.Name, shape, maximum_reach, tool_axis),
        )
    return violations


def _stock_margins(shape: Any, stock_shape: Any) -> dict[str, float]:
    shape_box = shape.BoundBox
    stock_box = stock_shape.BoundBox
    return {
        "-x": float(shape_box.XMin) - float(stock_box.XMin),
        "+x": float(stock_box.XMax) - float(shape_box.XMax),
        "-y": float(shape_box.YMin) - float(stock_box.YMin),
        "+y": float(stock_box.YMax) - float(shape_box.YMax),
        "-z": float(shape_box.ZMin) - float(stock_box.ZMin),
        "+z": float(stock_box.ZMax) - float(shape_box.ZMax),
    }


def _cnc_stock_violations(
    shapes: list[tuple[Any, Any]],
    stock_object: Any,
    stock_shape: Any,
    allowance: float,
    threshold: float,
) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    for obj, shape in shapes:
        try:
            outside_volume = float(shape.cut(stock_shape).Volume)
        except Exception as exc:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Stock containment check failed for {obj.Name!r}: {exc}",
                data={
                    "object_name": obj.Name,
                    "stock_object_name": stock_object.Name,
                },
            ) from exc
        if not math.isfinite(outside_volume) or outside_volume < 0:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Stock containment volume for {obj.Name!r} is invalid",
                data={
                    "object_name": obj.Name,
                    "stock_object_name": stock_object.Name,
                    "outside_volume": outside_volume,
                },
            )
        if outside_volume > threshold:
            violations.append(
                {
                    "code": "STOCK_CONTAINS_PART",
                    "object_name": obj.Name,
                    "sub_elements": [],
                    "related_object_name": stock_object.Name,
                    "measured": outside_volume,
                    "threshold": threshold,
                    "unit": "mm^3",
                    "message": (
                        f"{outside_volume:g} mm^3 of {obj.Name!r} lies outside "
                        f"stock object {stock_object.Name!r}."
                    ),
                }
            )
        margins = _stock_margins(shape, stock_shape)
        minimum_side = min(margins, key=margins.get)
        minimum_margin = margins[minimum_side]
        if minimum_margin < allowance:
            violations.append(
                {
                    "code": "MIN_STOCK_ALLOWANCE",
                    "object_name": obj.Name,
                    "sub_elements": [],
                    "related_object_name": stock_object.Name,
                    "measured": minimum_margin,
                    "threshold": allowance,
                    "unit": "mm",
                    "minimum_side": minimum_side,
                    "margins": margins,
                    "message": (
                        f"Axis-aligned stock margin on side {minimum_side} is "
                        f"{minimum_margin:g} mm, below the {allowance:g} mm "
                        f"minimum around {obj.Name!r}."
                    ),
                }
            )
    return violations


def _cnc_scope_limitations(
    shapes: list[tuple[Any, Any]],
) -> list[dict[str, Any]]:
    limitations: list[dict[str, Any]] = []
    supported = {_PLANAR_FACE_TYPE, _CYLINDER_FACE_TYPE}
    for obj, shape in shapes:
        unsupported_count = sum(
            getattr(getattr(face, "Surface", None), "TypeId", None) not in supported
            for face in shape.Faces
        )
        if unsupported_count:
            limitations.append(
                {
                    "code": "CNC_FACE_NOT_EVALUATED",
                    "object_name": obj.Name,
                    "face_count": unsupported_count,
                    "message": (
                        f"{unsupported_count} non-planar, non-cylindrical face(s) "
                        f"on {obj.Name!r} are outside the initial CNC DFM rule scope."
                    ),
                }
            )
        for index, face, _radius in _cylinder_faces(shape):
            parameter_range = face.ParameterRange
            angular_span = abs(
                float(parameter_range[1]) - float(parameter_range[0])
            )
            if angular_span >= _FULL_CIRCLE_RADIANS - _PROPERTY_TOLERANCE:
                continue
            axis = getattr(face.Surface, "Axis", None)
            if axis is None:
                limitations.append(
                    {
                        "code": "CNC_CORNER_AXIS_NOT_AVAILABLE",
                        "object_name": obj.Name,
                        "sub_element": f"Face{index}",
                        "message": (
                            f"Partial cylindrical face Face{index} on {obj.Name!r} "
                            "does not expose an axis for Z-access classification."
                        ),
                    }
                )
            elif not _axis_is_vertical(axis):
                limitations.append(
                    {
                        "code": "CNC_CORNER_AXIS_NOT_EVALUATED",
                        "object_name": obj.Name,
                        "sub_element": f"Face{index}",
                        "message": (
                            f"Partial cylindrical face Face{index} on {obj.Name!r} "
                            "is not parallel to the supported global Z tool axis."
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


def _vendor_profile_violations(
    profile: dict[str, Any] | None,
    process: str,
    shapes: list[tuple[Any, Any]],
) -> list[dict[str, Any]]:
    if profile is None:
        return []
    rules = profile.get("rules")
    if not isinstance(rules, dict):
        return []
    violations: list[dict[str, Any]] = []
    name = str(profile["name"]).upper()
    for obj, shape in shapes:
        box = getattr(shape, "BoundBox", None)
        if box is not None:
            dimensions = sorted(
                (
                    float(getattr(box, "XLength", 0.0)),
                    float(getattr(box, "YLength", 0.0)),
                    float(getattr(box, "ZLength", 0.0)),
                )
            )
            min_feature = rules.get("min_feature_size_mm")
            if isinstance(min_feature, (int, float)) and dimensions[0] > 0:
                threshold = float(min_feature)
                if dimensions[0] < threshold:
                    violations.append(
                        {
                            "code": f"{name}_MIN_FEATURE_SIZE",
                            "object_name": obj.Name,
                            "sub_elements": ["Edge1"],
                            "measured": dimensions[0],
                            "threshold": threshold,
                            "unit": "mm",
                            "vendor_profile": profile["name"],
                            "message": (
                                f"{profile['display_name']} requires features at least "
                                f"{threshold:g} mm; measured {dimensions[0]:g} mm."
                            ),
                        }
                    )
            if process == "sheet_metal":
                min_flange = rules.get("min_flange_length_mm")
                if isinstance(min_flange, (int, float)):
                    threshold = float(min_flange)
                    flange_length = dimensions[-1] if dimensions[-1] < 100 else dimensions[0]
                    if flange_length < threshold:
                        violations.append(
                            {
                                "code": f"{name}_MIN_FLANGE_LENGTH",
                                "object_name": obj.Name,
                                "sub_elements": ["Face1", "Edge1"],
                                "measured": flange_length,
                                "threshold": threshold,
                                "unit": "mm",
                                "vendor_profile": profile["name"],
                                "message": (
                                    f"{profile['display_name']} requires flange length "
                                    f"at least {threshold:g} mm; measured "
                                    f"{flange_length:g} mm."
                                ),
                            }
                        )
        if rules.get("closed_contour_required") is True:
            is_closed = bool(getattr(shape, "isClosed", lambda: True)())
            if not is_closed:
                violations.append(
                    {
                        "code": f"{name}_OPEN_CONTOUR",
                        "object_name": obj.Name,
                        "sub_elements": ["Edge1"],
                        "measured": 0,
                        "threshold": 1,
                        "unit": "closed_edges",
                        "vendor_profile": profile["name"],
                        "message": f"{profile['display_name']} requires closed 2D contours.",
                    }
                )
    return violations


def _round_violation_numbers(value: Any, *, digits: int = 4) -> Any:
    if isinstance(value, float):
        return round(value, digits)
    if isinstance(value, list):
        return [_round_violation_numbers(item, digits=digits) for item in value]
    if isinstance(value, dict):
        return {
            key: _round_violation_numbers(item, digits=digits)
            for key, item in value.items()
        }
    return value


def compact_dfm_violations(
    violations: list[dict[str, Any]],
    *,
    max_examples: int = 3,
) -> list[dict[str, Any]]:
    """Group DFM violations by (code, severity) with count and top examples."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in violations:
        if not isinstance(item, dict):
            continue
        key = (str(item.get("code") or "UNKNOWN"), str(item.get("severity") or "error"))
        groups.setdefault(key, []).append(item)
    grouped: list[dict[str, Any]] = []
    for (code, severity) in sorted(groups):
        items = groups[(code, severity)]
        grouped.append(
            {
                "code": code,
                "severity": severity,
                "count": len(items),
                "object_names": sorted(
                    {str(v["object_name"]) for v in items if v.get("object_name")}
                ),
                "examples": [
                    _round_violation_numbers(v) for v in items[:max_examples]
                ],
            }
        )
    return grouped


def audit_dfm(
    gui: Any | None,
    document: Any,
    state_revision: int,
    params: dict[str, Any],
) -> dict[str, Any]:
    """Audit native manufacturing geometry without mutating the FreeCAD document."""
    compact = params.get("compact", False)
    if not isinstance(compact, bool):
        raise WalterRpcError("INVALID_REQUEST", "compact must be a boolean")
    process = params.get("process", "fdm")
    if process not in {"fdm", "sheet_metal", "cnc", "injection_molding"}:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "process must be 'fdm', 'sheet_metal', 'cnc', or 'injection_molding'",
            data={"process": process},
        )
    resolved_profile = vendor_profile(params.get("vendor_profile"))
    if resolved_profile is not None:
        supported = resolved_profile.get("supported_processes", [])
        if process not in supported:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"vendor_profile={resolved_profile['name']!r} does not support process={process!r}",
                data={
                    "vendor_profile": resolved_profile["name"],
                    "supported_processes": supported,
                },
            )
    highlight = params.get("highlight", False)
    if not isinstance(highlight, bool):
        raise WalterRpcError("INVALID_REQUEST", "highlight must be a boolean")
    if highlight and gui is None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "highlight=true requires a running FreeCAD GUI",
        )
    fixture_names = _optional_object_names(params, "fixture_object_names")
    stock_object_name = _optional_object_name(params, "stock_object_name")
    lateral_toolpath = _optional_lateral_toolpath(params)
    if "tool_axis" in params and process != "cnc":
        raise WalterRpcError(
            "INVALID_REQUEST",
            "tool_axis is only supported for process='cnc'",
        )
    tool_axis = _tool_axis(params)
    envelope_parameters = {
        name
        for name in (
            "tool_diameter",
            "holder_diameter",
            "tool_stickout",
            "tool_taper_angle",
        )
        if name in params
    }
    if fixture_names and process != "cnc":
        raise WalterRpcError(
            "INVALID_REQUEST",
            "fixture_object_names is only supported for process='cnc'",
        )
    stock_allowance_present = "stock_allowance" in params
    if stock_object_name is None and stock_allowance_present:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "stock_object_name is required when stock_allowance is provided",
        )
    if stock_object_name is not None and not stock_allowance_present:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "stock_allowance is required when stock_object_name is provided",
        )
    if stock_object_name is not None and process != "cnc":
        raise WalterRpcError(
            "INVALID_REQUEST",
            "stock_object_name is only supported for process='cnc'",
        )
    if (envelope_parameters or lateral_toolpath) and process != "cnc":
        raise WalterRpcError(
            "INVALID_REQUEST",
            "CNC envelope parameters require process='cnc'",
        )
    if envelope_parameters and not fixture_names and not lateral_toolpath:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "fixture_object_names or lateral_toolpath_points is required "
            "for CNC envelope checks",
        )
    object_names = params.get("object_names")
    stock_allowance = 0.0
    if stock_object_name is not None:
        stock_allowance = _finite_number(
            params,
            "stock_allowance",
            0.0,
            allow_zero=True,
        )
    taper_angle = 0.0
    if fixture_names or lateral_toolpath:
        tool_diameter = _required_positive_number(params, "tool_diameter")
        holder_diameter = _required_positive_number(params, "holder_diameter")
        tool_stickout = _required_positive_number(params, "tool_stickout")
        taper_angle = _tool_taper_angle(params)
    elif "tool_taper_angle" in params:
        _tool_taper_angle(params)
    if fixture_names:
        overlap = sorted(set(object_names or []).intersection(fixture_names))
        if overlap:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "fixture_object_names must be disjoint from object_names",
                data={"duplicate_object_names": overlap},
            )
    if stock_object_name is not None:
        duplicate_names = sorted(
            set(object_names or []).union(fixture_names).intersection(
                {stock_object_name}
            )
        )
        if duplicate_names:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "stock_object_name must be disjoint from object and fixture names",
                data={"duplicate_object_names": duplicate_names},
            )
    interference_threshold = params.get(
        "interference_threshold",
        DEFAULT_INTERFERENCE_THRESHOLD,
    )
    geometry_audit = audit_geometry(
        document,
        state_revision,
        {
            "object_names": [*(object_names or []), *fixture_names],
            "interference_threshold": interference_threshold,
        },
    )
    shapes: list[tuple[Any, Any]] = []
    for name in params["object_names"]:
        obj = document.getObject(name)
        if obj is None:
            raise AssertionError(f"Validated geometry object {name!r} disappeared")
        shapes.append((obj, world_shape_copy(obj)))
    fixtures = []
    for name in fixture_names:
        obj = document.getObject(name)
        if obj is None:
            raise AssertionError(f"Validated fixture object {name!r} disappeared")
        fixtures.append((obj, world_shape_copy(obj)))
    stock_object = None
    stock_shape = None
    stock_geometry_audit = None
    if stock_object_name is not None:
        stock_object = document.getObject(stock_object_name)
        if stock_object is None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Object {stock_object_name!r} was not found",
                data={"object_name": stock_object_name},
            )
        stock_geometry_audit = audit_geometry(
            document,
            state_revision,
            {
                "object_names": [stock_object_name],
                "interference_threshold": interference_threshold,
            },
        )
        stock_shape = world_shape_copy(stock_object)

    violations = _geometry_violations(geometry_audit)
    if stock_geometry_audit is not None:
        violations.extend(_geometry_violations(stock_geometry_audit))
    violations.extend(
        _vendor_profile_violations(resolved_profile, process, shapes)
    )
    if process == "fdm":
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
        for obj, shape in shapes:
            violations.extend(_wall_violations(obj.Name, shape, minimum))
            violations.extend(_overhang_violations(obj.Name, shape, maximum))
        rules = {
            "min_wall_thickness": minimum,
            "max_overhang_angle": maximum,
            "interference_threshold": geometry_audit["interference_threshold"],
        }
        scope_limitations = _scope_limitations(shapes)
    elif process == "injection_molding":
        pull_direction = _pull_direction(params)
        minimum_draft = _finite_number(
            params,
            "min_draft_angle",
            DEFAULT_MIN_DRAFT_ANGLE,
            maximum=90.0,
            allow_zero=True,
        )
        maximum_ratio = _finite_number(
            params,
            "max_wall_thickness_ratio",
            DEFAULT_MAX_WALL_THICKNESS_RATIO,
            allow_zero=True,
        )
        for obj, shape in shapes:
            violations.extend(
                _injection_molding_violations(
                    obj.Name,
                    shape,
                    pull_direction,
                    minimum_draft,
                    maximum_ratio,
                )
            )
        rules = {
            "pull_direction": list(pull_direction),
            "min_draft_angle": minimum_draft,
            "max_wall_thickness_ratio": maximum_ratio,
            "interference_threshold": geometry_audit["interference_threshold"],
        }
        scope_limitations = _scope_limitations(shapes)
    elif process == "sheet_metal":
        minimum_radius_factor = _finite_number(
            params,
            "min_bend_radius_factor",
            DEFAULT_MIN_BEND_RADIUS_FACTOR,
            allow_zero=True,
        )
        minimum_clearance = _finite_number(
            params,
            "min_bend_feature_clearance",
            DEFAULT_MIN_BEND_FEATURE_CLEARANCE,
            allow_zero=True,
        )
        minimum_k_factor = _finite_number(
            params,
            "min_k_factor",
            DEFAULT_MIN_K_FACTOR,
            maximum=1.0,
            allow_zero=True,
        )
        maximum_k_factor = _finite_number(
            params,
            "max_k_factor",
            DEFAULT_MAX_K_FACTOR,
            maximum=1.0,
            allow_zero=True,
        )
        if minimum_k_factor > maximum_k_factor:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "min_k_factor must be less than or equal to max_k_factor",
            )
        sheetmetal_violations, scope_limitations = _sheetmetal_violations(
            shapes,
            minimum_radius_factor,
            minimum_clearance,
            minimum_k_factor,
            maximum_k_factor,
        )
        violations.extend(sheetmetal_violations)
        rules = {
            "min_bend_radius_factor": minimum_radius_factor,
            "min_bend_feature_clearance": minimum_clearance,
            "min_k_factor": minimum_k_factor,
            "max_k_factor": maximum_k_factor,
            "interference_threshold": geometry_audit["interference_threshold"],
        }
    else:
        minimum = _finite_number(
            params,
            "min_internal_corner_radius",
            DEFAULT_MIN_INTERNAL_CORNER_RADIUS,
            allow_zero=True,
        )
        maximum_reach = _finite_number(
            params,
            "max_tool_reach",
            DEFAULT_MAX_TOOL_REACH,
            allow_zero=True,
        )
        violations.extend(
            _cnc_violations(shapes, minimum, maximum_reach, tool_axis),
        )
        rules = {
            "min_internal_corner_radius": minimum,
            "max_tool_reach": maximum_reach,
            "interference_threshold": geometry_audit["interference_threshold"],
        }
        if stock_object is not None and stock_shape is not None:
            violations.extend(
                _cnc_stock_violations(
                    shapes,
                    stock_object,
                    stock_shape,
                    stock_allowance,
                    geometry_audit["interference_threshold"],
                )
            )
            rules["stock_object_name"] = stock_object_name
            rules["stock_allowance"] = stock_allowance
        if "tool_axis" in params or lateral_toolpath:
            rules["tool_axis"] = list(tool_axis)
        if fixture_names:
            violations.extend(
                _cnc_fixture_violations(
                    shapes,
                    fixtures,
                    tool_diameter,
                    holder_diameter,
                    tool_stickout,
                    geometry_audit["interference_threshold"],
                    tool_axis,
                    taper_angle,
                )
            )
            rules.update(
                {
                    "fixture_object_names": fixture_names,
                    "tool_diameter": tool_diameter,
                    "holder_diameter": holder_diameter,
                    "tool_stickout": tool_stickout,
                    "tool_taper_angle": taper_angle,
                }
            )
        if lateral_toolpath:
            violations.extend(
                _cnc_lateral_violations(
                    shapes,
                    fixtures,
                    lateral_toolpath,
                    tool_diameter,
                    holder_diameter,
                    tool_stickout,
                    geometry_audit["interference_threshold"],
                    tool_axis,
                    taper_angle,
                )
            )
            rules.update(
                {
                    "lateral_toolpath_points": [
                        [point[0], point[1]] for point in lateral_toolpath
                    ],
                    "tool_diameter": tool_diameter,
                    "holder_diameter": holder_diameter,
                    "tool_stickout": tool_stickout,
                    "tool_taper_angle": taper_angle,
                }
            )
        scope_limitations = _cnc_scope_limitations(shapes)
    if resolved_profile is not None:
        rules["vendor_profile"] = resolved_profile["name"]
        rules["vendor_rules"] = resolved_profile["rules"]
    violations.sort(key=_violation_sort_key)
    highlighted = (
        highlight_dfm(gui, document, violations)
        if highlight and gui is not None
        else []
    )
    result = {
        "doc_name": document.Name,
        "file_path": sanitize_model_string(getattr(document, "FileName", "") or "") or None,
        "state_revision": state_revision,
        "process": process,
        "vendor_profile": resolved_profile["name"] if resolved_profile is not None else None,
        "rules": rules,
        "geometry": geometry_audit,
        "violations": violations,
        "violation_count": len(violations),
        "scope_limitations": scope_limitations,
        "highlighted": highlighted,
        "valid": geometry_audit["valid_geometry"]
        and (
            stock_geometry_audit is None
            or stock_geometry_audit["valid_geometry"]
        )
        and not geometry_audit["interference"]
        and not violations
        and not scope_limitations,
    }
    if compact:
        grouped = compact_dfm_violations(violations)
        result["violations"] = grouped
        result["compact"] = True
        result["rule_count"] = len(grouped)
    if stock_geometry_audit is not None:
        result["stock"] = {
            "object_name": stock_object_name,
            "allowance": stock_allowance,
            "geometry": stock_geometry_audit,
        }
    return result
