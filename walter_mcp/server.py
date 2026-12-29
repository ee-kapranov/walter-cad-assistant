"""Strict, thin MCP tools that proxy to the in-process bridge."""

from __future__ import annotations

import base64
import json
import os
import threading
import time
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import uuid4

from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import UnexpectedToolError
from mcp.server.mcpserver.tools.tool_manager import ToolError
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, model_validator

from knowledge.index import (
    record_engineering_lesson as record_local_engineering_lesson,
)
from knowledge.index import search_engineering_knowledge as search_local_engineering_knowledge
from walter_bridge.project import normalize_document_ref
from walter_mcp.audit import (
    AuditMiddleware,
    audit_log,
    get_last_result_id,
    reset_last_result_id,
    set_last_result_id,
)
from walter_mcp.client import WalterClient, WalterClientError
from walter_mcp.project_memory import (
    ProjectMemoryError,
    ProjectMemoryStore,
    normalize_part_ref,
)
from walter_mcp.toolsets import ROLE_TOOLSETS, get_role_profile, resolve_toolsets
from walter_mcp.verification_log import VerificationLogError, VerificationLogStore

_MCP_ROLE_ID = os.environ.get("WALTER_MCP_ROLE") or os.environ.get("WALTER_SWARM_ROLE")
_MCP_ROLE = get_role_profile(_MCP_ROLE_ID) if _MCP_ROLE_ID else None


class RoleMcpStartupRefused(ValueError):
    """A role with no MCP access attempted to start walter mcp."""

    error_code = "ROLE_MCP_DISABLED"

    def __init__(self, role_id: str) -> None:
        self.role_id = role_id
        super().__init__(f"{role_id} has access_mode='none' and cannot start walter mcp")

    def as_dict(self) -> dict[str, str]:
        return {
            "error_code": self.error_code,
            "role": self.role_id,
            "message": str(self),
        }


if _MCP_ROLE is not None and _MCP_ROLE.access_mode == "none":
    raise RoleMcpStartupRefused(_MCP_ROLE.role_id)


class RoleWriteForbidden(ToolError):
    """A read-only role attempted to invoke a mutating MCP tool."""

    error_code = "ROLE_WRITE_FORBIDDEN"

    def __init__(self, tool_name: str) -> None:
        self.tool_name = tool_name
        super().__init__(
            json.dumps(self.as_dict(), separators=(",", ":"), sort_keys=True)
        )

    def as_dict(self) -> dict[str, str]:
        return {
            "error_code": self.error_code,
            "tool": self.tool_name,
            "role": _MCP_ROLE_ID or "",
        }


def _format_tool_error(exc: BaseException | None) -> str | None:
    if isinstance(exc, WalterClientError):
        payload: dict[str, Any] = {
            "error_code": exc.error_code,
            "message": str(exc),
        }
        if exc.data:
            payload["data"] = exc.data
        return json.dumps(payload, separators=(",", ":"), sort_keys=True)
    if isinstance(exc, ProjectMemoryError):
        return json.dumps(
            {"error_code": "PROJECT_MEMORY_ERROR", "message": str(exc)},
            separators=(",", ":"),
            sort_keys=True,
        )
    if isinstance(exc, ValueError):
        return json.dumps(
            {"error_code": "INVALID_REQUEST", "message": str(exc)},
            separators=(",", ":"),
            sort_keys=True,
        )
    return None


DEFAULT_MAX_INLINE_BYTES = 8500
_INLINE_LIST_KEYS = (
    "sub_elements",
    "objects",
    "events",
    "violations",
    "items",
    "slices",
    "results",
)
_INLINE_HINT = (
    "Full result stored; use query_mcp_result(result_id=...) or paginate "
    "with offset/limit or compact=true."
)


def _max_inline_bytes() -> int:
    raw = os.environ.get("WALTER_MAX_INLINE_BYTES")
    if raw is None or not raw.strip():
        return DEFAULT_MAX_INLINE_BYTES
    try:
        value = int(raw.strip())
    except ValueError:
        return DEFAULT_MAX_INLINE_BYTES
    return max(0, value)


def _apply_inline_budget(
    tool_name: str,
    result: Any,
    *,
    max_bytes: int | None = None,
) -> Any:
    """Minify or budget-cap read-only JSON tool outputs to avoid host spills."""
    read_only = globals().get("_READ_ONLY_TOOL_NAMES", set())
    if tool_name not in read_only:
        return result
    limit_bytes = _max_inline_bytes() if max_bytes is None else max_bytes
    if limit_bytes <= 0:
        return result
    if not isinstance(result, CallToolResult) or result.is_error:
        return result
    if len(result.content) != 1 or not isinstance(result.content[0], TextContent):
        return result
    text_block = result.content[0]
    if len(text_block.text.encode("utf-8")) <= limit_bytes:
        return result

    payload: Any = result.structured_content
    if not isinstance(payload, dict):
        try:
            payload = json.loads(text_block.text)
        except (TypeError, ValueError):
            return result
    if not isinstance(payload, dict):
        return result

    minified = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    if len(minified.encode("utf-8")) <= limit_bytes or tool_name == "get_mcp_result":
        return result.model_copy(
            update={"content": [TextContent(type="text", text=minified)]}
        )

    stored_result_id = get_last_result_id()
    if stored_result_id is None:
        stored_result_id = audit_log.store_result(
            method=tool_name,
            bridge_request_id=0,
            result=payload,
        )

    best_key: str | None = None
    best_len = -1
    for key in _INLINE_LIST_KEYS:
        candidate = payload.get(key)
        if isinstance(candidate, list) and len(candidate) > best_len:
            best_key = key
            best_len = len(candidate)

    def _build_trimmed(kept: int) -> tuple[dict[str, Any], str]:
        assert best_key is not None
        full_list = payload[best_key]
        trimmed = dict(payload)
        trimmed[best_key] = full_list[:kept]
        trimmed["truncated_for_inline"] = True
        trimmed["inline_returned_count"] = kept
        if "returned_count" in payload:
            trimmed["returned_count"] = kept
        if isinstance(payload.get("offset"), int) and kept < len(full_list):
            trimmed["next_offset"] = payload["offset"] + kept
        if stored_result_id is not None:
            trimmed["result_id"] = stored_result_id
        trimmed["hint"] = _INLINE_HINT
        return trimmed, json.dumps(trimmed, separators=(",", ":"), ensure_ascii=False)

    if best_key is not None:
        lo, hi = 0, len(payload[best_key])
        best_pair: tuple[dict[str, Any], str] | None = None
        while lo <= hi:
            mid = (lo + hi) // 2
            trimmed_obj, trimmed_json = _build_trimmed(mid)
            if len(trimmed_json.encode("utf-8")) <= limit_bytes:
                best_pair = (trimmed_obj, trimmed_json)
                lo = mid + 1
            else:
                hi = mid - 1
        if best_pair is not None:
            trimmed_obj, trimmed_json = best_pair
            return result.model_copy(
                update={
                    "content": [TextContent(type="text", text=trimmed_json)],
                    "structured_content": trimmed_obj,
                }
            )

    stub: dict[str, Any] = {
        key: payload[key]
        for key in (
            "schema_version",
            "doc_name",
            "state_revision",
            "total_count",
            "offset",
            "limit",
            "untrusted_model_metadata",
        )
        if key in payload
    }
    stub["truncated_for_inline"] = True
    if stored_result_id is not None:
        stub["result_id"] = stored_result_id
    stub["hint"] = _INLINE_HINT
    stub_json = json.dumps(stub, separators=(",", ":"), ensure_ascii=False)
    return result.model_copy(
        update={
            "content": [TextContent(type="text", text=stub_json)],
            "structured_content": stub,
        }
    )


