"""Named MCP toolset and role profiles for W.A.L.T.E.R."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

_AGENT_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def normalize_agent_identifier(
    value: str | None,
    *,
    field_name: str = "agent_name",
) -> str | None:
    """Validate and normalize an optional agent or role identifier."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")
    stripped = value.strip()
    if not _AGENT_IDENTIFIER_RE.match(stripped):
        raise ValueError(
            f"{field_name} must be a non-empty identifier "
            "(1-64 chars, letters/digits/._-)"
        )
    return stripped

CORE = {
    "bridge_hello",
    "get_request_status",
    "set_agent_status",
    "get_agent_status",
    "get_background_job_status",
    "cancel_background_job",
    "get_mcp_audit_summary",
    "query_mcp_audit",
    "get_mcp_result",
    "query_mcp_result",
    "get_project_memory",
    "query_project_memory",
    "append_project_memory",
    "get_project_handoff",
    "save_project_handoff",
    "get_verification_results",
    "query_verification_results",
    "record_verification_result",
    "get_workbench_capabilities",
    "get_fem_capabilities",
    "inspect_document",
    "query_document",
    "query_sub_elements",
    "audit_geometry",
    "brep_local_clearance",
    "get_selection",
    "search_reusable_tools",
    "list_toolsets",
    "search_engineering_knowledge",
    "record_engineering_lesson",
}

PARTDESIGN = {
    "create_document",
    "save_document_as",
    "open_document",
    "activate_document",
    "create_box",
    "resize_box",
    "create_body",
    "attach_reference_image",
    "create_varset",
    "set_parameter",
    "set_object_property",
    "create_sketch",
    "add_sketch_geometry_and_constraints",
    "add_datum_plane",
    "add_pad",
    "add_pocket",
    "add_revolution",
    "add_loft",
    "add_pattern",
    "add_dressup",
    "add_countersunk_hole_pattern",
    "cleanup_model_tree",
    "run_reusable_tool",
    "execute_freecad_python",
}

ASSEMBLY = {
    "create_assembly",
    "add_assembly_component",
    "add_assembly_joint",
}

SHEETMETAL = {
    "add_sheetmetal_base_wall",
    "add_sheetmetal_bend",
    "unfold_sheetmetal",
}

FASTENERS = {
    "add_fastener",
    "add_fastener_to_holes",
}

MODELING = PARTDESIGN | ASSEMBLY | SHEETMETAL | FASTENERS

LOCAL = {
    "bridge_hello",
    "set_agent_status",
    "get_agent_status",
    "search_engineering_knowledge",
    "inspect_document",
    "create_document",
    "query_document",
    "query_sub_elements",
    "get_selection",
    "create_body",
    "create_varset",
    "set_parameter",
    "create_sketch",
    "add_sketch_geometry_and_constraints",
    "add_pad",
    "add_pocket",
}

READ_ONLY = {
    "bridge_hello",
    "get_agent_status",
    "get_workbench_capabilities",
    "get_fem_capabilities",
    "get_cam_capabilities",
    "inspect_cam_job",
    "inspect_document",
    "query_document",
    "query_sub_elements",
    "query_mcp_result",
    "audit_geometry",
    "brep_local_clearance",
    "audit_dfm",
    "get_selection",
    "get_project_memory",
    "query_project_memory",
    "get_project_handoff",
    "get_verification_results",
    "query_verification_results",
    "search_reusable_tools",
    "search_engineering_knowledge",
    "list_toolsets",
    "capture_viewport",
}

DFM = {"audit_dfm"}
FEM = {
    "run_fem_analysis",
    "get_background_job_status",
    "cancel_background_job",
}
CAM = {
    "get_cam_capabilities",
    "create_cam_job",
    "add_cam_toolbit",
    "add_cam_operation",
    "inspect_cam_job",
    "export_gcode",
}
EXPORT = {
    "export_manufacturing",
    "export_semantic_snapshot",
    "capture_viewport",
    "create_techdraw_page",
    "export_techdraw_pdf",
    "slice_for_3d_printing",
}
ROBOTICS = {"export_robotics_model"}

