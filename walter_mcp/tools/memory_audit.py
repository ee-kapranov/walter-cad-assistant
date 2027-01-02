"""Audit log, result query, project memory, verification, and knowledge tools."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.types import ToolAnnotations
from pydantic import Field

from walter_bridge.project import normalize_document_ref
from walter_mcp import server as _srv
from walter_mcp.project_handoff import ProjectHandoffStore
from walter_mcp.project_memory import ProjectMemoryError, ProjectMemoryStore, normalize_part_ref
from walter_mcp.schemas import (
    ProjectMemoryEntryInput,
    ResultFilterCondition,
)
from walter_mcp.server import server
from walter_mcp.tools._helpers import (
    _active_document_context,
    _active_project_document_path,
    _active_project_memory_target,
    _project_handoff_store,
    _project_memory_store,
    _verification_log_store,
)
from walter_mcp.verification_log import VerificationLogStore


@server.tool()
def get_mcp_audit_summary(
    limit: Annotated[int, Field(ge=1, le=500)] = 50,
) -> dict[str, Any]:
    """Summarize the local MCP/bridge audit trail without exposing payload contents."""
    return _srv.audit_log.summary(limit=limit)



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
    agent_names: Annotated[
        list[Annotated[str, Field(min_length=1)]],
        Field(min_length=1, max_length=100),
    ]
    | None = None,
    agent_roles: Annotated[
        list[Annotated[str, Field(min_length=1)]],
        Field(min_length=1, max_length=100),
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
    return _srv.audit_log.query(
        event_types=event_types,
        tool_names=tool_names,
        methods=methods,
        statuses=statuses,
        agent_names=agent_names,
        agent_roles=agent_roles,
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
    return _srv.audit_log.get_result(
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
    return _srv.audit_log.query_result(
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
    category: Literal["constraint", "decision", "note", "preference", "workflow"] | None = None,
    content: Annotated[str, Field(min_length=1, max_length=8_000)] | None = None,
    entries: Annotated[
        list[ProjectMemoryEntryInput],
        Field(min_length=1, max_length=50),
    ]
    | None = None,
    document_ref: Annotated[str | None, Field(min_length=1)] = None,
    part_ref: Annotated[str | None, Field(min_length=1)] = None,
    supersedes: Annotated[str | None, Field(min_length=1)] = None,
    confirmation_token: Annotated[str | None, Field(min_length=1)] = None,
    project_dir: Annotated[str | None, Field(min_length=1)] = None,
    document_path: Annotated[str | None, Field(min_length=1)] = None,
) -> dict[str, Any]:
    """Append one or a batch of engineer-confirmed, non-DAG decision entries."""
    del confirmation_token  # Retained as an optional parameter for backward compatibility.
    if entries is not None:
        if category is not None or content is not None:
            raise ProjectMemoryError(
                "Pass either (category, content) or entries, not both"
            )
        store, resolved_document_path, active_document_ref = _active_project_memory_target(
            project_dir=project_dir,
            document_path=document_path,
        )
        appended = store.append_many(
            [item.model_dump() for item in entries],
            document_path=resolved_document_path,
            default_document_ref=document_ref or active_document_ref,
        )
        return {
            **appended,
            "active_document_path": resolved_document_path,
            "project_dir": str(store.root),
            "project_memory_path": str(store.path),
        }
    if category is None or content is None:
        raise ProjectMemoryError(
            "Both category and content are required when entries is not provided"
        )
    store, resolved_document_path, active_document_ref = _active_project_memory_target(
        project_dir=project_dir,
        document_path=document_path,
    )
    resolved_ref = document_ref or active_document_ref
    resolved_part = normalize_part_ref(part_ref)
    resolved_supersedes = ProjectMemoryStore._validate_supersedes(supersedes)
    appended = store.append(
        category,
        content,
        document_path=resolved_document_path,
        document_ref=resolved_ref,
        part_ref=resolved_part,
        supersedes=resolved_supersedes,
    )
    return {
        **appended,
        "active_document_path": resolved_document_path,
        "project_dir": str(store.root),
        "project_memory_path": str(store.path),
    }



@server.tool()
def get_project_handoff(
    project_dir: Annotated[str | None, Field(min_length=1)] = None,
    document_path: Annotated[str | None, Field(min_length=1)] = None,
) -> dict[str, Any]:
    """Read the portable cross-session project handoff from walter_docs/handoff.json."""
    return _project_handoff_store(
        project_dir=project_dir,
        document_path=document_path,
    ).read()


@server.tool()
def save_project_handoff(
    goal: Annotated[str, Field(min_length=1, max_length=2_000)],
    completed: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=500)]],
        Field(max_length=50),
    ]
    | None = None,
    in_progress: Annotated[str | None, Field(min_length=1, max_length=2_000)] = None,
    next_steps: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=500)]],
        Field(max_length=50),
    ]
    | None = None,
    open_questions: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=500)]],
        Field(max_length=50),
    ]
    | None = None,
    active_files: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=260)]],
        Field(max_length=50),
    ]
    | None = None,
    document_ref: Annotated[str | None, Field(min_length=1)] = None,
    state_revision: Annotated[int | None, Field(ge=0)] = None,
    audit_revision: Annotated[int | None, Field(ge=0)] = None,
    live_revision: Annotated[int | None, Field(ge=0)] = None,
    project_dir: Annotated[str | None, Field(min_length=1)] = None,
    document_path: Annotated[str | None, Field(min_length=1)] = None,
    agent: Annotated[str, Field(min_length=1, max_length=120)] = "walter",
) -> dict[str, Any]:
    """Save portable cross-session handoff state into the active project's walter_docs/."""
    resolved_live_rev = live_revision
    resolved_doc_path = document_path
    if project_dir is None and document_path is None:
        resolved_doc_path, bridge_live_rev = _active_document_context()
        if resolved_live_rev is None:
            resolved_live_rev = bridge_live_rev
        store = ProjectHandoffStore.for_document(resolved_doc_path)
    else:
        store = _project_handoff_store(
            project_dir=project_dir,
            document_path=document_path,
        )
    resolved_ref = document_ref or normalize_document_ref(
        store.root,
        document_path=resolved_doc_path,
    )
    return store.save(
        goal=goal,
        completed=completed,
        in_progress=in_progress,
        next_steps=next_steps,
        open_questions=open_questions,
        active_files=active_files,
        document_path=resolved_doc_path,
        document_ref=resolved_ref,
        state_revision=state_revision,
        audit_revision=audit_revision,
        live_revision=resolved_live_rev,
        agent=agent,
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
    project_dir: Annotated[str | None, Field(min_length=1)] = None,
    document_path: Annotated[str | None, Field(min_length=1)] = None,
    source: Annotated[str, Field(min_length=1, max_length=120)] = "manual",
) -> dict[str, Any]:
    """Record one verification result for the active saved FCStd document."""
    if project_dir is None and document_path is None:
        resolved_doc_path: str | None = _active_project_document_path()
        store = VerificationLogStore.for_document(resolved_doc_path)
    else:
        resolved_doc_path = document_path
        store = _verification_log_store(
            project_dir=project_dir,
            document_path=document_path,
        )
    resolved_ref = document_ref or normalize_document_ref(
        store.root,
        document_path=resolved_doc_path,
    )
    return store.append(
        check_type=check_type,
        status=status,
        summary=summary,
        document_path=resolved_doc_path,
        document_ref=resolved_ref,
        part_ref=part_ref,
        state_revision=state_revision,
        source=source,
        metrics=metrics,
        defects=defects,
    )