class WalterMCPServer(MCPServer):
    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        context: Any | None = None,
    ) -> Any:
        if _MCP_ROLE is not None and _MCP_ROLE.access_mode == "read_only":
            if name == "capture_viewport" and isinstance(arguments, dict) and (
                arguments.get("output_dir") is not None
            ):
                raise RoleWriteForbidden(name)
            if (
                name in globals().get("_ALL_TOOL_NAMES", set())
                and name != "capture_viewport"
                and name not in globals().get("_READ_ONLY_TOOL_NAMES", set())
            ):
                raise RoleWriteForbidden(name)
        result_token = set_last_result_id(None)
        try:
            tool_result = await super().call_tool(name, arguments, context)
            return _apply_inline_budget(name, tool_result)
        except UnexpectedToolError as exc:
            formatted = _format_tool_error(exc.__cause__)
            if formatted is not None:
                raise ToolError(f"Error executing tool {name}: {formatted}") from exc.__cause__
            raise
        finally:
            reset_last_result_id(result_token)


server = WalterMCPServer(
    "W.A.L.T.E.R.",
    version="0.3.0",
    middleware=[AuditMiddleware(audit_log)],
    instructions=(
        "W.A.L.T.E.R. is the only interface for work on the active FreeCAD model. "
        "Use bridge_hello and inspect_document before every write, then pass the latest "
        "state_revision as expected_revision. Never read, unzip, parse, edit, save, "
        "reload, restart, or replace a .FCStd file directly, and never run shell, Python, "
        "FreeCAD CLI, or other external programs to inspect or mutate the active model. "
        "Use the live MCP tools instead; if a typed operation is missing, use "
        "search_reusable_tools and run a stable registered tool when one exists. "
        "Do not generate an execute_freecad_python payload. "
        "For read-only model or audit data, compact=true is the default for "
        "query_document, query_sub_elements, query_mcp_audit, and audit_dfm "
        "(pass compact=false for full verbose payloads). Use inspect_document"
        "(since_revision=...) for delta inspection between revisions. Use "
        "query_document (type_id_contains, name_patterns, shape_fields, or "
        "sketch_summary), query_sub_elements (with x_range/y_range/z_range and "
        "sort_by) for FaceN/EdgeN/VertexN, and get_mcp_result or query_mcp_result "
        "(item_path, where, select, sort_by) for bounded prior structured results; "
        "use query_project_memory for prior "
        "durable project/file/part decisions (walter_docs/decisions.json, DECISIONS.md) "
        "and query_verification_results for verification evidence "
        "(walter_docs/verification.json, VERIFICATION.md). "
        "never generate client-side Python, shell parsers, or scripts to read, filter, "
        "summarize, or inspect project data. "
        "For document lifecycle work, use create_document, save_document_as, "
        "open_document, or activate_document. If inspection reports no active document, "
        "offer creation and use the standard Save File dialog only after engineer "
        "confirmation. open_document both opens and activates the requested "
        "FCStd. When the bridge is healthy, never instruct the engineer to open "
        "or switch FCStd files manually; report a precise error only if the tool fails. "
        "Before multi-step or resumed project work, call get_project_memory and "
        "get_verification_results and use durable entries as project-specific "
        "constraints, decisions, and verification history. "
        "After an engineer confirms a durable project, file, or part decision, stage it with "
        "append_project_memory (with optional part_ref and supersedes), show the returned "
        "active-document project_memory_path, "
        "and ask the engineer to confirm that exact path. Call append_project_memory "
        "again with the returned confirmation_token only after explicit approval; "
        "never use a project directory from the MCP working directory. Never store "
        "secrets, credentials, transient chat, or geometry that belongs in the live "
        "FreeCAD document. "
        "Never bypass W.A.L.T.E.R. with client-side file, shell, Python, or FreeCAD "
        "reads: those external actions are not observable in the MCP audit log. "
        "The AI must not generate code for data inspection; if no read-only MCP tool "
        "can express a required query, stop and report the missing W.A.L.T.E.R. "
        "capability instead of executing generated code. "
        "For all image-based work — CAD model render inspection/diff, user sketch "
        "images, and user dimension or physical-part photos — route images through "
        "oscar-mcp (analyze_model_renders, analyze_sketch_image, or ingest_photo_set + "
        "calibrate_plane + extract_part_features) by local path / asset_id instead of "
        "flooding the chat with full images. Use W.A.L.T.E.R. capture_viewport with "
        "stage_for_oscar=True (or output_dir) and return_images=False to pass PNG paths "
        "to oscar-mcp without inline Image tokens, and use attach_reference_image for "
        "calibrated planes. Prefer exact B-Rep tools (query_document, audit_geometry, "
        "audit_dfm) before taking screenshots. "
        "If the bridge is unavailable or the document is in edit mode, stop and tell "
        "the engineer to start the W.A.L.T.E.R. bridge or finish the FreeCAD task panel."
    ),
)
client = WalterClient(
    session_mode=(
        "read_only"
        if _MCP_ROLE is not None and _MCP_ROLE.access_mode == "read_only"
        else "write"
    )
)
_PROJECT_MEMORY_CONFIRMATION_TTL_SECONDS = 10 * 60
_project_memory_confirmations: dict[str, dict[str, Any]] = {}
_project_memory_confirmations_lock = threading.Lock()


def _project_memory_store(
    *,
    project_dir: str | None = None,
    document_path: str | None = None,
) -> ProjectMemoryStore:
    if project_dir is None and document_path is None:
        document_path = _active_project_document_path()
    if document_path is not None:
        store = ProjectMemoryStore.for_document(document_path)
        if (
            project_dir is not None
            and store.root != Path(project_dir).expanduser().resolve()
        ):
            raise ProjectMemoryError(
                "project_dir does not match the root resolved from document_path"
            )
        return store
    assert project_dir is not None
    return ProjectMemoryStore(Path(project_dir))


def _active_project_document_path() -> str:
    inspection = client.call("inspect_document")
    document_path = inspection.get("file_path")
    if not isinstance(document_path, str) or not document_path.strip():
        raise ProjectMemoryError(
            "A saved active FCStd document is required for project memory"
        )
    return str(Path(document_path).expanduser().resolve())


def _verification_log_store(
    *,
    project_dir: str | None = None,
    document_path: str | None = None,
) -> VerificationLogStore:
    if project_dir is None and document_path is None:
        document_path = _active_project_document_path()
    if document_path is not None:
        store = VerificationLogStore.for_document(document_path)
        if (
            project_dir is not None
            and store.root != Path(project_dir).expanduser().resolve()
        ):
            raise VerificationLogError(
                "project_dir does not match the root resolved from document_path"
            )
        return store
    assert project_dir is not None
    return VerificationLogStore(Path(project_dir))


