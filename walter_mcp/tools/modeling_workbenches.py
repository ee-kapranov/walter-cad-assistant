"""Native Assembly, SheetMetal, and Fasteners MCP tools."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field

from walter_mcp import server as _srv
from walter_mcp.schemas import (
    AssemblyReferenceInput,
    _params,
)
from walter_mcp.server import server


@server.tool()
def create_assembly(
    expected_revision: Annotated[int, Field(ge=0)],
    object_name: str = "Assembly",
    label: str = "WALTER Assembly",
    joint_group_name: str = "Joints",
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create a native FreeCAD Assembly and its JointGroup."""
    return _srv.client.call(
        "create_assembly",
        _params(
            expected_revision=expected_revision,
            object_name=object_name,
            label=label,
            joint_group_name=joint_group_name,
            doc_name=doc_name,
        ),
    )



@server.tool()
def add_assembly_component(
    component_name: str,
    expected_revision: Annotated[int, Field(ge=0)],
    assembly_name: str = "Assembly",
    object_name: str = "ComponentLink",
    label: str | None = None,
    source_doc_name: str | None = None,
    replace_link_name: str | None = None,
    strict_joints: bool = True,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Link a component into an Assembly or safely replace an existing link."""
    return _srv.client.call(
        "add_assembly_component",
        _params(
            expected_revision=expected_revision,
            assembly_name=assembly_name,
            component_name=component_name,
            object_name=object_name,
            label=label,
            source_doc_name=source_doc_name,
            replace_link_name=replace_link_name,
            strict_joints=strict_joints,
            doc_name=doc_name,
        ),
    )



@server.tool()
def add_assembly_joint(
    assembly_name: str,
    joint_type: Literal["Fixed", "Revolute", "Cylindrical", "Slider"],
    references: Annotated[
        list[AssemblyReferenceInput],
        Field(min_length=2, max_length=2),
    ],
    expected_revision: Annotated[int, Field(ge=0)],
    solve_assembly: bool = True,
    object_name: str = "Joint",
    label: str = "WALTER Joint",
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create one native Assembly joint without an automatic solver pass."""
    return _srv.client.call(
        "add_assembly_joint",
        _params(
            expected_revision=expected_revision,
            assembly_name=assembly_name,
            joint_type=joint_type,
            references=references,
            solve_assembly=solve_assembly,
            object_name=object_name,
            label=label,
            doc_name=doc_name,
        ),
    )



@server.tool()
def add_sheetmetal_base_wall(
    body_name: str,
    sketch_name: str,
    thickness: Annotated[float, Field(gt=0)],
    expected_revision: Annotated[int, Field(ge=0)],
    radius: Annotated[float, Field(gt=0)] = 1.0,
    length: Annotated[float, Field(gt=0)] = 100.0,
    thickness_expression: str | None = None,
    radius_expression: str | None = None,
    length_expression: str | None = None,
    object_name: str = "BaseWall",
    label: str | None = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create a native SheetMetal base wall when the installed workbench is verified."""
    return _srv.client.call(
        "add_sheetmetal_base_wall",
        _params(
            expected_revision=expected_revision,
            body_name=body_name,
            sketch_name=sketch_name,
            thickness=thickness,
            radius=radius,
            length=length,
            thickness_expression=thickness_expression,
            radius_expression=radius_expression,
            length_expression=length_expression,
            object_name=object_name,
            label=label,
            doc_name=doc_name,
        ),
    )



@server.tool()
def add_sheetmetal_bend(
    base_name: str,
    sub_element: str,
    angle: float,
    radius: Annotated[float, Field(gt=0)],
    expected_revision: Annotated[int, Field(ge=0)],
    length: Annotated[float, Field(gt=0)] = 10.0,
    angle_expression: str | None = None,
    radius_expression: str | None = None,
    length_expression: str | None = None,
    object_name: str = "Bend",
    label: str | None = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create a native SheetMetal bend when the installed workbench is verified."""
    return _srv.client.call(
        "add_sheetmetal_bend",
        _params(
            expected_revision=expected_revision,
            base_name=base_name,
            sub_element=sub_element,
            angle=angle,
            radius=radius,
            length=length,
            angle_expression=angle_expression,
            radius_expression=radius_expression,
            length_expression=length_expression,
            object_name=object_name,
            label=label,
            doc_name=doc_name,
        ),
    )



@server.tool()
def unfold_sheetmetal(
    object_name: str,
    face_sub_element: str,
    expected_revision: Annotated[int, Field(ge=0)],
    unfold_object_name: str | None = None,
    label: str | None = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create a native SheetMetal unfold when the installed workbench is verified."""
    return _srv.client.call(
        "unfold_sheetmetal",
        _params(
            expected_revision=expected_revision,
            object_name=object_name,
            face_sub_element=face_sub_element,
            unfold_object_name=unfold_object_name,
            label=label,
            doc_name=doc_name,
        ),
    )



@server.tool()
def add_fastener(
    fastener_type: Literal["ISO4762", "ISO10642", "HEX_BOLT", "NUT", "WASHER", "THREADED_INSERT"],
    thread: Annotated[str, Field(min_length=1)],
    expected_revision: Annotated[int, Field(ge=0)],
    length: Annotated[float, Field(gt=0, allow_inf_nan=False)] | None = None,
    object_name: Annotated[str, Field(min_length=1)] | None = None,
    label: Annotated[str, Field(min_length=1)] | None = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Insert an ISO/DIN Fasteners-addon hardware object as a native parametric feature."""
    return _srv.client.call(
        "add_fastener",
        _params(
            fastener_type=fastener_type,
            thread=thread,
            length=length,
            expected_revision=expected_revision,
            object_name=object_name,
            label=label,
            doc_name=doc_name,
        ),
    )



@server.tool()
def add_fastener_to_holes(
    hole_object_name: Annotated[str, Field(min_length=1)],
    sub_elements: Annotated[
        list[Annotated[str, Field(pattern=r"^Edge[1-9][0-9]*$")]],
        Field(min_length=1),
    ],
    fastener_type: Literal["ISO4762", "ISO10642", "HEX_BOLT", "NUT", "WASHER", "THREADED_INSERT"],
    thread: Annotated[str, Field(min_length=1)],
    expected_revision: Annotated[int, Field(ge=0)],
    length: Annotated[float, Field(gt=0, allow_inf_nan=False)] | None = None,
    object_name: Annotated[str, Field(min_length=1)] | None = None,
    label: Annotated[str, Field(min_length=1)] | None = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Align repeated Fasteners-addon hardware instances to circular hole axes via App::Link."""
    return _srv.client.call(
        "add_fastener_to_holes",
        _params(
            hole_object_name=hole_object_name,
            sub_elements=sub_elements,
            fastener_type=fastener_type,
            thread=thread,
            length=length,
            expected_revision=expected_revision,
            object_name=object_name,
            label=label,
            doc_name=doc_name,
        ),
    )

