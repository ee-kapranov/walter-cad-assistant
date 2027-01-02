"""Manufacturing, robotics, TechDraw, slicing, and viewport MCP tools."""

from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import uuid4

from mcp.server.mcpserver import Image
from mcp.types import ToolAnnotations
from pydantic import Field

from walter_mcp import server as _srv
from walter_mcp.schemas import (
    ClipPlaneInput,
    SliceZBandInput,
    Vector3Input,
    _params,
)
from walter_mcp.server import server
from walter_mcp.tools._helpers import _auto_record_verification


@server.tool()
def export_robotics_model(
    format: Literal["urdf", "srdf", "mjcf"],
    output_path: str = Field(min_length=1),
    object_names: Annotated[list[str] | None, Field(min_length=1)] = None,
    robot_name: str = "WALTER_Robot",
    joint_axis: Vector3Input | None = None,
    density_g_mm3: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 0.00785,
    overwrite: bool = False,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Export a native assembly as URDF, SRDF, or MJCF robotics XML."""
    return _srv.client.call(
        "export_robotics_model",
        _params(
            doc_name=doc_name,
            format=format,
            output_path=output_path,
            object_names=object_names,
            robot_name=robot_name,
            joint_axis=joint_axis,
            density_g_mm3=density_g_mm3,
            overwrite=overwrite,
        ),
    )



@server.tool()
def export_manufacturing(
    format: Literal["step", "3mf", "stl", "dxf", "glb"],
    object_names: Annotated[list[str], Field(min_length=1)],
    output_path: str = Field(min_length=1),
    face_sub_element: str | None = None,
    mesh_deviation: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 0.05,
    dimensional_tolerance: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 0.01,
    mesh_volume_relative_tolerance: Annotated[
        float,
        Field(ge=0, allow_inf_nan=False),
    ] = 0.01,
    overwrite: bool = False,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Export STEP, 3MF, STL, GLB, or face-normal DXF only after round-trip verification."""
    result = _srv.client.call(
        "export_manufacturing",
        _params(
            doc_name=doc_name,
            format=format,
            object_names=object_names,
            output_path=output_path,
            face_sub_element=face_sub_element,
            mesh_deviation=mesh_deviation,
            dimensional_tolerance=dimensional_tolerance,
            mesh_volume_relative_tolerance=mesh_volume_relative_tolerance,
            overwrite=overwrite,
        ),
    )
    if isinstance(result, dict) and result.get("verified") is True:
        verification = (
            result.get("verification")
            if isinstance(result.get("verification"), dict)
            else {}
        )
        export_metrics: dict[str, Any] = {
            "format": format,
            "output_path": str(result.get("output_path") or output_path),
            "byte_size": result.get("byte_size"),
            "sha256": result.get("sha256"),
            "verified": True,
        }
        for key in ("passed", "max_bbox_delta_mm", "volume_relative_error"):
            if key in verification and verification[key] is not None:
                export_metrics[key] = verification[key]
        _auto_record_verification(
            result,
            check_type="export",
            status="pass",
            summary=(
                f"Verified {format.upper()} export to "
                f"{result.get('output_path') or output_path}."
            ),
            part_ref=", ".join(object_names),
            source="auto:export_manufacturing",
            metrics=export_metrics,
        )
    return result



@server.tool(
    annotations=ToolAnnotations(
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    )
)
def export_semantic_snapshot(
    output_path: str | None = None,
    overwrite: bool = False,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Export a deterministic semantic JSON snapshot without mutating the live document."""
    return _srv.client.call(
        "export_semantic_snapshot",
        _params(
            doc_name=doc_name,
            output_path=output_path,
            overwrite=overwrite,
        ),
    )



@server.tool()
def create_techdraw_page(
    object_names: Annotated[list[str], Field(min_length=1)],
    expected_revision: Annotated[int, Field(ge=0)],
    page_name: Annotated[str, Field(min_length=1)] = "WALTERDrawing",
    page_label: Annotated[str, Field(min_length=1)] = "WALTER Drawing",
    template_path: Annotated[str | None, Field(min_length=1)] = None,
    projection_standard: Literal["first_angle", "third_angle"] = "first_angle",
    scale: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 1.0,
    deadline_ms: Annotated[int, Field(gt=0, le=55000)] = 30000,
    title_block: dict[str, Any] | None = None,
    hole_callouts: list[dict[str, Any]] | None = None,
    centerlines: list[dict[str, Any]] | None = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create a native production-ready three-view TechDraw page."""
    return _srv.client.call(
        "create_techdraw_page",
        _params(
            doc_name=doc_name,
            object_names=object_names,
            expected_revision=expected_revision,
            page_name=page_name,
            page_label=page_label,
            template_path=template_path,
            projection_standard=projection_standard,
            scale=scale,
            deadline_ms=deadline_ms,
            title_block=title_block,
            hole_callouts=hole_callouts,
            centerlines=centerlines,
        ),
    )



@server.tool()
def export_techdraw_pdf(
    output_path: Annotated[str, Field(min_length=1)],
    page_name: Annotated[str, Field(min_length=1)] = "WALTERDrawing",
    preview_path: Annotated[str | None, Field(min_length=1)] = None,
    deadline_ms: Annotated[int, Field(gt=0, le=55000)] = 30000,
    overwrite: bool = False,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Export a recomputed TechDraw page to verified PDF with a PNG preview."""
    return _srv.client.call(
        "export_techdraw_pdf",
        "export_robotics_model",
        _params(
            doc_name=doc_name,
            page_name=page_name,
            output_path=output_path,
            preview_path=preview_path,
            deadline_ms=deadline_ms,
            overwrite=overwrite,
        ),
    )



@server.tool()
def slice_for_3d_printing(
    object_names: Annotated[list[str], Field(min_length=1)],
    output_3mf: Annotated[str, Field(min_length=1)],
    printer_profile: Annotated[str, Field(min_length=1)] = "bambu_p1s",
    filament_profile: Annotated[str | None, Field(min_length=1)] = None,
    process_profile: Annotated[str | None, Field(min_length=1)] = None,
    nozzle_mm: Annotated[float | None, Field(gt=0, le=2.0, allow_inf_nan=False)] = None,
    layer_height_mm: Annotated[float | None, Field(gt=0, le=1.5, allow_inf_nan=False)] = None,
    wall_loops: Annotated[int | None, Field(ge=1, le=20)] = None,
    infill_percent: Annotated[float | None, Field(ge=0, le=100, allow_inf_nan=False)] = None,
    infill_pattern: Annotated[str | None, Field(min_length=1)] = None,
    speed_mm_s: Annotated[float | None, Field(gt=0, le=1000, allow_inf_nan=False)] = None,
    material: Literal["PLA", "PETG", "ABS", "ASA", "TPU", "PA"] | None = None,
    enable_support: bool | None = None,
    export_gcode: bool = False,
    z_bands: Annotated[list[SliceZBandInput], Field(min_length=1, max_length=20)] | None = None,
    gcode_output: Annotated[str | None, Field(min_length=1)] = None,
    orca_slicer_binary: Annotated[str | None, Field(min_length=1)] = None,
    timeout_ms: Annotated[int, Field(gt=0, le=55000)] = 30000,
    overwrite: bool = False,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Slice verified 3MF with OrcaSlicer 2.x and return print-time, filament, and Z-band stats."""
    return _srv.client.call(
        "slice_for_3d_printing",
        _params(
            doc_name=doc_name,
            object_names=object_names,
            output_3mf=output_3mf,
            printer_profile=printer_profile,
            filament_profile=filament_profile,
            process_profile=process_profile,
            nozzle_mm=nozzle_mm,
            layer_height_mm=layer_height_mm,
            wall_loops=wall_loops,
            infill_percent=infill_percent,
            infill_pattern=infill_pattern,
            speed_mm_s=speed_mm_s,
            material=material,
            enable_support=enable_support,
            export_gcode=export_gcode,
            z_bands=[band.model_dump() for band in z_bands] if z_bands is not None else None,
            gcode_output=gcode_output,
            orca_slicer_binary=orca_slicer_binary,
            timeout_ms=timeout_ms,
            overwrite=overwrite,
        ),
    )



def _oscar_handoff_dir() -> Path:
    configured = os.environ.get("WALTER_OSCAR_HANDOFF_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    return (Path.home() / ".cache" / "walter-cad" / "oscar_handoff").resolve()



def _stage_viewport_images_for_oscar(images: list[dict[str, Any]]) -> None:
    batch_dir = _oscar_handoff_dir() / uuid4().hex
    batch_dir.mkdir(parents=True, exist_ok=True)
    for idx, image in enumerate(images):
        encoded = image.get("data_base64")
        if not isinstance(encoded, str) or not encoded:
            continue
        view = str(image.get("view") or f"view_{idx}")
        safe_view = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in view)
        dest = batch_dir / f"{safe_view}.png"
        tmp = dest.with_suffix(".tmp")
        tmp.write_bytes(base64.b64decode(encoded))
        tmp.replace(dest)
        image["output_path"] = str(dest)



@server.tool(structured_output=False)
def capture_viewport(
    doc_name: str | None = None,
    views: list[str] | None = None,
    display_mode: str = "rendered",
    clip_plane: ClipPlaneInput | None = None,
    resolution: list[int] | None = None,
    output_dir: str | None = None,
    overwrite: bool = False,
    frame_object_name: Annotated[str | None, Field(min_length=1)] = None,
    preset: Literal["custom", "qa_ortho", "qa_assembly_section"] = "custom",
    section_axis: Literal["x", "y", "z"] | None = None,
    stage_for_oscar: bool | None = None,
    return_images: bool | None = None,
) -> list[Any]:
    """Capture native FreeCAD views, optionally using QA presets or staging PNGs for O.S.C.A.R."""
    method = "capture_viewport_asset" if output_dir is not None else "capture_viewport"
    effective_stage_for_oscar = (preset != "custom") if stage_for_oscar is None else stage_for_oscar
    effective_views = views if views is not None else (["iso"] if preset == "custom" else None)
    result = _srv.client.call(
        method,
        _params(
            doc_name=doc_name,
            views=effective_views,
            display_mode=display_mode,
            clip_plane=clip_plane,
            resolution=resolution if resolution is not None else [1024, 768],
            output_dir=output_dir,
            overwrite=overwrite if output_dir is not None else None,
            frame_object_name=frame_object_name,
            preset=preset,
            section_axis=section_axis,
        ),
    )
    images = result.pop("images")
    if effective_stage_for_oscar and output_dir is None:
        _stage_viewport_images_for_oscar(images)
    result["images"] = [
        {key: value for key, value in image.items() if key != "data_base64"} for image in images
    ]
    include_images = (
        (not effective_stage_for_oscar and output_dir is None)
        if return_images is None
        else return_images
    )
    content: list[Any] = [result]
    if include_images:
        content.extend(
            Image(data=base64.b64decode(image["data_base64"]), format="png")
            for image in images
            if "data_base64" in image
        )
    return content