def _auto_record_verification(
    result: dict[str, Any],
    *,
    check_type: str,
    status: str,
    summary: str,
    part_ref: str | None = None,
    source: str,
    metrics: dict[str, Any] | None = None,
    defects: list[dict[str, Any]] | None = None,
    dedupe_key: str | None = None,
) -> None:
    file_path = result.get("file_path")
    if not isinstance(file_path, str) or not file_path.strip():
        return
    raw_rev = result.get("state_revision")
    state_revision = (
        raw_rev
        if isinstance(raw_rev, int) and not isinstance(raw_rev, bool) and raw_rev >= 0
        else None
    )
    try:
        store = VerificationLogStore.for_document(file_path)
        recorded = store.append(
            check_type=check_type,
            status=status,
            summary=summary,
            document_path=file_path,
            part_ref=part_ref,
            state_revision=state_revision,
            source=source,
            metrics=metrics,
            defects=defects,
            dedupe_key=dedupe_key,
        )
        result["verification_record_id"] = recorded["entry_id"]
    except (VerificationLogError, ProjectMemoryError, ValueError, OSError) as exc:
        result["verification_log_warning"] = str(exc)


def _auto_record_fem_result(
    payload: dict[str, Any],
    *,
    fallback_part_ref: str | None = None,
    dedupe_key: str | None = None,
) -> None:
    if not isinstance(payload, dict) or payload.get("solved") is not True:
        return
    results = payload.get("results") if isinstance(payload.get("results"), dict) else {}
    analysis_type = str(payload.get("analysis_type") or "static")
    safety_factor = results.get("safety_factor")
    convergence = payload.get("convergence")
    status = "pass"
    if (
        (isinstance(safety_factor, (int, float)) and safety_factor < 1.0)
        or (isinstance(convergence, dict) and convergence.get("converged") is False)
    ):
        status = "warning"
    sources = payload.get("sources")
    source_names = [
        str(item.get("Name"))
        for item in (sources if isinstance(sources, list) else [])
        if isinstance(item, dict) and isinstance(item.get("Name"), str)
    ]
    part_ref = ", ".join(source_names) if source_names else fallback_part_ref
    metrics: dict[str, Any] = {"analysis_type": analysis_type}
    for key in (
        "max_von_mises_mpa",
        "max_displacement_mm",
        "safety_factor",
        "modal_frequencies_hz",
        "eigenfrequencies_hz",
    ):
        if key in results and results[key] is not None:
            metrics[key] = results[key]
    if isinstance(convergence, dict):
        metrics["convergence"] = {
            key: convergence[key]
            for key in (
                "converged",
                "stress_delta_pct",
                "displacement_delta_pct",
                "coarse_mesh_size_mm",
                "fine_mesh_size_mm",
            )
            if key in convergence
        }
    summary = f"FEM {analysis_type} solve completed ({status})."
    if isinstance(results.get("max_von_mises_mpa"), (int, float)):
        summary = (
            f"FEM {analysis_type} solve: max von Mises "
            f"{results['max_von_mises_mpa']:.2f} MPa"
        )
        if isinstance(results.get("max_displacement_mm"), (int, float)):
            summary += f", max disp {results['max_displacement_mm']:.4f} mm"
        if isinstance(safety_factor, (int, float)):
            summary += f", SF {safety_factor:.2f}"
        summary += "."
    _auto_record_verification(
        payload,
        check_type="fem",
        status=status,
        summary=summary,
        part_ref=part_ref,
        source="auto:run_fem_analysis",
        metrics=metrics,
        dedupe_key=dedupe_key,
    )


def _active_project_memory_target() -> tuple[ProjectMemoryStore, str, str]:
    document_path = _active_project_document_path()
    store = ProjectMemoryStore.for_document(document_path)
    return (
        store,
        str(Path(document_path).expanduser().resolve()),
        normalize_document_ref(store.root, document_path=document_path),
    )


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
    active_document: str | None
    state_revision: int = Field(ge=0)
    agent_status: dict[str, Any] | None = None
    session_mode: Literal["read_only", "write"] = "write"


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
    sub_elements: list[str] = Field(default_factory=list)


FiniteFloat = Annotated[float, Field(allow_inf_nan=False)]
Vector3Input = tuple[FiniteFloat, FiniteFloat, FiniteFloat]
Vector2Input = tuple[FiniteFloat, FiniteFloat]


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


@server.tool()
def bridge_hello() -> BridgeHelloResponse:
    """Check W.A.L.T.E.R. connectivity, protocol compatibility, and active document state."""
    return BridgeHelloResponse.model_validate(client.call("walter.hello"))


@server.tool()
def create_document(
    name: Annotated[str, Field(min_length=1)] | None = None,
    file_path: Annotated[str, Field(min_length=1)] | None = None,
    use_file_dialog: bool = False,
) -> dict[str, Any]:
    """Create and save a new FCStd, optionally through FreeCAD's Save File dialog."""
    params = _params(
        name=name,
        file_path=file_path,
        use_file_dialog=use_file_dialog,
    )
    if use_file_dialog:
        return client.call("create_document", params, timeout=190.0)
    return client.call("create_document", params)


