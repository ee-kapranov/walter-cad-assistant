"""Named MCP toolset profiles for W.A.L.T.E.R."""

from __future__ import annotations

CORE = {
    "bridge_hello",
    "get_request_status",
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
}

MODELING = {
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
    "create_assembly",
    "add_assembly_component",
    "add_assembly_joint",
    "cleanup_model_tree",
    "run_reusable_tool",
    "add_sheetmetal_base_wall",
    "add_sheetmetal_bend",
    "unfold_sheetmetal",
    "add_fastener",
    "add_fastener_to_holes",
    "execute_freecad_python",
}

DFM = {"audit_dfm"}
FEM = {"run_fem_analysis"}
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

TOOLSETS: dict[str, set[str]] = {
    "core": CORE,
    "modeling": MODELING,
    "dfm": DFM,
    "fem": FEM,
    "cam": CAM,
    "export": EXPORT,
    "ecad": ECAD,
    "robotics": ROBOTICS,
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
