"""Read-only DAG inspection, semantic document, and sub-element query tools."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.types import ToolAnnotations
from pydantic import Field

from walter_mcp import server as _srv
from walter_mcp.schemas import (
    CoordinateSpace,
    QueryDocumentItem,
    Vector3Input,
    _params,
)
from walter_mcp.server import server


@server.tool()
def inspect_document(
    doc_name: str | None = None,
    depth: Annotated[int, Field(ge=0, le=20)] = 2,
    filter: str | None = None,
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=500)] = 200,
    since_revision: Annotated[int | None, Field(ge=0)] = None,
) -> dict[str, Any]:
    """Inspect the live FreeCAD DAG, parameter sets, and monotonic state_revision."""
    return _srv.client.call(
        "inspect_document",
        _params(
            doc_name=doc_name,
            depth=depth,
            filter=filter,
            offset=offset,
            limit=limit,
            since_revision=since_revision,
        ),
    )



@server.tool(
    annotations=ToolAnnotations(
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    )
)
def query_document(
    object_names: Annotated[
        list[Annotated[str, Field(min_length=1)]],
        Field(min_length=1, max_length=200),
    ]
    | None = None,
    type_ids: Annotated[
        list[Annotated[str, Field(min_length=1)]],
        Field(min_length=1, max_length=50),
    ]
    | None = None,
    type_id_contains: Annotated[
        list[Annotated[str, Field(min_length=1)]],
        Field(min_length=1, max_length=50),
    ]
    | None = None,
    name_contains: Annotated[str | None, Field(min_length=1)] = None,
    name_patterns: Annotated[
        list[Annotated[str, Field(min_length=1)]],
        Field(min_length=1, max_length=50),
    ]
    | None = None,
    fields: Annotated[
        list[
            Literal[
                "identity",
                "properties",
                "expressions",
                "shape",
                "sketch",
                "sketch_summary",
                "sketch_dimensions",
                "spatial",
                "plane_basis",
            ]
        ],
        Field(min_length=1, max_length=9),
    ]
    | None = None,
    property_names: Annotated[
        list[Annotated[str, Field(min_length=1)]],
        Field(min_length=1, max_length=100),
    ]
    | None = None,
    shape_fields: Annotated[
        list[
            Literal[
                "bounding_box",
                "area",
                "volume",
                "is_valid",
                "is_closed",
                "solid_count",
                "face_count",
                "edge_count",
                "vertex_count",
            ]
        ],
        Field(min_length=1, max_length=9),
    ]
    | None = None,
    only_with_expressions: bool = False,
    coordinate_space: CoordinateSpace = "object_shape",
    compact: bool = True,
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=200)] = 50,
    doc_name: str | None = None,
    queries: Annotated[
        list[QueryDocumentItem],
        Field(min_length=1, max_length=10),
    ]
    | None = None,
) -> dict[str, Any]:
    """Query live DAG data read-only.

    Pass shape_fields whenever requesting shape, prefer sketch_summary or
    sketch_dimensions before full sketch, use only_with_expressions=True for
    formula audits, and use queries=[...] to batch multiple documents or field
    sets in one call (do not mix queries with top-level filters).
    """
    if queries is not None:
        return _srv.client.call(
            "query_document",
            _params(
                compact=compact,
                queries=queries,
                doc_name=doc_name,
                object_names=object_names,
                type_ids=type_ids,
                type_id_contains=type_id_contains,
                name_contains=name_contains,
                name_patterns=name_patterns,
                fields=fields,
                property_names=property_names,
                shape_fields=shape_fields,
                coordinate_space=(
                    coordinate_space if coordinate_space != "object_shape" else None
                ),
                only_with_expressions=True if only_with_expressions else None,
                offset=offset if offset != 0 else None,
            ),
        )
    return _srv.client.call(
        "query_document",
        _params(
            doc_name=doc_name,
            object_names=object_names,
            type_ids=type_ids,
            type_id_contains=type_id_contains,
            name_contains=name_contains,
            name_patterns=name_patterns,
            fields=fields,
            property_names=property_names,
            shape_fields=shape_fields,
            coordinate_space=(
                coordinate_space if coordinate_space != "object_shape" else None
            ),
            only_with_expressions=True if only_with_expressions else None,
            compact=compact,
            offset=offset,
            limit=limit,
        ),
    )



@server.tool(
    annotations=ToolAnnotations(
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    )
)
def query_sub_elements(
    object_name: Annotated[str, Field(min_length=1)],
    sub_element_types: Annotated[
        list[Literal["face", "edge", "vertex"]],
        Field(min_length=1, max_length=3),
    ]
    | None = None,
    geometry_types: Annotated[
        list[Literal["plane", "cylinder", "line", "circle", "other"]],
        Field(min_length=1, max_length=5),
    ]
    | None = None,
    min_area: Annotated[float | None, Field(ge=0, allow_inf_nan=False)] = None,
    max_area: Annotated[float | None, Field(ge=0, allow_inf_nan=False)] = None,
    min_length: Annotated[float | None, Field(ge=0, allow_inf_nan=False)] = None,
    max_length: Annotated[float | None, Field(ge=0, allow_inf_nan=False)] = None,
    x_range: Annotated[
        list[Annotated[float, Field(allow_inf_nan=False)]],
        Field(min_length=2, max_length=2),
    ]
    | None = None,
    y_range: Annotated[
        list[Annotated[float, Field(allow_inf_nan=False)]],
        Field(min_length=2, max_length=2),
    ]
    | None = None,
    z_range: Annotated[
        list[Annotated[float, Field(allow_inf_nan=False)]],
        Field(min_length=2, max_length=2),
    ]
    | None = None,
    normal_direction: Vector3Input | None = None,
    min_normal_alignment: Annotated[
        float | None,
        Field(ge=-1, le=1, allow_inf_nan=False),
    ] = None,
    sort_by: Literal[
        "index",
        "area_desc",
        "area_asc",
        "length_desc",
        "length_asc",
        "z_max_desc",
        "z_min_asc",
    ]
    | None = None,
    compact: bool = True,
    coordinate_space: CoordinateSpace = "object_shape",
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=500)] = 100,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Query bounded Face, Edge, and Vertex topology for native model references."""
    return _srv.client.call(
        "query_sub_elements",
        _params(
            doc_name=doc_name,
            object_name=object_name,
            sub_element_types=sub_element_types,
            geometry_types=geometry_types,
            min_area=min_area,
            max_area=max_area,
            min_length=min_length,
            max_length=max_length,
            x_range=x_range,
            y_range=y_range,
            z_range=z_range,
            normal_direction=normal_direction,
            min_normal_alignment=min_normal_alignment,
            sort_by=sort_by,
            compact=compact,
            coordinate_space=(
                coordinate_space if coordinate_space != "object_shape" else None
            ),
            offset=offset,
            limit=limit,
        ),
    )