@server.tool()
def save_document_as(
    output_path: Annotated[str, Field(min_length=1)],
    expected_revision: Annotated[int, Field(ge=0)],
    overwrite: bool = False,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Save the live FreeCAD document to an audited .FCStd path as one transaction."""
    return client.call(
        "save_document_as",
        _params(
            output_path=output_path,
            expected_revision=expected_revision,
            overwrite=overwrite,
            doc_name=doc_name,
        ),
    )


@server.tool()
def open_document(
    file_path: Annotated[str, Field(min_length=1)],
) -> dict[str, Any]:
    """Open and activate an FCStd; relative paths use the active file directory."""
    return client.call("open_document", _params(file_path=file_path))


@server.tool()
def activate_document(
    doc_name: Annotated[str, Field(min_length=1)],
) -> dict[str, Any]:
    """Switch to an already open FreeCAD document without closing or reloading it."""
    return client.call("activate_document", _params(doc_name=doc_name))


@server.tool()
def get_request_status(request_id: Annotated[str, Field(min_length=1)]) -> RequestStatusResponse:
    """Return the authoritative bridge journal state for one mutating request."""
    return RequestStatusResponse.model_validate(
        client.call("walter.get_request_status", {"request_id": request_id})
    )


@server.tool()
def set_agent_status(
    state: Literal[
        "idle",
        "inspecting",
        "thinking",
        "proposing",
        "modeling",
        "auditing",
        "solving",
        "exporting",
        "paused_edit_mode",
    ],
    stage_label: str = "",
    ttl_seconds: Annotated[float, Field(gt=0, le=3600)] = 60.0,
) -> dict[str, Any]:
    """Set the live, non-persistent agent activity indicator."""
    return client.call(
        "set_agent_status",
        _params(
            state=state,
            stage_label=stage_label,
            ttl_seconds=ttl_seconds,
        ),
    )


@server.tool()
def get_agent_status() -> dict[str, Any]:
    """Return the live activity indicator without changing document state."""
    return client.call("get_agent_status")


@server.tool()
def get_background_job_status(
    job_id: Annotated[str, Field(min_length=1)],
) -> dict[str, Any]:
    """Return the bounded status of one isolated background job."""
    result = client.call("get_background_job_status", {"job_id": job_id})
    if (
        isinstance(result, dict)
        and result.get("status") == "completed"
        and isinstance(result.get("result"), dict)
    ):
        _auto_record_fem_result(result["result"], dedupe_key=f"job:{job_id}")
    return result


@server.tool()
def cancel_background_job(
    job_id: Annotated[str, Field(min_length=1)],
) -> dict[str, Any]:
    """Request hard cancellation of one isolated background job."""
    return client.call("cancel_background_job", {"job_id": job_id})


@server.tool()
def get_mcp_audit_summary(
    limit: Annotated[int, Field(ge=1, le=500)] = 50,
) -> dict[str, Any]:
    """Summarize the local MCP/bridge audit trail without exposing payload contents."""
    return audit_log.summary(limit=limit)


@server.tool(
    annotations=ToolAnnotations(
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    )
)
def query_mcp_audit(
    event_types: Annotated[
        list[
            Literal[
                "mcp_request",
                "mcp_tool_call",
                "mcp_resource_read",
                "bridge_call",
            ]
        ],
        Field(min_length=1, max_length=4),
    ]
    | None = None,
    tool_names: Annotated[
        list[Annotated[str, Field(min_length=1)]],
        Field(min_length=1, max_length=100),
    ]
    | None = None,
    methods: Annotated[
        list[Annotated[str, Field(min_length=1)]],
        Field(min_length=1, max_length=100),
    ]
    | None = None,
    statuses: Annotated[
        list[Literal["ok", "error"]],
        Field(min_length=1, max_length=2),
    ]
    | None = None,
    trace_id: Annotated[str | None, Field(min_length=1)] = None,
    contains: Annotated[str | None, Field(min_length=1)] = None,
    since: Annotated[str | None, Field(min_length=1)] = None,
    until: Annotated[str | None, Field(min_length=1)] = None,
    compact: bool = True,
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    """Query sanitized local MCP/bridge audit events without running parsers."""
    return audit_log.query(
        event_types=event_types,
        tool_names=tool_names,
        methods=methods,
        statuses=statuses,
        trace_id=trace_id,
        contains=contains,
        since=since,
        until=until,
        compact=compact,
        offset=offset,
        limit=limit,
    )


@server.tool(
    annotations=ToolAnnotations(
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    )
)
def get_mcp_result(
    result_id: Annotated[str | None, Field(min_length=1)] = None,
    trace_id: Annotated[str | None, Field(min_length=1)] = None,
    bridge_request_id: Annotated[int | None, Field(ge=1)] = None,
) -> dict[str, Any]:
    """Retrieve one bounded sanitized structured MCP bridge result."""
    return audit_log.get_result(
        result_id=result_id,
        trace_id=trace_id,
        bridge_request_id=bridge_request_id,
    )


@server.tool(
    annotations=ToolAnnotations(
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    )
)
def query_mcp_result(
    result_id: Annotated[str | None, Field(min_length=1)] = None,
    trace_id: Annotated[str | None, Field(min_length=1)] = None,
    bridge_request_id: Annotated[int | None, Field(ge=1)] = None,
    item_path: Annotated[str | None, Field(min_length=1)] = None,
    where: Annotated[
        list[ResultFilterCondition],
        Field(max_length=20),
    ]
    | None = None,
    select: Annotated[
        list[Annotated[str, Field(min_length=1)]],
        Field(min_length=1, max_length=30),
    ]
    | None = None,
    sort_by: Annotated[str | None, Field(min_length=1)] = None,
    descending: bool = False,
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    """Filter, project, sort, and paginate a stored structured MCP result."""
    return audit_log.query_result(
        result_id=result_id,
        trace_id=trace_id,
        bridge_request_id=bridge_request_id,
        item_path=item_path,
        where=[item.model_dump() for item in where] if where is not None else None,
        select=select,
        sort_by=sort_by,
        descending=descending,
        offset=offset,
        limit=limit,
    )


@server.tool()
def get_project_memory(
    project_dir: Annotated[str | None, Field(min_length=1)] = None,
    document_path: Annotated[str | None, Field(min_length=1)] = None,
) -> dict[str, Any]:
    """Read visible engineering intent from one resolved CAD project."""
    return _project_memory_store(
        project_dir=project_dir,
        document_path=document_path,
    ).read()


@server.tool()
def list_toolsets() -> dict[str, Any]:
    """List available MCP toolsets and their exact tool memberships."""
    from walter_mcp.toolsets import toolset_membership

    return {"toolsets": toolset_membership()}


@server.tool(
    annotations=ToolAnnotations(
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    )
)
def query_project_memory(
    categories: Annotated[
        list[Literal["constraint", "decision", "note", "preference", "workflow"]],
        Field(min_length=1, max_length=5),
    ]
    | None = None,
    contains: Annotated[str | None, Field(min_length=1)] = None,
    since: Annotated[str | None, Field(min_length=1)] = None,
    until: Annotated[str | None, Field(min_length=1)] = None,
    project_dir: Annotated[str | None, Field(min_length=1)] = None,
    document_path: Annotated[str | None, Field(min_length=1)] = None,
    document_ref: Annotated[str | None, Field(min_length=1)] = None,
    part_ref: Annotated[str | None, Field(min_length=1)] = None,
    status: Literal["active", "superseded"] | None = None,
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    """Query bounded durable project, file, and part decisions."""
    return _project_memory_store(
        project_dir=project_dir,
        document_path=document_path,
    ).query(
        categories=categories,
        contains=contains,
        since=since,
        until=until,
        document_ref=document_ref,
        part_ref=part_ref,
        status=status,
        offset=offset,
        limit=limit,
    )


@server.tool()
def append_project_memory(
    category: Literal["constraint", "decision", "note", "preference", "workflow"],
    content: Annotated[str, Field(min_length=1, max_length=8_000)],
    document_ref: Annotated[str | None, Field(min_length=1)] = None,
    part_ref: Annotated[str | None, Field(min_length=1)] = None,
    supersedes: Annotated[str | None, Field(min_length=1)] = None,
    confirmation_token: Annotated[str | None, Field(min_length=1)] = None,
) -> dict[str, Any]:
    """Stage or confirm one active-document, non-DAG decision-log entry."""
    store, document_path, active_document_ref = _active_project_memory_target()
    resolved_ref = document_ref or active_document_ref
    resolved_part = normalize_part_ref(part_ref)
    resolved_supersedes = ProjectMemoryStore._validate_supersedes(supersedes)
    pending = {
        "category": category,
        "content": content,
        "document_path": document_path,
        "document_ref": resolved_ref,
        "part_ref": resolved_part,
        "supersedes": resolved_supersedes,
        "memory_path": str(store.path),
        "created_at": time.monotonic(),
    }
    if confirmation_token is None:
        token = str(uuid4())
        with _project_memory_confirmations_lock:
            expired = [
                key
                for key, value in _project_memory_confirmations.items()
                if time.monotonic() - value["created_at"]
                > _PROJECT_MEMORY_CONFIRMATION_TTL_SECONDS
            ]
            for key in expired:
                del _project_memory_confirmations[key]
            _project_memory_confirmations[token] = pending
        return {
            "status": "confirmation_required",
            "requires_engineer_confirmation": True,
            "active_document_path": document_path,
            "document_ref": resolved_ref,
            "part_ref": resolved_part,
            "supersedes": resolved_supersedes,
            "project_dir": str(store.root),
            "project_memory_path": str(store.path),
            "confirmation_token": token,
            "message": (
                f"Ask the engineer to confirm decision log path {store.path}. "
                "Do not append until the engineer explicitly approves this exact path."
            ),
        }
    with _project_memory_confirmations_lock:
        expected = _project_memory_confirmations.pop(confirmation_token, None)
    if expected is None:
        raise ProjectMemoryError(
            "Project memory confirmation is missing or expired; stage a new "
            "confirmation request"
        )
    if (
        time.monotonic() - expected["created_at"]
        > _PROJECT_MEMORY_CONFIRMATION_TTL_SECONDS
    ):
        raise ProjectMemoryError(
            "Project memory confirmation is expired; stage a new confirmation request"
        )
    if any(
        expected[key] != pending[key]
        for key in (
            "category",
            "content",
            "document_path",
            "document_ref",
            "part_ref",
            "supersedes",
            "memory_path",
        )
    ):
        raise ProjectMemoryError(
            "The active document or staged project-memory entry changed; request "
            "a new path confirmation"
        )
    return store.append(
        category,
        content,
        document_path=document_path,
        document_ref=resolved_ref,
        part_ref=resolved_part,
        supersedes=resolved_supersedes,
    )


@server.tool()
def get_verification_results(
    project_dir: Annotated[str | None, Field(min_length=1)] = None,
    document_path: Annotated[str | None, Field(min_length=1)] = None,
) -> dict[str, Any]:
    """Read verification results and latest matrix from one resolved CAD project."""
    return _verification_log_store(
        project_dir=project_dir,
        document_path=document_path,
    ).read()


@server.tool(
    annotations=ToolAnnotations(
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    )
)
def query_verification_results(
    check_types: Annotated[
        list[
            Literal[
                "geometry",
                "dfm",
                "fem",
                "export",
                "visual_qa",
                "reverse_engineering",
                "photo_compare",
                "custom",
            ]
        ],
        Field(min_length=1, max_length=8),
    ]
    | None = None,
    statuses: Annotated[
        list[Literal["pass", "fail", "warning", "blocked"]],
        Field(min_length=1, max_length=4),
    ]
    | None = None,
    document_ref: Annotated[str | None, Field(min_length=1)] = None,
    part_ref: Annotated[str | None, Field(min_length=1)] = None,
    state_revision: Annotated[int | None, Field(ge=0)] = None,
    contains: Annotated[str | None, Field(min_length=1)] = None,
    since: Annotated[str | None, Field(min_length=1)] = None,
    until: Annotated[str | None, Field(min_length=1)] = None,
    project_dir: Annotated[str | None, Field(min_length=1)] = None,
    document_path: Annotated[str | None, Field(min_length=1)] = None,
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    """Query bounded verification results by check type, status, file, part, and revision."""
    return _verification_log_store(
        project_dir=project_dir,
        document_path=document_path,
    ).query(
        check_types=check_types,
        statuses=statuses,
        document_ref=document_ref,
        part_ref=part_ref,
        state_revision=state_revision,
        contains=contains,
        since=since,
        until=until,
        offset=offset,
        limit=limit,
    )


@server.tool()
def record_verification_result(
    check_type: Literal[
        "geometry",
        "dfm",
        "fem",
        "export",
        "visual_qa",
        "reverse_engineering",
        "photo_compare",
        "custom",
    ],
    status: Literal["pass", "fail", "warning", "blocked"],
    summary: Annotated[str, Field(min_length=1, max_length=4_000)],
    part_ref: Annotated[str | None, Field(min_length=1)] = None,
    state_revision: Annotated[int | None, Field(ge=0)] = None,
    metrics: dict[str, Any] | None = None,
    defects: list[dict[str, Any]] | None = None,
    document_ref: Annotated[str | None, Field(min_length=1)] = None,
    source: Annotated[str, Field(min_length=1, max_length=120)] = "manual",
) -> dict[str, Any]:
    """Record one verification result for the active saved FCStd document."""
    document_path = _active_project_document_path()
    store = VerificationLogStore.for_document(document_path)
    resolved_ref = document_ref or normalize_document_ref(
        store.root,
        document_path=document_path,
    )
    return store.append(
        check_type=check_type,
        status=status,
        summary=summary,
        document_path=document_path,
        document_ref=resolved_ref,
        part_ref=part_ref,
        state_revision=state_revision,
        source=source,
        metrics=metrics,
        defects=defects,
    )


@server.tool()
def get_workbench_capabilities() -> dict[str, Any]:
    """Report native Assembly and SheetMetal capability without mutating FreeCAD."""
    return client.call("get_workbench_capabilities")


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
    return client.call(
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
    return client.call(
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


@server.tool()
def get_fem_capabilities() -> dict[str, Any]:
    """Report native FEM modules and Gmsh/CalculiX availability without mutation."""
    return client.call("get_fem_capabilities")


@server.tool()
def get_cam_capabilities() -> dict[str, Any]:
    """Report native CAM/Path workbench capability without mutating FreeCAD."""
    return client.call("get_cam_capabilities")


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
    return client.call(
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
    return client.call(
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
    return client.call(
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
    return client.call("inspect_cam_job", _params(job_name=job_name, doc_name=doc_name))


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
    return client.call(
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
    return client.call(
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
            ]
        ],
        Field(min_length=1, max_length=6),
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
    compact: bool = True,
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=200)] = 50,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Query bounded live DAG data and semantic engineering fields read-only."""
    return client.call(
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
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=500)] = 100,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Query bounded Face, Edge, and Vertex topology for native model references."""
    return client.call(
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
            offset=offset,
            limit=limit,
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
    result = client.call(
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


@server.tool()
def audit_geometry(
    object_names: Annotated[list[str], Field(min_length=1)],
    interference_threshold: Annotated[
        float,
        Field(ge=0, allow_inf_nan=False),
    ] = 0.05,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Audit native geometry validity and thresholded pairwise interference read-only."""
    result = client.call(
        "audit_geometry",
        _params(
            doc_name=doc_name,
            object_names=object_names,
            interference_threshold=interference_threshold,
        ),
    )
    if isinstance(result, dict):
        valid_geom = bool(result.get("valid_geometry", False))
        has_interference = bool(result.get("interference", False))
        pairs = result.get("pairs") if isinstance(result.get("pairs"), list) else []
        objects = result.get("objects") if isinstance(result.get("objects"), list) else []
        warnings = result.get("warnings") if isinstance(result.get("warnings"), list) else []
        defects: list[dict[str, Any]] = []
        for obj in objects:
            if isinstance(obj, dict) and obj.get("valid_geometry") is False:
                defects.append(
                    {
                        "severity": "major",
                        "target": str(obj.get("Name") or ""),
                        "message": "Invalid geometry or BOP check failure",
                    }
                )
        for pair in pairs:
            if isinstance(pair, dict) and pair.get("interference") is True:
                defects.append(
                    {
                        "severity": "major",
                        "target": f"{pair.get('first', '')} vs {pair.get('second', '')}",
                        "message": "Pairwise solid interference detected",
                        "measured": pair.get("common_volume"),
                        "expected": f"<= {interference_threshold}",
                    }
                )
        status = "pass" if valid_geom and not has_interference else "fail"
        collision_count = sum(
            1 for pair in pairs if isinstance(pair, dict) and pair.get("interference") is True
        )
        _auto_record_verification(
            result,
            check_type="geometry",
            status=status,
            summary=(
                f"Geometry audit on {len(object_names)} object(s): "
                f"valid={valid_geom}, interference={has_interference}, "
                f"collisions={collision_count}."
            ),
            part_ref=", ".join(object_names),
            source="auto:audit_geometry",
            metrics={
                "valid_geometry": valid_geom,
                "interference": has_interference,
                "object_count": len(objects) or len(object_names),
                "collision_count": collision_count,
                "warning_count": len(warnings),
                "interference_threshold": interference_threshold,
            },
            defects=defects[:50],
        )
    return result


