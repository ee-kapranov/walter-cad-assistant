"""Strict, thin MCP tools that proxy to the in-process bridge."""

from __future__ import annotations

import json
import os
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import UnexpectedToolError
from mcp.server.mcpserver.tools.tool_manager import ToolError
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import ConfigDict

from knowledge.index import (  # noqa: F401
    record_engineering_lesson as record_local_engineering_lesson,
)
from knowledge.index import (  # noqa: F401
    search_engineering_knowledge as search_local_engineering_knowledge,
)
from walter_mcp.audit import (
    AuditMiddleware,
    audit_log,
    get_last_result_id,
    reset_last_result_id,
    set_last_result_id,
)
from walter_mcp.client import WalterClient, WalterClientError
from walter_mcp.project_handoff import (  # noqa: F401
    ProjectHandoffError,
    ProjectHandoffStore,
)
from walter_mcp.project_memory import (
    ProjectMemoryError,
)
from walter_mcp.toolsets import (
    ROLE_TOOLSETS,
    get_role_profile,
    normalize_agent_identifier,
    resolve_toolsets,
)

_MCP_ROLE_ID = os.environ.get("WALTER_MCP_ROLE") or os.environ.get("WALTER_SWARM_ROLE")
_MCP_ROLE = get_role_profile(_MCP_ROLE_ID) if _MCP_ROLE_ID else None
_RAW_AGENT_NAME = os.environ.get("WALTER_AGENT_NAME")
_MCP_AGENT_NAME = (
    normalize_agent_identifier(_RAW_AGENT_NAME)
    if _RAW_AGENT_NAME
    else (_MCP_ROLE_ID or "direct")
)
audit_log.set_agent_identity(
    agent_role=_MCP_ROLE_ID,
    agent_name=_MCP_AGENT_NAME,
)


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
        if minified == text_block.text:
            return result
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
    version="1.0.0",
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
        "query_document (type_id_contains, name_patterns, shape_fields, "
        "sketch_summary, sketch_dimensions, only_with_expressions, or queries=[...] "
        "to batch multiple documents or field sets in one call; mutating write tools "
        "return shape_summary directly so avoid redundant post-write query_document "
        "calls), query_sub_elements (with x_range/y_range/z_range and "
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
        "Before multi-step or resumed project work, call get_project_memory, "
        "get_project_handoff, and get_verification_results and use durable entries as "
        "project-specific constraints, decisions, handoff context "
        "(walter_docs/handoff.json, HANDOFF.md), and verification history. "
        "Before ending a session, switching agents, or resetting context, save portable "
        "working state with save_project_handoff so any assistant can resume from "
        "<project_root>/walter_docs/HANDOFF.md. Never read, list, search, or inspect "
        "host-specific AI chat transcripts or client brain directories (such as "
        "~/.gemini/antigravity*/brain/, transcript*.jsonl, ~/.claude/, ~/.codex/, or "
        "~/.cursor/) to recall prior sessions; all portable cross-session and "
        "cross-agent project context belongs in <project_root>/walter_docs/. "
        "After an engineer confirms a durable project, file, or part decision, "
        "record it directly with "
        "append_project_memory (with optional part_ref and supersedes) against the active saved "
        ".FCStd document; "
        "never use a project directory from the MCP working directory. Never store "
        "secrets, credentials, transient chat, or numbered FreeCAD feature-tree object IDs "
        "that belong in part_ref or the live FreeCAD document. "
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
        "brep_local_clearance, audit_dfm) before taking screenshots. "
        "Visual-Triggers-Math contract: oscar.analyze_model_renders returns "
        "evidence_scope=\"2d_raster_advisory\" with requires_brep_verification=true; "
        "it is advisory only, MUST always trigger an OpenCASCADE B-Rep check "
        "(brep_local_clearance on the suspected 3D region/section plane and/or "
        "audit_geometry), MUST never serve as a 3D geometric verdict, and MUST never "
        "be dismissed via global BoundBox equality. "
        "If the bridge is unavailable or the document is in edit mode, stop and tell "
        "the engineer to start the W.A.L.T.E.R. bridge or finish the FreeCAD task panel."
    ),
)
client = WalterClient(
    session_mode=(
        "read_only"
        if _MCP_ROLE is not None and _MCP_ROLE.access_mode == "read_only"
        else "write"
    ),
    agent_role=_MCP_ROLE_ID,
    agent_name=_MCP_AGENT_NAME,
)


