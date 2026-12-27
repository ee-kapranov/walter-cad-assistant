"""Compact native mesh cross-section inspection."""

from __future__ import annotations

import math
from typing import Any

from walter_bridge.protocol import WalterRpcError

_NORMALS = {
    "XY": (0.0, 0.0, 1.0),
    "XZ": (0.0, 1.0, 0.0),
    "YZ": (1.0, 0.0, 0.0),
}


def _vector_values(point: Any) -> list[float]:
    return [float(point.x), float(point.y), float(point.z)]


def _bounding_box(points: list[list[float]]) -> dict[str, float]:
    axes = list(zip(*points, strict=False))
    return {
        "x_min": min(axes[0]),
        "y_min": min(axes[1]),
        "z_min": min(axes[2]),
        "x_max": max(axes[0]),
        "y_max": max(axes[1]),
        "z_max": max(axes[2]),
        "x_length": max(axes[0]) - min(axes[0]),
        "y_length": max(axes[1]) - min(axes[1]),
        "z_length": max(axes[2]) - min(axes[2]),
    }


def _key_vertices(points: list[list[float]], limit: int = 12) -> list[list[float]]:
    if len(points) <= limit:
        return points
    return [
        points[min(len(points) - 1, int(index * len(points) / limit))]
        for index in range(limit)
    ]


def _project(point: list[float], orientation: str) -> tuple[float, float]:
    if orientation == "XY":
        return point[0], point[1]
    if orientation == "XZ":
        return point[0], point[2]
    return point[1], point[2]


def _dominant_angles(
    points: list[list[float]],
    orientation: str,
) -> list[dict[str, Any]]:
    counts: dict[int, int] = {}
    for first, second in zip(points, points[1:], strict=False):
        x1, y1 = _project(first, orientation)
        x2, y2 = _project(second, orientation)
        if math.hypot(x2 - x1, y2 - y1) <= 1e-9:
            continue
        angle = math.degrees(math.atan2(y2 - y1, x2 - x1)) % 180.0
        bucket = int(round(angle)) % 180
        counts[bucket] = counts.get(bucket, 0) + 1
    return [
        {"angle_degrees": float(angle), "segment_count": count}
        for angle, count in sorted(
            counts.items(),
            key=lambda item: (-item[1], item[0]),
        )[:4]
    ]


def _circle_candidate(
    points: list[list[float]],
    orientation: str,
    section_span: float,
) -> dict[str, Any] | None:
    if len(points) < 8:
        return None
    projected = [_project(point, orientation) for point in points[:-1]]
    if not projected:
        return None
    center2d = (
        sum(point[0] for point in projected) / len(projected),
        sum(point[1] for point in projected) / len(projected),
    )
    radii = [
        math.hypot(point[0] - center2d[0], point[1] - center2d[1])
        for point in projected
    ]
    mean_radius = sum(radii) / len(radii)
    if mean_radius <= 1e-9:
        return None
    variation = math.sqrt(
        sum((radius - mean_radius) ** 2 for radius in radii) / len(radii)
    ) / mean_radius
    diameter = mean_radius * 2.0
    if variation > 0.08 or diameter >= section_span:
        return None
    if orientation == "XY":
        center = [center2d[0], center2d[1], points[0][2]]
    elif orientation == "XZ":
        center = [center2d[0], points[0][1], center2d[1]]
    else:
        center = [points[0][0], center2d[0], center2d[1]]
    return {
        "center": center,
        "diameter_mm": diameter,
        "radial_fit_error_ratio": variation,
    }


def _resolve_mesh(obj: Any, app_module: Any) -> tuple[Any, Any]:
    if obj.TypeId == "Mesh::Feature":
        return obj.Mesh, obj.Placement
    try:
        shape = obj.Shape
    except AttributeError:
        shape = None
    if shape is None or shape.isNull():
        raise WalterRpcError(
            "MESH_FAILED",
            f"Object {obj.Name!r} must be a Mesh::Feature or have a non-null Shape",
            data={"object_name": obj.Name, "actual_type": obj.TypeId},
        )
    import Mesh

    world_shape = shape.copy()
    try:
        global_placement = obj.getGlobalPlacement()
    except AttributeError:
        global_placement = None
    if global_placement is not None:
        world_shape.Placement = global_placement
    mesh = Mesh.Mesh(world_shape.tessellate(0.1))
    return mesh, app_module.Placement()


def run(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    import FreeCAD as App

    object_name = params["object_name"]
    obj = document.getObject(object_name)
    if obj is None:
        raise WalterRpcError(
            "MESH_FAILED",
            f"Object {object_name!r} was not found",
            data={"object_name": object_name, "actual_type": None},
        )
    mesh, placement = _resolve_mesh(obj, App)
    inverse = placement.inverse()
    plane_requests = []
    for request in params["planes"]:
        normal = _NORMALS[request["plane"]]
        offset = float(request["offset_mm"])
        world_point = App.Vector(
            normal[0] * offset,
            normal[1] * offset,
            normal[2] * offset,
        )
        world_normal = App.Vector(*normal)
        local_point = inverse.multVec(world_point)
        local_normal = inverse.Rotation.multVec(world_normal)
        plane_requests.append(
            ((float(local_point.x), float(local_point.y), float(local_point.z)),
             (float(local_normal.x), float(local_normal.y), float(local_normal.z)))
        )
    raw_sections = mesh.crossSections(plane_requests)
    sections = []
    for request, raw_loops in zip(params["planes"], raw_sections, strict=True):
        orientation = request["plane"]
        world_loops = [
            [
                _vector_values(placement.multVec(point))
                for point in loop
            ]
            for loop in raw_loops
            if len(loop) >= 2
        ]
        spans = []
        for points in world_loops:
            box = _bounding_box(points)
            spans.extend((box["x_length"], box["y_length"], box["z_length"]))
        section_span = max(spans, default=0.0)
        compact_loops = []
        circles = []
        for loop_index, points in enumerate(world_loops[:32]):
            box = _bounding_box(points)
            compact_loops.append(
                {
                    "loop_index": loop_index,
                    "point_count": len(points),
                    "closed": math.dist(points[0], points[-1]) <= 1e-7,
                    "bounding_box_mm": box,
                    "key_vertices": _key_vertices(points),
                    "dominant_angles": _dominant_angles(points, orientation),
                }
            )
            circle = _circle_candidate(points, orientation, section_span)
            if circle is not None:
                circles.append({"loop_index": loop_index, **circle})
        sections.append(
            {
                "plane": orientation,
                "offset_mm": float(request["offset_mm"]),
                "loop_count": len(world_loops),
                "loops": compact_loops,
                "detected_circular_holes": circles,
                "truncated_loop_count": max(0, len(world_loops) - 32),
            }
        )
    return {
        "object_name": object_name,
        "facet_count": int(mesh.CountFacets),
        "section_count": len(sections),
        "sections": sections,
    }