def _round_dfm_numbers(value: Any, *, digits: int = 4) -> Any:
    if isinstance(value, float):
        return round(value, digits)
    if isinstance(value, list):
        return [_round_dfm_numbers(item, digits=digits) for item in value]
    if isinstance(value, dict):
        return {
            key: _round_dfm_numbers(item, digits=digits)
            for key, item in value.items()
        }
    return value


def _group_dfm_violations(
    violations: list[dict[str, Any]],
    *,
    max_examples: int = 3,
) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in violations:
        if not isinstance(item, dict):
            continue
        key = (str(item.get("code") or "UNKNOWN"), str(item.get("severity") or "error"))
        groups.setdefault(key, []).append(item)
    grouped: list[dict[str, Any]] = []
    for code, severity in sorted(groups):
        items = groups[(code, severity)]
        grouped.append(
            {
                "code": code,
                "severity": severity,
                "count": len(items),
                "object_names": sorted(
                    {str(v["object_name"]) for v in items if v.get("object_name")}
                ),
                "examples": [_round_dfm_numbers(v) for v in items[:max_examples]],
            }
        )
    return grouped


@server.tool()
def audit_dfm(
    object_names: Annotated[list[str], Field(min_length=1)],
    process: Literal["fdm", "sheet_metal", "cnc", "injection_molding"] = "fdm",
    vendor_profile: Literal["sendcutsend", "jlcpcb", "pcbway"] | None = None,
    min_wall_thickness: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 0.8,
    max_overhang_angle: Annotated[
        float,
        Field(ge=0, le=90, allow_inf_nan=False),
    ] = 45.0,
    min_bend_radius_factor: Annotated[
        float,
        Field(ge=0, allow_inf_nan=False),
    ] = 1.0,
    min_bend_feature_clearance: Annotated[
        float,
        Field(ge=0, allow_inf_nan=False),
    ] = 1.0,
    min_k_factor: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)] = 0.0,
    max_k_factor: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)] = 1.0,
    min_internal_corner_radius: Annotated[
        float,
        Field(ge=0, allow_inf_nan=False),
    ] = 1.0,
    max_tool_reach: Annotated[float, Field(ge=0, allow_inf_nan=False)] = 50.0,
    stock_object_name: Annotated[str | None, Field(min_length=1)] = None,
    stock_allowance: Annotated[
        float | None,
        Field(ge=0, allow_inf_nan=False),
    ] = None,
    fixture_object_names: Annotated[
        list[Annotated[str, Field(min_length=1)]] | None,
        Field(min_length=1),
    ] = None,
    tool_diameter: Annotated[
        float | None,
        Field(gt=0, allow_inf_nan=False),
    ] = None,
    holder_diameter: Annotated[
        float | None,
        Field(gt=0, allow_inf_nan=False),
    ] = None,
    tool_stickout: Annotated[
        float | None,
        Field(gt=0, allow_inf_nan=False),
    ] = None,
    tool_taper_angle: Annotated[
        float | None,
        Field(ge=0, le=89.999, allow_inf_nan=False),
    ] = None,
    tool_axis: Vector3Input | None = None,
    pull_direction: Vector3Input | None = None,
    min_draft_angle: Annotated[float, Field(ge=0, le=90, allow_inf_nan=False)] = 1.0,
    max_wall_thickness_ratio: Annotated[
        float,
        Field(gt=0, allow_inf_nan=False),
    ] = 1.5,
    lateral_toolpath_points: Annotated[
        list[Vector2Input] | None,
        Field(min_length=2),
    ] = None,
    interference_threshold: Annotated[
        float,
        Field(ge=0, allow_inf_nan=False),
    ] = 0.05,
    highlight: bool = False,
    compact: bool = True,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Audit native FDM, SheetMetal, or CNC DFM rules with exact sub-element highlighting."""
    process_params = {
        "fdm": {
            "min_wall_thickness": min_wall_thickness,
            "max_overhang_angle": max_overhang_angle,
        },
        "sheet_metal": {
            "min_bend_radius_factor": min_bend_radius_factor,
            "min_bend_feature_clearance": min_bend_feature_clearance,
            "min_k_factor": min_k_factor,
            "max_k_factor": max_k_factor,
        },
        "cnc": {
            "min_internal_corner_radius": min_internal_corner_radius,
            "max_tool_reach": max_tool_reach,
            "stock_object_name": stock_object_name,
            "stock_allowance": stock_allowance,
            "fixture_object_names": fixture_object_names,
            "tool_diameter": tool_diameter,
            "holder_diameter": holder_diameter,
            "tool_stickout": tool_stickout,
            "tool_taper_angle": tool_taper_angle,
            "tool_axis": tool_axis,
            "lateral_toolpath_points": lateral_toolpath_points,
        },
        "injection_molding": {
            "pull_direction": pull_direction,
            "min_draft_angle": min_draft_angle,
            "max_wall_thickness_ratio": max_wall_thickness_ratio,
        },
    }[process]
    result = client.call(
        "audit_dfm",
        _params(
            doc_name=doc_name,
            object_names=object_names,
            process=process,
            vendor_profile=vendor_profile,
            interference_threshold=interference_threshold,
            highlight=highlight,
            **process_params,
        ),
    )
    if isinstance(result, dict):
        is_valid = bool(result.get("valid", False))
        violations = result.get("violations") if isinstance(result.get("violations"), list) else []
        scope_limits = (
            result.get("scope_limitations")
            if isinstance(result.get("scope_limitations"), list)
            else []
        )
        geom = result.get("geometry") if isinstance(result.get("geometry"), dict) else {}
        geom_bad = (
            geom.get("valid_geometry") is False or geom.get("interference") is True
        )
        if is_valid:
            dfm_status = "pass"
        elif not violations and not geom_bad and scope_limits:
            dfm_status = "warning"
        else:
            dfm_status = "fail"
        defects: list[dict[str, Any]] = []
        for item in violations[:50]:
            if isinstance(item, dict):
                defect: dict[str, Any] = {
                    "severity": str(item.get("severity") or "major"),
                    "target": str(
                        item.get("sub_element")
                        or item.get("object_name")
                        or item.get("code")
                        or ""
                    ),
                    "message": str(item.get("message") or item.get("code") or "DFM violation"),
                }
                if item.get("measured") is not None:
                    defect["measured"] = item["measured"]
                if item.get("limit") is not None:
                    defect["expected"] = item["limit"]
                defects.append(defect)
        _auto_record_verification(
            result,
            check_type="dfm",
            status=dfm_status,
            summary=(
                f"DFM audit ({process}"
                + (f"/{vendor_profile}" if vendor_profile else "")
                + f"): {len(violations)} violation(s), {len(scope_limits)} scope limitation(s)."
            ),
            part_ref=", ".join(object_names),
            source="auto:audit_dfm",
            metrics={
                "process": process,
                "vendor_profile": vendor_profile,
                "violation_count": len(violations),
                "scope_limitation_count": len(scope_limits),
                "valid": is_valid,
            },
            defects=defects,
        )
        if isinstance(result.get("violations"), list):
            if compact:
                grouped = _group_dfm_violations(violations)
                compacted = dict(result)
                compacted["violations"] = grouped
                compacted["compact"] = True
                compacted["rule_count"] = len(grouped)
                if violations:
                    stored_id = get_last_result_id()
                    if stored_id is None:
                        stored_id = audit_log.store_result(
                            method="audit_dfm",
                            bridge_request_id=0,
                            result=result,
                        )
                    if stored_id is not None:
                        compacted["result_id"] = stored_id
                    if any(group["count"] > 3 for group in grouped):
                        compacted["hint"] = (
                            "Violations grouped by rule (top 3 examples/rule); "
                            "pass compact=false or call "
                            "query_mcp_result(result_id=..., item_path='violations') "
                            "for the full flat list."
                        )
                return compacted
            return {**result, "compact": False}
    return result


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
    return client.call(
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
    result = client.call(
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
    return client.call(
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
    return client.call(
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
    return client.call(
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
    return client.call(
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


@server.tool()
def get_selection(doc_name: str | None = None) -> dict[str, Any]:
    """Resolve native FreeCAD selection to object geometry and feature provenance."""
    return client.call("get_selection", _params(doc_name=doc_name))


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
    stage_for_oscar: bool = False,
    return_images: bool | None = None,
) -> list[Any]:
    """Capture native FreeCAD views, optionally staging PNGs for O.S.C.A.R. without images."""
    method = "capture_viewport_asset" if output_dir is not None else "capture_viewport"
    result = client.call(
        method,
        _params(
            doc_name=doc_name,
            views=views if views is not None else ["iso"],
            display_mode=display_mode,
            clip_plane=clip_plane,
            resolution=resolution if resolution is not None else [1024, 768],
            output_dir=output_dir,
            overwrite=overwrite if output_dir is not None else None,
            frame_object_name=frame_object_name,
        ),
    )
    images = result.pop("images")
    if stage_for_oscar and output_dir is None:
        _stage_viewport_images_for_oscar(images)
    result["images"] = [
        {key: value for key, value in image.items() if key != "data_base64"} for image in images
    ]
    include_images = (
        (not stage_for_oscar and output_dir is None)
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
    return client.call(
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
    return client.call(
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
    return client.call(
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
    return client.call(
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
    return client.call(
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
    return client.call(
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
    """Set one existing FreeCAD property by value, expression, or object reference."""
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
    return client.call("set_object_property", params)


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
    return client.call(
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
    return client.call(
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
    return client.call(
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
    return client.call(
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
    return client.call(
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
    return client.call(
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
    return client.call(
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


@server.tool()
def add_pattern(
    body_name: str,
    original_name: str,
    expected_revision: Annotated[int, Field(ge=0)],
    pattern_type: Literal["linear", "polar"] = "linear",
    object_name: str = "Pattern",
    label: str = "WALTER Pattern",
    occurrences: Annotated[int, Field(ge=2)] = 2,
    axis_name: Literal["X_Axis", "Y_Axis", "Z_Axis"] = "X_Axis",
    length: Annotated[float | None, Field(gt=0)] = None,
    length_expression: str | None = None,
    angle: Annotated[float | None, Field(gt=0, le=360)] = None,
    angle_expression: str | None = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create one native linear or polar PartDesign pattern from an existing feature."""
    return client.call(
        "add_pattern",
        _params(
            expected_revision=expected_revision,
            body_name=body_name,
            original_name=original_name,
            pattern_type=pattern_type,
            object_name=object_name,
            label=label,
            occurrences=occurrences,
            axis_name=axis_name,
            length=length,
            length_expression=length_expression,
            angle=angle,
            angle_expression=angle_expression,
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
    return client.call(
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
    hole_depth: Annotated[float, Field(gt=0)],
    countersink_depth: Annotated[float, Field(gt=0)],
    expected_revision: Annotated[int, Field(ge=0)],
    object_name: str = "CountersunkHoles",
    support_sub_element: str | None = None,
    allow_generated_face: bool = False,
    hole_diameter_expression: str | None = Field(default=None, min_length=1),
    countersink_diameter_expression: str | None = Field(default=None, min_length=1),
    hole_depth_expression: str | None = Field(default=None, min_length=1),
    countersink_depth_expression: str | None = Field(default=None, min_length=1),
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create native fully constrained hole and countersink Pocket pairs as one transaction."""
    return client.call(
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
            hole_diameter_expression=hole_diameter_expression,
            countersink_diameter_expression=countersink_diameter_expression,
            hole_depth_expression=hole_depth_expression,
            countersink_depth_expression=countersink_depth_expression,
            doc_name=doc_name,
        ),
    )


@server.tool()
def create_assembly(
    expected_revision: Annotated[int, Field(ge=0)],
    object_name: str = "Assembly",
    label: str = "WALTER Assembly",
    joint_group_name: str = "Joints",
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create a native FreeCAD Assembly and its JointGroup."""
    return client.call(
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
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Link one existing native component into a FreeCAD Assembly."""
    return client.call(
        "add_assembly_component",
        _params(
            expected_revision=expected_revision,
            assembly_name=assembly_name,
            component_name=component_name,
            object_name=object_name,
            label=label,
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
    return client.call(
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
    return client.call(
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
    return client.call(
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
    return client.call(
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
def execute_freecad_python(
    code: Annotated[str, Field(min_length=1, max_length=65536)],
    reason: Annotated[str, Field(min_length=1)],
    expected_revision: Annotated[int, Field(ge=0)],
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Run engineer-supplied restricted Python; AI agents must not generate it."""
    return client.call(
        "execute_freecad_python",
        _params(
            expected_revision=expected_revision,
            code=code,
            reason=reason,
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
    return client.call(
        "cleanup_model_tree",
        _params(
            expected_revision=expected_revision,
            hide_object_names=hide_object_names,
            delete_object_names=delete_object_names,
            doc_name=doc_name,
        ),
    )


@server.tool()
def search_reusable_tools(
    query: str = "",
    category: Literal["modeling", "analysis", "dfm", "export", "inspection"] | None = None,
) -> dict[str, Any]:
    """Search stable local W.A.L.T.E.R. tools before writing custom Python."""
    return client.call(
        "search_reusable_tools",
        _params(
            query=query,
            category=category,
        ),
    )


@server.tool()
def search_engineering_knowledge(
    query: Annotated[str, Field(min_length=1, max_length=8_000)],
    process: Literal["fdm", "cnc", "sheetmetal", "general"] | None = None,
    category: Literal[
        "clearance",
        "fasteners",
        "wall_thickness",
        "bend_rules",
        "surface",
    ]
    | None = None,
    limit: Annotated[int, Field(ge=1, le=50)] = 5,
    project_dir: Annotated[str | None, Field(min_length=1)] = None,
    document_path: Annotated[str | None, Field(min_length=1)] = None,
    document_ref: Annotated[str | None, Field(min_length=1)] = None,
    scope: Literal["global", "project"] = "global",
) -> list[dict[str, Any]]:
    """Search global knowledge and optional visible project memory with provenance."""
    if scope == "project" and project_dir is None and document_path is None:
        inspection = client.call("inspect_document")
        document_path = inspection.get("file_path")
        if not isinstance(document_path, str) or not document_path.strip():
            raise ProjectMemoryError(
                "A saved active FCStd document or explicit project_dir is required "
                "for project-scoped knowledge search"
            )
    return search_local_engineering_knowledge(
        query,
        process=process,
        category=category,
        limit=limit,
        project_dir=project_dir,
        document_path=document_path,
        document_ref=document_ref,
        scope=scope,
    )


@server.tool()
def record_engineering_lesson(
    title: Annotated[str, Field(min_length=1, max_length=8_000)],
    process: Literal["fdm", "cnc", "sheetmetal", "general"],
    material: Annotated[str, Field(min_length=1, max_length=8_000)],
    lesson: Annotated[str, Field(min_length=1, max_length=8_000)],
    tags: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=80)]],
        Field(max_length=16),
    ]
    | None = None,
    project_dir: Annotated[str | None, Field(min_length=1)] = None,
    document_path: Annotated[str | None, Field(min_length=1)] = None,
    document_ref: Annotated[str | None, Field(min_length=1)] = None,
    scope: Literal["global", "project"] = "global",
) -> dict[str, Any]:
    """Persist one validated lesson in global or project-scoped memory."""
    if scope == "project" and project_dir is None and document_path is None:
        inspection = client.call("inspect_document")
        document_path = inspection.get("file_path")
        if not isinstance(document_path, str) or not document_path.strip():
            raise ProjectMemoryError(
                "A saved active FCStd document or explicit project_dir is required "
                "before recording a project lesson"
            )
    if scope == "project" and project_dir is None and document_path is None:
        raise ProjectMemoryError(
            "project_dir or document_path is required before recording a project lesson"
        )
    return record_local_engineering_lesson(
        title=title,
        process=process,
        material=material,
        lesson=lesson,
        tags=tags,
        project_dir=project_dir,
        document_path=document_path,
        document_ref=document_ref,
        scope=scope,
    )


@server.tool()
def run_reusable_tool(
    tool_id: Annotated[str, Field(min_length=1, pattern=r"^[a-z][a-z0-9_-]*$")],
    params: dict[str, Any],
    expected_revision: Annotated[int, Field(ge=0)],
    timeout_seconds: Annotated[
        float,
        Field(ge=1, le=235, allow_inf_nan=False),
    ] = 60.0,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Run one stable native tool inside the standard atomic FreeCAD transaction."""
    return client.call(
        "run_reusable_tool",
        _params(
            expected_revision=expected_revision,
            tool_id=tool_id,
            params=params,
            doc_name=doc_name,
        ),
        timeout=min(240.0, timeout_seconds + 5.0),
    )


_READ_ONLY_TOOL_NAMES = {
    "bridge_hello",
    "get_request_status",
    "get_background_job_status",
    "get_agent_status",
    "set_agent_status",
    "get_mcp_audit_summary",
    "query_mcp_audit",
    "get_mcp_result",
    "query_mcp_result",
    "get_project_memory",
    "query_project_memory",
    "get_verification_results",
    "query_verification_results",
    "get_workbench_capabilities",
    "get_fem_capabilities",
    "get_cam_capabilities",
    "inspect_cam_job",
    "inspect_document",
    "query_document",
    "query_sub_elements",
    "audit_geometry",
    "audit_dfm",
    "get_selection",
    "search_reusable_tools",
    "search_engineering_knowledge",
    "list_toolsets",
}
_EXTERNAL_SIDE_EFFECT_TOOL_NAMES = {
    "open_document",
    "activate_document",
    "create_document",
    "save_document_as",
    "append_project_memory",
    "record_verification_result",
    "record_engineering_lesson",
    "export_manufacturing",
    "export_semantic_snapshot",
    "capture_viewport",
    "export_techdraw_pdf",
    "slice_for_3d_printing",
    "export_gcode",
}
_IDEMPOTENT_TOOL_NAMES = _READ_ONLY_TOOL_NAMES | {
    "activate_document",
    "export_semantic_snapshot",
    "set_agent_status",
    "cancel_background_job",
}
_POTENTIALLY_DESTRUCTIVE_TOOL_NAMES = {
    "cancel_background_job",
    "create_document",
    "save_document_as",
    "append_project_memory",
    "record_verification_result",
    "export_manufacturing",
    "export_semantic_snapshot",
    "resize_box",
    "cleanup_model_tree",
    "set_parameter",
    "set_object_property",
    "execute_freecad_python",
    "run_fem_analysis",
    "run_reusable_tool",
    "capture_viewport",
    "export_techdraw_pdf",
    "slice_for_3d_printing",
    "create_cam_job",
    "add_cam_toolbit",
    "add_cam_operation",
    "export_gcode",
    "add_fastener",
    "add_fastener_to_holes",
}

for registered_tool in server._tool_manager._tools.values():
    registered_tool.annotations = ToolAnnotations(
        read_only_hint=registered_tool.name in _READ_ONLY_TOOL_NAMES,
        destructive_hint=registered_tool.name in _POTENTIALLY_DESTRUCTIVE_TOOL_NAMES,
        idempotent_hint=registered_tool.name in _IDEMPOTENT_TOOL_NAMES,
        open_world_hint=registered_tool.name in _EXTERNAL_SIDE_EFFECT_TOOL_NAMES,
    )
    registered_tool.fn_metadata.arg_model.model_config = ConfigDict(
        extra="forbid",
        arbitrary_types_allowed=True,
    )
    registered_tool.fn_metadata.arg_model.model_rebuild(force=True)
    registered_tool.parameters["additionalProperties"] = False

_ALL_TOOL_NAMES = frozenset(server._tool_manager._tools)


def configure_toolsets(toolsets: str | None = None) -> set[str]:
    """Remove tools outside the requested profiles."""
    if _MCP_ROLE is not None and _MCP_ROLE.toolset is not None:
        selected = set(ROLE_TOOLSETS[_MCP_ROLE.toolset])
        for name in list(server._tool_manager._tools):
            if name not in selected:
                server.remove_tool(name)
        return selected
    raw = toolsets if toolsets is not None else os.environ.get("WALTER_TOOLSETS")
    selected = resolve_toolsets("all" if raw is None else raw)
    for name in list(server._tool_manager._tools):
        if name not in selected:
            server.remove_tool(name)
    return selected


# Apply environment filtering once on module import for stdio launchers.
configure_toolsets()


def main(toolsets: str | None = None) -> None:
    if toolsets is not None:
        configure_toolsets(toolsets)
    server.run("stdio")


if __name__ == "__main__":
    main()
