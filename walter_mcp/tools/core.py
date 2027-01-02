"""Core session, document lifecycle, status, and reusable-tool MCP tools."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field

from walter_mcp import server as _srv
from walter_mcp.schemas import (
    BridgeHelloResponse,
    CoordinateSpace,
    RequestStatusResponse,
    _params,
)
from walter_mcp.server import server
from walter_mcp.tools._helpers import (
    _auto_record_assembly_skeleton_verification,
    _auto_record_fem_result,
    _auto_record_stl_slice_verification,
)


@server.tool()
def bridge_hello() -> BridgeHelloResponse:
    """Check W.A.L.T.E.R. connectivity, protocol compatibility, and active document state."""
    return BridgeHelloResponse.model_validate(_srv.client.call("walter.hello"))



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
        return _srv.client.call("create_document", params, timeout=190.0)
    return _srv.client.call("create_document", params)



@server.tool()
def save_document_as(
    output_path: Annotated[str, Field(min_length=1)],
    expected_revision: Annotated[int, Field(ge=0)],
    overwrite: bool = False,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Save the live FreeCAD document to an audited .FCStd path as one transaction."""
    return _srv.client.call(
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
    """Open and activate an FCStd (relative to active doc); promotes PartialDocs in place."""
    return _srv.client.call("open_document", _params(file_path=file_path))



@server.tool()
def activate_document(
    doc_name: Annotated[str, Field(min_length=1)],
    load_partial: bool = True,
) -> dict[str, Any]:
    """Activate an open document; promotes PartialDocs when load_partial is true."""
    return _srv.client.call(
        "activate_document",
        _params(doc_name=doc_name, load_partial=load_partial),
    )



@server.tool()
def get_request_status(request_id: Annotated[str, Field(min_length=1)]) -> RequestStatusResponse:
    """Return the authoritative bridge journal state for one mutating request."""
    return RequestStatusResponse.model_validate(
        _srv.client.call("walter.get_request_status", {"request_id": request_id})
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
    return _srv.client.call(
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
    return _srv.client.call("get_agent_status")



@server.tool()
def get_background_job_status(
    job_id: Annotated[str, Field(min_length=1)],
) -> dict[str, Any]:
    """Return the bounded status of one isolated background job."""
    result = _srv.client.call("get_background_job_status", {"job_id": job_id})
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
    return _srv.client.call("cancel_background_job", {"job_id": job_id})



@server.tool()
def list_toolsets() -> dict[str, Any]:
    """List available MCP toolsets and their exact tool memberships."""
    from walter_mcp.toolsets import toolset_membership

    return {"toolsets": toolset_membership()}



@server.tool()
def get_workbench_capabilities() -> dict[str, Any]:
    """Report native Assembly and SheetMetal capability without mutating FreeCAD."""
    return _srv.client.call("get_workbench_capabilities")



@server.tool()
def get_selection(
    doc_name: str | None = None,
    coordinate_space: CoordinateSpace = "object_shape",
) -> dict[str, Any]:
    """Resolve native FreeCAD selection to object geometry and feature provenance."""
    return _srv.client.call(
        "get_selection",
        _params(
            doc_name=doc_name,
            coordinate_space=(
                coordinate_space if coordinate_space != "object_shape" else None
            ),
        ),
    )



@server.tool()
def search_reusable_tools(
    query: str = "",
    category: Literal["modeling", "analysis", "dfm", "export", "inspection"] | None = None,
) -> dict[str, Any]:
    """Search stable local W.A.L.T.E.R. tools before writing custom Python."""
    return _srv.client.call(
        "search_reusable_tools",
        _params(
            query=query,
            category=category,
        ),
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
    result = _srv.client.call(
        "run_reusable_tool",
        _params(
            expected_revision=expected_revision,
            tool_id=tool_id,
            params=params,
            doc_name=doc_name,
        ),
        timeout=min(240.0, timeout_seconds + 5.0),
    )
    if (
        tool_id == "stl_slice_inspector"
        and params.get("record_verification") is True
        and isinstance(result, dict)
    ):
        _auto_record_stl_slice_verification(result, tool_params=params)
    if (
        tool_id == "assembly_skeleton_audit"
        and params.get("record_verification") is True
        and isinstance(result, dict)
    ):
        _auto_record_assembly_skeleton_verification(result, tool_params=params)
    return result



@server.tool()
def execute_freecad_python(
    code: Annotated[str, Field(min_length=1, max_length=65536)],
    reason: Annotated[str, Field(min_length=1)],
    expected_revision: Annotated[int, Field(ge=0)],
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Run engineer-supplied restricted Python; AI agents must not generate it."""
    return _srv.client.call(
        "execute_freecad_python",
        _params(
            expected_revision=expected_revision,
            code=code,
            reason=reason,
            doc_name=doc_name,
        ),
    )