from walter_mcp.schemas import (  # noqa: E402,F401
    AngleConstraint,
    ArcGeometry,
    AssemblyReferenceInput,
    BridgeHelloResponse,
    CircleGeometry,
    ClipPlaneInput,
    CoincidentConstraint,
    ConstraintInput,
    DiameterConstraint,
    DistanceXConstraint,
    DistanceYConstraint,
    FemForceLoad,
    FemLoadInput,
    FemPressureLoad,
    FixConstraint,
    GeometryInput,
    HorizontalConstraint,
    LengthConstraint,
    LineGeometry,
    ObjectPropertyReference,
    ParameterInput,
    PointGeometry,
    RadiusConstraint,
    RequestStatusResponse,
    ResultFilterCondition,
    SliceZBandInput,
    TangentConstraint,
    Vector2Input,
    Vector3Input,
    VerticalConstraint,
    _params,
)
from walter_mcp.tools import (  # noqa: E402,F401
    analysis as _tools_analysis,
)
from walter_mcp.tools._helpers import (  # noqa: E402,F401
    _active_project_document_path,
    _active_project_memory_target,
    _auto_record_fem_result,
    _auto_record_verification,
    _project_memory_store,
    _verification_log_store,
)
from walter_mcp.tools.analysis import (  # noqa: E402,F401
    _group_dfm_violations,
    _round_dfm_numbers,
    audit_dfm,
    audit_geometry,
    brep_local_clearance,
)
from walter_mcp.tools.cam_fem import (  # noqa: E402,F401
    add_cam_operation,
    add_cam_toolbit,
    create_cam_job,
    export_gcode,
    get_cam_capabilities,
    get_fem_capabilities,
    inspect_cam_job,
    run_fem_analysis,
)
from walter_mcp.tools.core import (  # noqa: E402,F401
    activate_document,
    bridge_hello,
    cancel_background_job,
    create_document,
    execute_freecad_python,
    get_agent_status,
    get_background_job_status,
    get_request_status,
    get_selection,
    get_workbench_capabilities,
    list_toolsets,
    open_document,
    run_reusable_tool,
    save_document_as,
    search_reusable_tools,
    set_agent_status,
)
from walter_mcp.tools.export import (  # noqa: E402,F401
    _oscar_handoff_dir,
    _stage_viewport_images_for_oscar,
    capture_viewport,
    create_techdraw_page,
    export_manufacturing,
    export_robotics_model,
    export_semantic_snapshot,
    export_techdraw_pdf,
    slice_for_3d_printing,
)
from walter_mcp.tools.memory_audit import (  # noqa: E402,F401
    append_project_memory,
    get_mcp_audit_summary,
    get_mcp_result,
    get_project_handoff,
    get_project_memory,
    get_verification_results,
    query_mcp_audit,
    query_mcp_result,
    query_project_memory,
    query_verification_results,
    record_engineering_lesson,
    record_verification_result,
    save_project_handoff,
    search_engineering_knowledge,
)
from walter_mcp.tools.modeling import (  # noqa: E402,F401
    add_countersunk_hole_pattern,
    add_datum_plane,
    add_dressup,
    add_loft,
    add_pad,
    add_pattern,
    add_pocket,
    add_revolution,
    add_sketch_geometry_and_constraints,
    attach_reference_image,
    cleanup_model_tree,
    create_body,
    create_box,
    create_sketch,
    create_varset,
    resize_box,
    set_object_property,
    set_parameter,
)
from walter_mcp.tools.modeling_workbenches import (  # noqa: E402,F401
    add_assembly_component,
    add_assembly_joint,
    add_fastener,
    add_fastener_to_holes,
    add_sheetmetal_base_wall,
    add_sheetmetal_bend,
    create_assembly,
    unfold_sheetmetal,
)
from walter_mcp.tools.query import (  # noqa: E402,F401
    inspect_document,
    query_document,
    query_sub_elements,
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
    "get_project_handoff",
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
    "brep_local_clearance",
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
    "save_project_handoff",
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
    "save_project_handoff",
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
