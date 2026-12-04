"""Publish a face-normal DXF only after native round-trip verification."""

from __future__ import annotations

from typing import Any


def run(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    import FreeCAD as App

    from walter_bridge.exporter import export_manufacturing

    result = export_manufacturing(
        App,
        document,
        0,
        {
            "format": "dxf",
            "object_names": [params["object_name"]],
            "face_sub_element": params["face_sub_element"],
            "output_path": params["output_path"],
            "overwrite": params.get("overwrite", False),
            "dimensional_tolerance": params.get("dimensional_tolerance", 0.01),
        },
    )
    return {
        "output_path": result["output_path"],
        "byte_size": int(result["byte_size"]),
        "sha256": result["sha256"],
        "verified": bool(result["verified"]),
        "face_sub_element": result["verification"]["face_sub_element"],
    }
