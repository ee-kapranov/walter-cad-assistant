"""Native CAM and FEM capability, setup, execution, and export MCP tools."""

from __future__ import annotations

import base64
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Image
from pydantic import Field

from walter_mcp import server as _srv
from walter_mcp.schemas import (
    FemLoadInput,
    _params,
)
from walter_mcp.server import server
from walter_mcp.tools._helpers import _auto_record_fem_result


@server.tool()
def get_fem_capabilities() -> dict[str, Any]:
    """Report native FEM modules and Gmsh/CalculiX availability without mutation."""
    return _srv.client.call("get_fem_capabilities")



@server.tool()
def get_cam_capabilities() -> dict[str, Any]:
    """Report native CAM/Path workbench capability without mutating FreeCAD."""
    return _srv.client.call("get_cam_capabilities")



@server.tool()
def create_cam_job(
    model_name: Annotated[str, Field(min_length=1)],
    expected_revision: Annotated[int, Field(ge=0)],
    object_name: Annotated[str, Field(min_length=1)] = "CAMJob",
    label: Annotated[str, Field(min_length=1)] = "WALTER CAM Job",
    stock_type: Literal["box", "cylinder"] = "box",
    stock: dict[str, Any] | None = None,
    wcs_origin: Annotated[str, Field(min_length=1)] = "G54",
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create a native CAM job with explicit stock and WCS setup."""
    return _srv.client.call(
        "create_cam_job",
        _params(
            model_name=model_name,
            expected_revision=expected_revision,
            object_name=object_name,
            label=label,
            stock_type=stock_type,
            stock=stock or {},
            wcs_origin=wcs_origin,
            doc_name=doc_name,
        ),
    )



@server.tool()
def add_cam_toolbit(
    job_name: Annotated[str, Field(min_length=1)],
    tool_type: Literal["endmill", "ballnose", "drill", "chamfer"],
    diameter: Annotated[float, Field(gt=0, allow_inf_nan=False)],
    spindle_rpm: Annotated[float, Field(gt=0, allow_inf_nan=False)],
    feed_rate: Annotated[float, Field(gt=0, allow_inf_nan=False)],
    expected_revision: Annotated[int, Field(ge=0)],
    object_name: Annotated[str, Field(min_length=1)] | None = None,
    label: Annotated[str, Field(min_length=1)] | None = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Add a native CAM toolbit/controller to an existing CAM job."""
    return _srv.client.call(
        "add_cam_toolbit",
        _params(
            job_name=job_name,
            tool_type=tool_type,
            diameter=diameter,
            spindle_rpm=spindle_rpm,
            feed_rate=feed_rate,
            expected_revision=expected_revision,
            object_name=object_name,
            label=label,
            doc_name=doc_name,
        ),
    )



@server.tool()
def add_cam_operation(
    job_name: Annotated[str, Field(min_length=1)],
    operation: Literal["Profile", "PocketShape", "Drilling", "Face", "Adaptive"],
    expected_revision: Annotated[int, Field(ge=0)],
    tool_name: Annotated[str, Field(min_length=1)] | None = None,
    object_name: Annotated[str, Field(min_length=1)] | None = None,
    label: Annotated[str, Field(min_length=1)] | None = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Add a native CAM operation after DFM and tool reachability pre-flight."""
    return _srv.client.call(
        "add_cam_operation",
        _params(
            job_name=job_name,
            operation=operation,
            expected_revision=expected_revision,
            tool_name=tool_name,
            object_name=object_name,
            label=label,
            doc_name=doc_name,
        ),
    )



@server.tool()
def inspect_cam_job(
    job_name: Annotated[str, Field(min_length=1)],
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Inspect native CAM job operations and bounded cycle-time/Z-clearance estimates."""
    return _srv.client.call("inspect_cam_job", _params(job_name=job_name, doc_name=doc_name))



@server.tool()
def export_gcode(
    job_name: Annotated[str, Field(min_length=1)],
    post_processor: Literal["grbl", "linuxcnc", "fanuc", "haas", "mach3_mach4"],
    output_path: Annotated[str, Field(min_length=1)],
    expected_revision: Annotated[int, Field(ge=0)],
    stock_bounds: Annotated[
        list[Annotated[float, Field(allow_inf_nan=False)]],
        Field(min_length=6, max_length=6),
    ]
    | None = None,
    safe_z: Annotated[float, Field(allow_inf_nan=False)] = 5.0,
    spindle_rpm: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 12000.0,
    feed_rate: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 600.0,
    overwrite: bool = False,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Post-process and statically validate machine-safe G-code for an existing CAM job."""
    return _srv.client.call(
        "export_gcode",
        "export_robotics_model",
        _params(
            job_name=job_name,
            post_processor=post_processor,
            output_path=output_path,
            expected_revision=expected_revision,
            stock_bounds=stock_bounds,
            safe_z=safe_z,
            spindle_rpm=spindle_rpm,
            feed_rate=feed_rate,
            overwrite=overwrite,
            doc_name=doc_name,
        ),
    )



@server.tool(structured_output=False)
def run_fem_analysis(
    object_name: Annotated[str, Field(min_length=1)],
    fixed_sub_elements: Annotated[
        list[Annotated[str, Field(pattern=r"^(Face|Edge)[1-9][0-9]*$")]],
        Field(min_length=1),
    ],
    expected_revision: Annotated[int, Field(ge=0)],
    object_names: Annotated[list[str] | None, Field(min_length=1)] = None,
    tie_tolerance: Annotated[
        float,
        Field(gt=0, allow_inf_nan=False),
    ] = 0.05,
    analysis_type: Literal["static", "frequency"] = "static",
    loads: list[FemLoadInput] | None = None,
    material_name: Annotated[str, Field(min_length=1)] = "WALTER Steel",
    youngs_modulus_mpa: Annotated[
        float,
        Field(gt=0, allow_inf_nan=False),
    ] = 210_000.0,
    poisson_ratio: Annotated[
        float,
        Field(ge=0, le=0.499999, allow_inf_nan=False),
    ] = 0.3,
    density_kg_m3: Annotated[
        float,
        Field(gt=0, allow_inf_nan=False),
    ] = 7_850.0,
    yield_strength_mpa: Annotated[
        float | None,
        Field(gt=0, allow_inf_nan=False),
    ] = None,
    mesh_size_mm: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 5.0,
    check_convergence: bool = False,
    eigenmodes_count: Annotated[int, Field(ge=1, le=100)] = 3,
    eigenmode_low_hz: Annotated[
        float,
        Field(ge=0, allow_inf_nan=False),
    ] = 0.01,
    eigenmode_high_hz: Annotated[
        float,
        Field(gt=0, allow_inf_nan=False),
    ] = 1_000_000.0,
    timeout_seconds: Annotated[
        float,
        Field(ge=1, le=55, allow_inf_nan=False),
    ] = 45.0,
    capture_heatmap: bool = False,
    analysis_name: str = Field(default="FEMAnalysis", min_length=1),
    doc_name: str | None = None,
) -> list[Any]:
    """Run a bounded native static/modal FEM solve as one undoable transaction."""
    params = _params(
        expected_revision=expected_revision,
        object_name=object_name,
        object_names=object_names,
        tie_tolerance=tie_tolerance,
        fixed_sub_elements=fixed_sub_elements,
        analysis_type=analysis_type,
        loads=loads if loads is not None else [],
        material_name=material_name,
        youngs_modulus_mpa=youngs_modulus_mpa,
        poisson_ratio=poisson_ratio,
        density_kg_m3=density_kg_m3,
        yield_strength_mpa=yield_strength_mpa,
        mesh_size_mm=mesh_size_mm,
        check_convergence=check_convergence,
        eigenmodes_count=eigenmodes_count,
        eigenmode_low_hz=eigenmode_low_hz,
        eigenmode_high_hz=eigenmode_high_hz,
        timeout_seconds=timeout_seconds,
        capture_heatmap=capture_heatmap,
        analysis_name=analysis_name,
        doc_name=doc_name,
    )
    result = _srv.client.call(
        "run_fem_analysis",
        params,
        timeout=min(60.0, timeout_seconds + 5.0),
    )
    heatmap = result.pop("heatmap", None)
    _auto_record_fem_result(
        result,
        fallback_part_ref=", ".join(object_names) if object_names else object_name,
    )
    content: list[Any] = [result]
    if isinstance(heatmap, dict) and "data_base64" in heatmap:
        result["heatmap"] = {
            key: value for key, value in heatmap.items() if key != "data_base64"
        }
        content.append(
            Image(
                data=base64.b64decode(heatmap["data_base64"]),
                format="png",
            )
        )
    elif heatmap is not None:
        result["heatmap"] = heatmap
    return content

