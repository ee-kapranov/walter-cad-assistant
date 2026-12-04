"""Create a native, fully constrained bolt-pattern pocket."""

from __future__ import annotations

from typing import Any


def run(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    from walter_bridge.modeling import execute_modeling

    body_name = params["body_name"]
    sketch_name = params.get("sketch_name", "BoltPatternSketch")
    pocket_name = params.get("pocket_name", "BoltPatternPocket")
    centers = params["centers"]
    diameter = float(params["diameter"])

    sketch_result = execute_modeling(
        "create_sketch",
        {
            "body_name": body_name,
            "object_name": sketch_name,
            "label": "Bolt Pattern Sketch",
            "support_name": "XY_Plane",
        },
        document,
    )
    constraints: list[dict[str, Any]] = []
    geometry: list[dict[str, Any]] = []
    for index, center in enumerate(centers):
        geometry.append(
            {
                "type": "circle",
                "center": [center[0], center[1]],
                "radius": diameter / 2,
            }
        )
        constraints.extend(
            [
                {
                    "type": "distance_x",
                    "geometry": index,
                    "position": 3,
                    "value": center[0],
                    "name": f"CenterX{index + 1}",
                },
                {
                    "type": "distance_y",
                    "geometry": index,
                    "position": 3,
                    "value": center[1],
                    "name": f"CenterY{index + 1}",
                },
                {
                    "type": "diameter",
                    "geometry": index,
                    "value": diameter,
                    "name": f"Diameter{index + 1}",
                },
            ]
        )
    constrained = execute_modeling(
        "add_sketch_geometry_and_constraints",
        {
            "object_name": sketch_name,
            "geometry": geometry,
            "constraints": constraints,
        },
        document,
    )
    pocket = execute_modeling(
        "add_pocket",
        {
            "body_name": body_name,
            "sketch_name": sketch_name,
            "object_name": pocket_name,
            "label": "Bolt Pattern Pocket",
            "length": params["depth"],
        },
        document,
    )
    document.getObject(pocket_name).Reversed = bool(params.get("reversed", True))
    return {
        "sketch_name": sketch_result["object"]["Name"],
        "pocket_name": pocket["object"]["Name"],
        "fully_constrained": bool(constrained["sketch"]["fully_constrained"]),
        "hole_count": len(centers),
    }

