"""Report pairwise native assembly clearances and interferences."""

from __future__ import annotations

from typing import Any


def run(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    from walter_bridge.analysis import audit_geometry, world_shape_copy

    result = audit_geometry(
        document,
        0,
        {
            "object_names": params["object_names"],
            "interference_threshold": params["interference_threshold"],
        },
    )
    pairs = []
    for pair in result["pairs"]:
        first = document.getObject(pair["first"])
        second = document.getObject(pair["second"])
        first_shape = world_shape_copy(first)
        second_shape = world_shape_copy(second)
        distance = float(first_shape.distToShape(second_shape)[0])
        pairs.append(
            {
                "first": pair["first"],
                "second": pair["second"],
                "clearance": distance,
                "common_volume": float(pair["common_volume"]),
                "classification": pair["classification"],
                "interference": bool(pair["interference"]),
            }
        )
    return {
        "pairs": pairs,
        "pair_count": len(pairs),
        "valid_geometry": bool(result["valid_geometry"]),
        "interference": bool(result["interference"]),
    }