ROLE_TOOLSETS = {
    "qa_readonly": READ_ONLY,
    "builder": READ_ONLY
    | (PARTDESIGN - {"execute_freecad_python"})
    | ASSEMBLY
    | SHEETMETAL
    | FASTENERS
    | {
        "audit_dfm",
        "export_semantic_snapshot",
        "append_project_memory",
        "record_verification_result",
        "save_project_handoff",
    },
    "builder_solid": READ_ONLY
    | (PARTDESIGN - {"execute_freecad_python", "run_reusable_tool"})
    | ASSEMBLY
    | FASTENERS
    | {
        "audit_dfm",
        "export_semantic_snapshot",
        "append_project_memory",
        "record_verification_result",
        "save_project_handoff",
    },
    "builder_sheetmetal": READ_ONLY
    | {
        "create_document",
        "save_document_as",
        "open_document",
        "activate_document",
        "create_body",
        "create_varset",
        "set_parameter",
        "set_object_property",
        "create_sketch",
        "add_sketch_geometry_and_constraints",
    }
    | SHEETMETAL
    | FASTENERS
    | {
        "audit_dfm",
        "export_semantic_snapshot",
        "append_project_memory",
        "record_verification_result",
        "save_project_handoff",
    },
    "builder_truss": READ_ONLY
    | (PARTDESIGN - {"execute_freecad_python", "run_reusable_tool"})
    | ASSEMBLY
    | FASTENERS
    | {
        "export_semantic_snapshot",
        "append_project_memory",
        "record_verification_result",
        "save_project_handoff",
    },
    "reverse_engineer": READ_ONLY
    | (PARTDESIGN - {"execute_freecad_python"})
    | {
        "audit_dfm",
        "export_semantic_snapshot",
        "append_project_memory",
        "record_verification_result",
        "save_project_handoff",
    },
    "analyst_fem": READ_ONLY
    | FEM
    | {
        "export_semantic_snapshot",
        "append_project_memory",
        "record_verification_result",
        "save_project_handoff",
    },
    "drafter": READ_ONLY
    | {"create_document", "save_document_as", "open_document", "activate_document"}
    | EXPORT
    | ROBOTICS
    | {
        "append_project_memory",
        "record_verification_result",
        "save_project_handoff",
    },
}


@dataclass(frozen=True)
class RoleProfile:
    role_id: str
    access_mode: Literal["none", "read_only", "write"]
    toolset: str | None = None


ROLE_PROFILES: Mapping[str, RoleProfile] = MappingProxyType(
    {
        "orchestrator": RoleProfile("orchestrator", "none"),
        "qa_readonly": RoleProfile("qa_readonly", "read_only", "qa_readonly"),
        "read_only": RoleProfile("read_only", "read_only", "qa_readonly"),
        "qa": RoleProfile("qa", "read_only", "qa_readonly"),
        "technologist": RoleProfile("technologist", "read_only", "qa_readonly"),
        "builder": RoleProfile("builder", "write", "builder"),
        "builder_solid": RoleProfile("builder_solid", "write", "builder_solid"),
        "builder_sheetmetal": RoleProfile(
            "builder_sheetmetal", "write", "builder_sheetmetal"
        ),
        "builder_truss": RoleProfile("builder_truss", "write", "builder_truss"),
        "reverse_engineer": RoleProfile(
            "reverse_engineer", "write", "reverse_engineer"
        ),
        "analyst_fem": RoleProfile("analyst_fem", "write", "analyst_fem"),
        "drafter": RoleProfile("drafter", "write", "drafter"),
    }
)


def get_role_profile(role_id: str) -> RoleProfile:
    """Resolve an immutable MCP role profile."""
    try:
        return ROLE_PROFILES[role_id]
    except (KeyError, TypeError) as exc:
        raise ValueError(
            f"Unknown W.A.L.T.E.R. role {role_id!r}; "
            f"choose from {', '.join(ROLE_PROFILES)}"
        ) from exc

TOOLSETS: dict[str, set[str]] = {
    "local": LOCAL,
    "core": CORE,
    "partdesign": PARTDESIGN,
    "assembly": ASSEMBLY,
    "sheetmetal": SHEETMETAL,
    "fasteners": FASTENERS,
    "modeling": MODELING,
    "dfm": DFM,
    "fem": FEM,
    "cam": CAM,
    "export": EXPORT,
    "robotics": ROBOTICS,
    **ROLE_TOOLSETS,
}


def parse_toolsets(value: str | None) -> list[str]:
    if not value:
        return ["core", "modeling", "dfm", "export"]
    names: list[str] = []
    for item in value.split(","):
        name = item.strip().lower()
        if not name:
            continue
        if name not in TOOLSETS and name != "all":
            raise ValueError(
                f"Unknown W.A.L.T.E.R. toolset {name!r}; "
                f"choose from {', '.join([*TOOLSETS, 'all'])}"
            )
        if name not in names:
            names.append(name)
    if not names:
        raise ValueError("At least one W.A.L.T.E.R. toolset is required")
    return names


def resolve_toolsets(value: str | None) -> set[str]:
    names = parse_toolsets(value)
    if "all" in names:
        result = set().union(*(membership for membership in TOOLSETS.values()))
    else:
        result = set()
        for name in names:
            result.update(TOOLSETS[name])
    return result


def toolset_membership() -> dict[str, list[str]]:
    return {name: sorted(members) for name, members in TOOLSETS.items()}