@server.tool()
def search_engineering_knowledge(
    query: Annotated[str, Field(min_length=1, max_length=8_000)],
    process: Literal[
        "fdm",
        "cnc",
        "sheetmetal",
        "sla",
        "mjf",
        "injection_molding",
        "finishing",
        "general",
    ]
    | None = None,
    category: Literal[
        "clearance",
        "fasteners",
        "wall_thickness",
        "bend_rules",
        "surface",
        "materials",
        "tolerances_fits",
        "overhangs_bridging",
        "draft_molding",
        "coating_finishing",
    ]
    | None = None,
    limit: Annotated[int, Field(ge=1, le=50)] = 5,
    project_dir: Annotated[str | None, Field(min_length=1)] = None,
    document_path: Annotated[str | None, Field(min_length=1)] = None,
    document_ref: Annotated[str | None, Field(min_length=1)] = None,
    scope: Literal["global", "project"] = "global",
    kind: Literal[
        "anti_pattern",
        "manufacturing_profile",
        "golden_recipe",
        "knowledge_card",
        "lesson",
        "reference_doc",
        "domain_profile",
        "project_memory",
        "verification_result",
        "project_handoff",
        "project_doc",
    ]
    | None = None,
) -> list[dict[str, Any]]:
    """Search global knowledge and optional visible project memory with provenance."""
    if scope == "project" and project_dir is None and document_path is None:
        try:
            document_path = _active_project_document_path()
        except ProjectMemoryError as exc:
            raise ProjectMemoryError(
                "A saved active FCStd document or explicit project_dir is required "
                "for project-scoped knowledge search"
            ) from exc
    return _srv.search_local_engineering_knowledge(
        query,
        process=process,
        category=category,
        limit=limit,
        project_dir=project_dir,
        document_path=document_path,
        document_ref=document_ref,
        scope=scope,
        kind=kind,
    )



@server.tool()
def record_engineering_lesson(
    title: Annotated[str, Field(min_length=1, max_length=8_000)],
    process: Literal[
        "fdm",
        "cnc",
        "sheetmetal",
        "sla",
        "mjf",
        "injection_molding",
        "finishing",
        "general",
    ],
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
        try:
            document_path = _active_project_document_path()
        except ProjectMemoryError as exc:
            raise ProjectMemoryError(
                "A saved active FCStd document or explicit project_dir is required "
                "before recording a project lesson"
            ) from exc
    if scope == "project" and project_dir is None and document_path is None:
        raise ProjectMemoryError(
            "project_dir or document_path is required before recording a project lesson"
        )
    return _srv.record_local_engineering_lesson(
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

