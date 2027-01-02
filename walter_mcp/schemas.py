"""Pydantic input/output schemas and parameter normalization for W.A.L.T.E.R. MCP."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BridgeHelloResponse(_StrictModel):
    protocol_version: str
    bridge_instance_id: str = ""
    bridge_version: str
    freecad_version: list[str]
    process_id: int
    supported_methods: list[str]
    active_documents: list[str]
    partial_documents: list[str] = Field(default_factory=list)
    active_document: str | None
    active_document_file_path: str | None = None
    state_revision: int = Field(ge=0)
    agent_status: dict[str, Any] | None = None
    session_mode: Literal["read_only", "write"] = "write"
    agent_role: str | None = None
    agent_name: str | None = None


class RequestStatusResponse(_StrictModel):
    request_id: str = Field(min_length=1)
    status: Literal["queued", "running", "committed", "aborted", "expired", "unknown"]
    bridge_instance_id: str
    method: str | None = None
    deadline_ms: int | None = Field(default=None, gt=0)
    state_revision: int | None = Field(default=None, ge=0)
    error_code: str | None = None


class ParameterInput(_StrictModel):
    name: str = Field(min_length=1, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    type: Literal["length", "angle", "float", "integer", "boolean", "string"]
    value: str | int | float | bool
    expression: str | None = Field(default=None, min_length=1)


class LineGeometry(_StrictModel):
    type: Literal["line"]
    start: tuple[float, float] | tuple[float, float, float]
    end: tuple[float, float] | tuple[float, float, float]
    construction: bool = False


class CircleGeometry(_StrictModel):
    type: Literal["circle"]
    center: tuple[float, float] | tuple[float, float, float]
    radius: Annotated[float, Field(gt=0)]
    construction: bool = False


class ArcGeometry(_StrictModel):
    type: Literal["arc"]
    center: tuple[float, float] | tuple[float, float, float]
    radius: Annotated[float, Field(gt=0)]
    start_angle: Annotated[float, Field(allow_inf_nan=False)]
    end_angle: Annotated[float, Field(allow_inf_nan=False)]
    construction: bool = False

    @model_validator(mode="after")
    def validate_angle_span(self) -> ArcGeometry:
        span = self.end_angle - self.start_angle
        if not 0 < span <= 6.283185307179586:
            raise ValueError("arc angle span must be greater than 0 and at most 2*pi")
        return self


class PointGeometry(_StrictModel):
    type: Literal["point"]
    position: tuple[float, float] | tuple[float, float, float]
    construction: bool = False


class AssemblyReferenceInput(_StrictModel):
    object_name: str = Field(min_length=1)
    sub_element: str = ""
    vertex: str = ""


class ObjectPropertyReference(_StrictModel):
    object_name: str = Field(min_length=1)
    source_doc_name: str | None = Field(default=None, min_length=1)
    sub_elements: list[str] = Field(default_factory=list)


FiniteFloat = Annotated[float, Field(allow_inf_nan=False)]
Vector3Input = tuple[FiniteFloat, FiniteFloat, FiniteFloat]
Vector2Input = tuple[FiniteFloat, FiniteFloat]
RegionBoxInput = tuple[
    FiniteFloat,
    FiniteFloat,
    FiniteFloat,
    FiniteFloat,
    FiniteFloat,
    FiniteFloat,
]
CoordinateSpace = Literal["object_shape", "body_local", "world"]


class MeasureEndpointInput(_StrictModel):
    object_name: Annotated[str, Field(min_length=1)]
    sub_element: Annotated[str, Field(min_length=1)] | None = None


class MeasurePairInput(_StrictModel):
    first: MeasureEndpointInput
    second: MeasureEndpointInput


class ClipPlaneInput(_StrictModel):
    point: Vector3Input
    normal: Vector3Input


class SliceZBandInput(_StrictModel):
    label: Annotated[str, Field(min_length=1)]
    z_min: Annotated[float, Field(allow_inf_nan=False)]
    z_max: Annotated[float, Field(allow_inf_nan=False)]


class ResultFilterCondition(_StrictModel):
    field: Annotated[str, Field(min_length=1)]
    op: Literal["eq", "ne", "gt", "gte", "lt", "lte", "contains", "in", "exists"]
    value: Any = None


class ProjectMemoryEntryInput(_StrictModel):
    category: Literal["constraint", "decision", "note", "preference", "workflow"]
    content: Annotated[str, Field(min_length=1, max_length=8_000)]
    document_ref: Annotated[str | None, Field(min_length=1)] = None
    part_ref: Annotated[str | None, Field(min_length=1)] = None
    supersedes: Annotated[str | None, Field(min_length=1)] = None


class FemForceLoad(_StrictModel):
    type: Literal["force"]
    references: Annotated[
        list[Annotated[str, Field(pattern=r"^Face[1-9][0-9]*$")]],
        Field(min_length=1),
    ]
    force_n: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    direction_sub_element: str = Field(pattern=r"^Edge[1-9][0-9]*$")
    reversed: bool = False


class FemPressureLoad(_StrictModel):
    type: Literal["pressure"]
    references: Annotated[
        list[Annotated[str, Field(pattern=r"^Face[1-9][0-9]*$")]],
        Field(min_length=1),
    ]
    pressure_mpa: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    reversed: bool = False


FemLoadInput = Annotated[
    FemForceLoad | FemPressureLoad,
    Field(discriminator="type"),
]


GeometryInput = Annotated[
    LineGeometry | CircleGeometry | ArcGeometry | PointGeometry,
    Field(discriminator="type"),
]


class _NamedConstraint(_StrictModel):
    name: str | None = Field(default=None, min_length=1)
    expression: str | None = Field(default=None, min_length=1)


class CoincidentConstraint(_NamedConstraint):
    type: Literal["coincident"]
    first_geometry: Annotated[int, Field(ge=0)]
    first_position: Annotated[int, Field(ge=1, le=3)]
    second_geometry: Annotated[int, Field(ge=0)]
    second_position: Annotated[int, Field(ge=1, le=3)]


class HorizontalConstraint(_NamedConstraint):
    type: Literal["horizontal"]
    geometry: Annotated[int, Field(ge=0)]


class VerticalConstraint(_NamedConstraint):
    type: Literal["vertical"]
    geometry: Annotated[int, Field(ge=0)]


class DistanceXConstraint(_NamedConstraint):
    type: Literal["distance_x"]
    geometry: Annotated[int, Field(ge=0)]
    position: Annotated[int, Field(ge=1, le=3)] = 1
    value: float = 1.0


class DistanceYConstraint(_NamedConstraint):
    type: Literal["distance_y"]
    geometry: Annotated[int, Field(ge=0)]
    position: Annotated[int, Field(ge=1, le=3)] = 1
    value: float = 1.0


class LengthConstraint(_NamedConstraint):
    type: Literal["length"]
    geometry: Annotated[int, Field(ge=0)]
    value: float


class RadiusConstraint(_NamedConstraint):
    type: Literal["radius"]
    geometry: Annotated[int, Field(ge=0)]
    value: Annotated[float, Field(gt=0)]


class DiameterConstraint(_NamedConstraint):
    type: Literal["diameter"]
    geometry: Annotated[int, Field(ge=0)]
    value: Annotated[float, Field(gt=0)]


class AngleConstraint(_NamedConstraint):
    type: Literal["angle"]
    geometry: Annotated[int, Field(ge=0)]
    value: float


class TangentConstraint(_NamedConstraint):
    type: Literal["tangent"]
    first_geometry: Annotated[int, Field(ge=0)]
    first_position: Annotated[int, Field(ge=1, le=3)] | None = None
    second_geometry: Annotated[int, Field(ge=0)]
    second_position: Annotated[int, Field(ge=1, le=3)] | None = None

    @model_validator(mode="after")
    def validate_endpoint_positions(self) -> TangentConstraint:
        if (self.first_position is None) != (self.second_position is None):
            raise ValueError("tangent endpoint positions must be provided together")
        return self


class FixConstraint(_NamedConstraint):
    type: Literal["fix"]
    geometry: Annotated[int, Field(ge=0)]


ConstraintInput = Annotated[
    CoincidentConstraint
    | HorizontalConstraint
    | VerticalConstraint
    | DistanceXConstraint
    | DistanceYConstraint
    | LengthConstraint
    | RadiusConstraint
    | DiameterConstraint
    | AngleConstraint
    | TangentConstraint
    | FixConstraint,
    Field(discriminator="type"),
]


class QueryDocumentItem(_StrictModel):
    doc_name: Annotated[str, Field(min_length=1)] | None = None
    object_names: (
        Annotated[
            list[Annotated[str, Field(min_length=1)]],
            Field(min_length=1, max_length=200),
        ]
        | None
    ) = None
    type_ids: (
        Annotated[
            list[Annotated[str, Field(min_length=1)]],
            Field(min_length=1, max_length=50),
        ]
        | None
    ) = None
    type_id_contains: (
        Annotated[
            list[Annotated[str, Field(min_length=1)]],
            Field(min_length=1, max_length=50),
        ]
        | None
    ) = None
    name_contains: Annotated[str | None, Field(min_length=1)] = None
    name_patterns: (
        Annotated[
            list[Annotated[str, Field(min_length=1)]],
            Field(min_length=1, max_length=50),
        ]
        | None
    ) = None
    fields: (
        Annotated[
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
        | None
    ) = None
    property_names: (
        Annotated[
            list[Annotated[str, Field(min_length=1)]],
            Field(min_length=1, max_length=100),
        ]
        | None
    ) = None
    shape_fields: (
        Annotated[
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
        | None
    ) = None
    only_with_expressions: bool = False
    coordinate_space: CoordinateSpace | None = None
    compact: bool | None = None
    offset: Annotated[int, Field(ge=0)] = 0
    limit: Annotated[int, Field(ge=1, le=200)] = 50


def _params(**kwargs: Any) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in kwargs.items():
        if value is None:
            continue
        if isinstance(value, list):
            result[key] = [
                item.model_dump(exclude_none=True) if isinstance(item, BaseModel) else item
                for item in value
            ]
        elif isinstance(value, BaseModel):
            result[key] = value.model_dump(exclude_none=True)
        else:
            result[key] = value
    return result

