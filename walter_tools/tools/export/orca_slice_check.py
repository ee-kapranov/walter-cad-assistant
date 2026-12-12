"""Run the verified OrcaSlicer bridge from the reusable tool registry."""

from __future__ import annotations

from typing import Any


def run(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    import FreeCAD as App

    from walter_bridge.slicer import slice_for_3d_printing

    result = slice_for_3d_printing(
        App,
        document,
        0,
        params,
    )
    return {
        "print_time_seconds": result.get("print_time_seconds"),
        "filament_grams": result.get("filament_grams"),
        "filament_length_mm": result.get("filament_length_mm"),
        "support_volume_ratio": result.get("support_volume_ratio"),
        "warnings": result.get("warnings", []),
        "gcode_output": result["gcode_output"],
        "verified_3mf": result["verified_3mf"]["output_path"],
    }
