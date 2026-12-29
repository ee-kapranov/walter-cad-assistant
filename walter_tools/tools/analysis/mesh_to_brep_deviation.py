"""Measure native PartDesign Tip deviation from a target mesh."""

from __future__ import annotations

import math
from typing import Any

from walter_bridge.protocol import WalterRpcError


def _closest_ray_hit(
    mesh: Any,
    point: Any,
    direction: Any,
) -> tuple[float, list[float]] | None:
    candidates: list[tuple[float, list[float]]] = []
    for factor in (1.0, -1.0):
        origin = (
            float(point.x) + float(direction.x) * factor * 1e-6,
            float(point.y) + float(direction.y) * factor * 1e-6,
            float(point.z) + float(direction.z) * factor * 1e-6,
        )
        ray_direction = (
            -float(direction.x) * factor,
            -float(direction.y) * factor,
            -float(direction.z) * factor,
        )
        hit_map = mesh.nearestFacetOnRay(
            origin,
            ray_direction,
        )
        for hit in hit_map.values():
            coordinates = [float(hit[0]), float(hit[1]), float(hit[2])]
            distance = math.dist(
                [float(point.x), float(point.y), float(point.z)],
                coordinates,
            )
            candidates.append((distance, coordinates))
    return min(candidates, key=lambda item: item[0]) if candidates else None


def _percentile95(values: list[float]) -> float:
    ordered = sorted(values)
    index = max(0, math.ceil(len(ordered) * 0.95) - 1)
    return ordered[index]


def _resolve_target_mesh(target_obj: Any, app_module: Any) -> tuple[Any, Any]:
    if target_obj.TypeId == "Mesh::Feature":
        return target_obj.Mesh, target_obj.getGlobalPlacement()
    try:
        shape = target_obj.Shape
    except AttributeError:
        shape = None
    if shape is None or shape.isNull():
        raise WalterRpcError(
            "MESH_FAILED",
            f"Object {target_obj.Name!r} must be a Mesh::Feature or have a non-null Shape",
            data={"actual_type": target_obj.TypeId},
        )
    import Mesh

    world_shape = shape.copy()
    try:
        global_placement = target_obj.getGlobalPlacement()
    except AttributeError:
        global_placement = None
    if global_placement is not None:
        world_shape.Placement = global_placement
    mesh = Mesh.Mesh(world_shape.tessellate(0.1))
    return mesh, app_module.Placement()


def run(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    import FreeCAD as App

    body_name = params["body_name"]
    mesh_name = params["mesh_object_name"]
    body = document.getObject(body_name)
    mesh_object = document.getObject(mesh_name)
    if body is None or body.TypeId != "PartDesign::Body":
        raise WalterRpcError(
            "MESH_FAILED",
            f"Object {body_name!r} must be a PartDesign::Body",
        )
    if mesh_object is None:
        raise WalterRpcError(
            "MESH_FAILED",
            f"Object {mesh_name!r} was not found",
            data={"actual_type": None},
        )
    target_mesh, target_placement = _resolve_target_mesh(mesh_object, App)
    tip = body.Tip
    shape = tip.Shape.copy() if tip is not None else body.Shape.copy()
    shape.Placement = body.getGlobalPlacement()
    target_inverse = target_placement.inverse()
    requested_samples = int(params.get("samples_per_face", 25))
    axis_samples = max(2, math.ceil(math.sqrt(requested_samples)))
    deviations: list[float] = []
    max_deviation = -1.0
    worst_point: list[float] | None = None
    sampled_faces = 0
    missed_points = 0
    for face in shape.Faces:
        ranges = face.ParameterRange
        u_min, u_max, v_min, v_max = ranges
        sampled_faces += 1
        for u_index in range(axis_samples):
            u = u_min + (u_max - u_min) * (u_index + 1) / (axis_samples + 1)
            for v_index in range(axis_samples):
                v = v_min + (v_max - v_min) * (v_index + 1) / (
                    axis_samples + 1
                )
                point = face.valueAt(u, v)
                normal = face.normalAt(u, v)
                local_point = target_inverse.multVec(point)
                local_normal = target_inverse.Rotation.multVec(normal)
                hit = _closest_ray_hit(target_mesh, local_point, local_normal)
                if hit is None:
                    missed_points += 1
                    continue
                distance, _local_hit = hit
                deviations.append(distance)
                if worst_point is None or distance > max_deviation:
                    max_deviation = distance
                    worst_point = [
                        float(point.x),
                        float(point.y),
                        float(point.z),
                    ]
    if not deviations:
        raise WalterRpcError(
            "MESH_FAILED",
            "No native mesh ray intersections were found for sampled BRep points",
            data={
                "body_name": body_name,
                "mesh_object_name": mesh_name,
                "missed_sample_count": missed_points,
            },
        )
    maximum = max_deviation
    tolerance = float(params["tolerance_mm"])
    return {
        "body_name": body_name,
        "mesh_object_name": mesh_name,
        "tolerance_mm": tolerance,
        "sample_count": len(deviations),
        "sampled_face_count": sampled_faces,
        "missed_sample_count": missed_points,
        "max_deviation_mm": maximum,
        "p95_deviation_mm": _percentile95(deviations),
        "mean_deviation_mm": sum(deviations) / len(deviations),
        "pass_tolerance": maximum <= tolerance,
        "worst_deviation_coordinates": worst_point,
    }
