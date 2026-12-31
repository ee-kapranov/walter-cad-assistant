"""Native PartDesign, Sketcher, VarSet, and tree-hygiene MCP tools."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from walter_mcp import server as _srv
from walter_mcp.schemas import (
    ConstraintInput,
    GeometryInput,
    ObjectPropertyReference,
    ParameterInput,
    Vector3Input,
    _params,
)
from walter_mcp.server import server


@server.tool()
def create_box(
    expected_revision: Annotated[int, Field(ge=0)],
    length: Annotated[float, Field(gt=0)] = 10.0,
    width: Annotated[float, Field(gt=0)] = 10.0,
    height: Annotated[float, Field(gt=0)] = 10.0,
    body_name: str = "Body",
    object_name: str = "Box",
    label: str = "WALTER Box",
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create one native PartDesign AdditiveBox inside a Body as one undoable transaction."""
    return _srv.client.call(
        "create_box",
        _params(
            expected_revision=expected_revision,
            length=length,
            width=width,
            height=height,
            body_name=body_name,
            object_name=object_name,
            label=label,
            doc_name=doc_name,
        ),
    )



@server.tool()
def resize_box(
    object_name: str,
    expected_revision: Annotated[int, Field(ge=0)],
    length: Annotated[float | None, Field(gt=0)] = None,
    width: Annotated[float | None, Field(gt=0)] = None,
    height: Annotated[float | None, Field(gt=0)] = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Resize one native PartDesign AdditiveBox in a guarded atomic transaction."""
    return _srv.client.call(
        "resize_box",
        _params(
            expected_revision=expected_revision,
            length=length,
            width=width,
            height=height,
            object_name=object_name,
            doc_name=doc_name,
        ),
    )



@server.tool()
def create_body(
    expected_revision: Annotated[int, Field(ge=0)],
    body_name: str = "Body",
    label: str = "WALTER Body",
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create or resolve one native PartDesign Body without creating dumb geometry."""
    return _srv.client.call(
        "create_body",
        _params(
            expected_revision=expected_revision,
            body_name=body_name,
            label=label,
            doc_name=doc_name,
        ),
    )



@server.tool()
def attach_reference_image(
    image_path: Annotated[str, Field(min_length=1)],
    plane: Literal["XY", "XZ", "YZ"],
    width_mm: Annotated[float, Field(gt=0, allow_inf_nan=False)],
    height_mm: Annotated[float, Field(gt=0, allow_inf_nan=False)],
    origin_offset_mm: Vector3Input,
    expected_revision: Annotated[int, Field(ge=0)],
    transparency: Annotated[
        float,
        Field(ge=0, le=100, allow_inf_nan=False),
    ] = 50.0,
    object_name: Annotated[str, Field(min_length=1)] = "OscarReferenceImage",
    label: Annotated[str, Field(min_length=1)] = "O.S.C.A.R. Reference Image",
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Attach a calibrated OSCAR raster as a native reference ImagePlane."""
    return _srv.client.call(
        "attach_reference_image",
        _params(
            doc_name=doc_name,
            image_path=image_path,
            plane=plane,
            width_mm=width_mm,
            height_mm=height_mm,
            origin_offset_mm=origin_offset_mm,
            transparency=transparency,
            expected_revision=expected_revision,
            object_name=object_name,
            label=label,
        ),
    )



@server.tool()
def create_varset(
    expected_revision: Annotated[int, Field(ge=0)],
    parameters: list[ParameterInput],
    varset_name: str = "Parameters",
    label: str = "WALTER Parameters",
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create one native App::VarSet containing typed, optionally expression-driven values."""
    return _srv.client.call(
        "create_varset",
        _params(
            expected_revision=expected_revision,
            parameters=parameters,
            varset_name=varset_name,
            label=label,
            doc_name=doc_name,
        ),
    )



@server.tool()
def set_parameter(
    container_name: str,
    parameter_name: str,
    expected_revision: Annotated[int, Field(ge=0)],
    value: str | int | float | bool | None = None,
    expression: str | None = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Update a VarSet property or an existing Spreadsheet alias in one transaction."""
    return _srv.client.call(
        "set_parameter",
        _params(
            expected_revision=expected_revision,
            container_name=container_name,
            parameter_name=parameter_name,
            value=value,
            expression=expression,
            doc_name=doc_name,
        ),
    )



@server.tool()
def set_object_property(
    object_name: str,
    property_name: str,
    mode: Literal["value", "expression", "clear_expression", "reference"],
    expected_revision: Annotated[int, Field(ge=0)],
    value: Any = None,
    expression: str | None = None,
    references: list[ObjectPropertyReference] | None = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Set an existing property by value, expression, or reference (XLink cross-doc supported)."""
    params = _params(
        expected_revision=expected_revision,
        object_name=object_name,
        property_name=property_name,
        mode=mode,
        expression=expression,
        references=references,
        doc_name=doc_name,
    )
    if mode == "value":
        params["value"] = value
    return _srv.client.call("set_object_property", params)



@server.tool()
def create_sketch(
    body_name: str,
    expected_revision: Annotated[int, Field(ge=0)],
    object_name: str = "Sketch",
    label: str = "WALTER Sketch",
    support_name: str = "XY_Plane",
    support_sub_element: str | None = None,
    allow_generated_face: bool = False,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create a native sketch attached to an Origin plane or existing DatumPlane."""
    return _srv.client.call(
        "create_sketch",
        _params(
            expected_revision=expected_revision,
            body_name=body_name,
            object_name=object_name,
            label=label,
            support_name=support_name,
            support_sub_element=support_sub_element,
            allow_generated_face=allow_generated_face,
            doc_name=doc_name,
        ),
    )



@server.tool()
def add_sketch_geometry_and_constraints(
    object_name: str,
    expected_revision: Annotated[int, Field(ge=0)],
    geometry: list[GeometryInput],
    constraints: list[ConstraintInput],
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Add strict native sketch geometry and require a fully constrained solver result."""
    return _srv.client.call(
        "add_sketch_geometry_and_constraints",
        _params(
            expected_revision=expected_revision,
            object_name=object_name,
            geometry=geometry,
            constraints=constraints,
            doc_name=doc_name,
        ),
    )



@server.tool()
def add_datum_plane(
    body_name: str,
    expected_revision: Annotated[int, Field(ge=0)],
    object_name: str = "DatumPlane",
    label: str = "WALTER Datum Plane",
    support_name: str = "XY_Plane",
    support_sub_element: str | None = None,
    allow_generated_face: bool = False,
    offset_z: float | None = None,
    offset_expression: str | None = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create a native PartDesign DatumPlane from a TNP-safe support."""
    return _srv.client.call(
        "add_datum_plane",
        _params(
            expected_revision=expected_revision,
            body_name=body_name,
            object_name=object_name,
            label=label,
            support_name=support_name,
            support_sub_element=support_sub_element,
            allow_generated_face=allow_generated_face,
            offset_z=offset_z,
            offset_expression=offset_expression,
            doc_name=doc_name,
        ),
    )



@server.tool()
def add_pad(
    body_name: str,
    sketch_name: str,
    expected_revision: Annotated[int, Field(ge=0)],
    object_name: str = "Pad",
    label: str = "WALTER Pad",
    length: Annotated[float | None, Field(gt=0)] = None,
    length_expression: str | None = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create a native PartDesign Pad from a fully constrained sketch."""
    return _srv.client.call(
        "add_pad",
        _params(
            expected_revision=expected_revision,
            body_name=body_name,
            sketch_name=sketch_name,
            object_name=object_name,
            label=label,
            length=length,
            length_expression=length_expression,
            doc_name=doc_name,
        ),
    )



@server.tool()
def add_pocket(
    body_name: str,
    sketch_name: str,
    expected_revision: Annotated[int, Field(ge=0)],
    object_name: str = "Pocket",
    label: str = "WALTER Pocket",
    length: Annotated[float | None, Field(gt=0)] = None,
    length_expression: str | None = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create a native PartDesign Pocket from a fully constrained sketch."""
    return _srv.client.call(
        "add_pocket",
        _params(
            expected_revision=expected_revision,
            body_name=body_name,
            sketch_name=sketch_name,
            object_name=object_name,
            label=label,
            length=length,
            length_expression=length_expression,
            doc_name=doc_name,
        ),
    )



@server.tool()
def add_revolution(
    body_name: str,
    sketch_name: str,
    expected_revision: Annotated[int, Field(ge=0)],
    object_name: str = "Revolution",
    label: str = "WALTER Revolution",
    axis_name: Literal["H_Axis", "V_Axis", "N_Axis"] = "V_Axis",
    angle: Annotated[float | None, Field(gt=0, le=360)] = None,
    angle_expression: str | None = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create a native PartDesign Revolution from one fully constrained sketch."""
    return _srv.client.call(
        "add_revolution",
        _params(
            expected_revision=expected_revision,
            body_name=body_name,
            sketch_name=sketch_name,
            object_name=object_name,
            label=label,
            axis_name=axis_name,
            angle=angle,
            angle_expression=angle_expression,
            doc_name=doc_name,
        ),
    )



@server.tool()
def add_loft(
    body_name: str,
    profile_sketch_name: str,
    section_sketch_names: Annotated[list[str], Field(min_length=1)],
    expected_revision: Annotated[int, Field(ge=0)],
    loft_type: Literal["additive", "subtractive"] = "additive",
    object_name: str = "Loft",
    label: str = "WALTER Loft",
    ruled: bool = False,
    closed: bool = False,
    refine: bool | None = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Add a native PartDesign AdditiveLoft or SubtractiveLoft across constrained sketches."""
    return _srv.client.call(
        "add_loft",
        _params(
            expected_revision=expected_revision,
            body_name=body_name,
            profile_sketch_name=profile_sketch_name,
            section_sketch_names=section_sketch_names,
            loft_type=loft_type,
            object_name=object_name,
            label=label,
            ruled=ruled,
            closed=closed,
            refine=refine,
            doc_name=doc_name,
        ),
    )



class SecondaryPatternSpec(BaseModel):
    """Specification for the second transform inside a PartDesign MultiTransform."""

    model_config = ConfigDict(extra="forbid")

    pattern_type: Literal["linear", "polar", "mirrored"]
    occurrences: Annotated[int, Field(ge=2)] = 2
    occurrences_expression: str | None = None
    axis_name: Literal["X_Axis", "Y_Axis", "Z_Axis"] = "X_Axis"
    mirror_plane_name: str | None = None
    length: Annotated[float | None, Field(gt=0)] = None
    length_expression: str | None = None
    angle: Annotated[float | None, Field(gt=0, le=360)] = None
    angle_expression: str | None = None
    reversed: bool = False


@server.tool()
def add_pattern(
    body_name: str,
    expected_revision: Annotated[int, Field(ge=0)],
    original_name: str | None = None,
    original_names: Annotated[
        list[Annotated[str, Field(min_length=1)]],
        Field(min_length=1),
    ]
    | None = None,
    pattern_type: Literal["linear", "polar", "mirrored"] = "linear",
    object_name: str = "Pattern",
    label: str = "WALTER Pattern",
    occurrences: Annotated[int, Field(ge=2)] = 2,
    occurrences_expression: str | None = None,
    axis_name: Literal["X_Axis", "Y_Axis", "Z_Axis"] = "X_Axis",
    mirror_plane_name: str | None = None,
    length: Annotated[float | None, Field(gt=0)] = None,
    length_expression: str | None = None,
    angle: Annotated[float | None, Field(gt=0, le=360)] = None,
    angle_expression: str | None = None,
    reversed: bool = False,
    secondary_pattern: SecondaryPatternSpec | None = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create a native linear, polar, mirrored, or 2D MultiTransform PartDesign pattern."""
    return _srv.client.call(
        "add_pattern",
        _params(
            expected_revision=expected_revision,
            body_name=body_name,
            original_name=original_name,
            original_names=original_names,
            pattern_type=pattern_type,
            object_name=object_name,
            label=label,
            occurrences=occurrences,
            occurrences_expression=occurrences_expression,
            axis_name=axis_name,
            mirror_plane_name=mirror_plane_name,
            length=length,
            length_expression=length_expression,
            angle=angle,
            angle_expression=angle_expression,
            reversed=True if reversed else None,
            secondary_pattern=(
                secondary_pattern.model_dump(exclude_none=True, exclude_unset=True)
                if secondary_pattern is not None
                else None
            ),
            doc_name=doc_name,
        ),
    )



@server.tool()
def add_dressup(
    body_name: str,
    base_name: str,
    sub_elements: Annotated[list[str], Field(min_length=1)],
    expected_revision: Annotated[int, Field(ge=0)],
    dressup_type: Literal["fillet", "chamfer"] = "fillet",
    object_name: str = "Dressup",
    label: str = "WALTER Dressup",
    size: Annotated[float, Field(gt=0)] = 1.0,
    size_expression: str | None = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Add a native Fillet or Chamfer after the current PartDesign Body tip."""
    return _srv.client.call(
        "add_dressup",
        _params(
            expected_revision=expected_revision,
            body_name=body_name,
            base_name=base_name,
            dressup_type=dressup_type,
            sub_elements=sub_elements,
            object_name=object_name,
            label=label,
            size=size,
            size_expression=size_expression,
            doc_name=doc_name,
        ),
    )



@server.tool()
def add_countersunk_hole_pattern(
    body_name: str,
    support_name: str,
    centers: Annotated[
        list[tuple[float, float] | tuple[float, float, float]],
        Field(min_length=1),
    ],
    hole_diameter: Annotated[float, Field(gt=0)],
    countersink_diameter: Annotated[float, Field(gt=0)],
    expected_revision: Annotated[int, Field(ge=0)],
    hole_depth: Annotated[float, Field(gt=0)] | None = None,
    countersink_depth: Annotated[float, Field(gt=0)] | None = None,
    hole_cut_type: Literal["counterbore", "countersink"] = "counterbore",
    countersink_angle_deg: Annotated[float, Field(gt=0, lt=180)] = 90.0,
    through_all: bool = False,
    reversed: bool = False,
    object_name: str = "CountersunkHoles",
    support_sub_element: str | None = None,
    allow_generated_face: bool = False,
    hole_diameter_expression: Annotated[str, Field(min_length=1)] | None = None,
    countersink_diameter_expression: Annotated[str, Field(min_length=1)] | None = None,
    hole_depth_expression: Annotated[str, Field(min_length=1)] | None = None,
    countersink_depth_expression: Annotated[str, Field(min_length=1)] | None = None,
    countersink_angle_expression: Annotated[str, Field(min_length=1)] | None = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create native counterbore Pocket pairs or conical countersink PartDesign::Hole patterns."""
    return _srv.client.call(
        "add_countersunk_hole_pattern",
        _params(
            expected_revision=expected_revision,
            body_name=body_name,
            object_name=object_name,
            support_name=support_name,
            support_sub_element=support_sub_element,
            allow_generated_face=allow_generated_face,
            centers=centers,
            hole_diameter=hole_diameter,
            countersink_diameter=countersink_diameter,
            hole_depth=hole_depth,
            countersink_depth=countersink_depth,
            hole_cut_type=hole_cut_type,
            countersink_angle_deg=(
                countersink_angle_deg
                if hole_cut_type == "countersink" or countersink_angle_deg != 90.0
                else None
            ),
            through_all=True if through_all else None,
            reversed=True if reversed else None,
            hole_diameter_expression=hole_diameter_expression,
            countersink_diameter_expression=countersink_diameter_expression,
            hole_depth_expression=hole_depth_expression,
            countersink_depth_expression=countersink_depth_expression,
            countersink_angle_expression=countersink_angle_expression,
            doc_name=doc_name,
        ),
    )



@server.tool()
def cleanup_model_tree(
    expected_revision: Annotated[int, Field(ge=0)],
    hide_object_names: Annotated[
        list[Annotated[str, Field(min_length=1)]],
        Field(min_length=1),
    ]
    | None = None,
    delete_object_names: Annotated[
        list[Annotated[str, Field(min_length=1)]],
        Field(min_length=1),
    ]
    | None = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Hide or delete explicit temporary/reference objects in one undoable cleanup."""
    return _srv.client.call(
        "cleanup_model_tree",
        _params(
            expected_revision=expected_revision,
            hide_object_names=hide_object_names,
            delete_object_names=delete_object_names,
            doc_name=doc_name,
        ),
    )

