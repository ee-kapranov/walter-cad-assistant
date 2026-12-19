"""Named MCP toolset profiles for W.A.L.T.E.R."""

from __future__ import annotations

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
    "get_project_memory",
    "query_project_memory",
    "append_project_memory",
    "get_workbench_capabilities",
    "get_fem_capabilities",
    "inspect_document",
    "query_document",
    "query_sub_elements",
    "audit_geometry",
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
    "audit_geometry",
    "audit_dfm",
    "get_selection",
    "search_reusable_tools",
    "search_engineering_knowledge",
    "list_toolsets",
    "run_kicad_checks",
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
ECAD = {
    "import_kicad_pcb",
    "generate_pcb_mounting_features",
    "export_kicad_board_outline",
    "run_kicad_checks",
}
ROBOTICS = {"export_robotics_model"}

ROLE_TOOLSETS = {
    "qa_readonly": READ_ONLY,
    "builder_solid": READ_ONLY
    | (PARTDESIGN - {"execute_freecad_python", "run_reusable_tool"})
    | ASSEMBLY
    | FASTENERS
    | {"audit_dfm", "export_semantic_snapshot"},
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
    | {"audit_dfm", "export_semantic_snapshot"},
    "builder_truss": READ_ONLY
    | (PARTDESIGN - {"execute_freecad_python", "run_reusable_tool"})
    | ASSEMBLY
    | FASTENERS
    | {"export_semantic_snapshot"},
    "analyst_fem": READ_ONLY | FEM | {"export_semantic_snapshot"},
    "drafter": READ_ONLY
    | {"create_document", "save_document_as", "open_document", "activate_document"}
    | EXPORT,
}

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
    "ecad": ECAD,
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
