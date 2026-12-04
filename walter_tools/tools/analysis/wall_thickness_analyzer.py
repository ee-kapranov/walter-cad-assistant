"""Analyze minimum planar FDM wall thickness using native geometry."""

from __future__ import annotations

from typing import Any


def run(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    from walter_bridge.dfm import audit_dfm

    result = audit_dfm(
        None,
        document,
        0,
        {
            "process": "fdm",
            "object_names": [params["object_name"]],
            "min_wall_thickness": params["minimum"],
            "max_overhang_angle": 90,
            "interference_threshold": 0.05,
            "highlight": False,
        },
    )
    wall_violations = [
        violation
        for violation in result["violations"]
        if violation["code"] == "MIN_WALL_THICKNESS"
    ]
    return {
        "object_name": params["object_name"],
        "minimum": float(params["minimum"]),
        "violations": wall_violations,
        "violation_count": len(wall_violations),
        "scope_limitations": result["scope_limitations"],
        "valid": bool(result["geometry"]["valid_geometry"]) and not wall_violations,
    }
