"""Focused RPC method handlers and method-set constants for dispatcher."""

from __future__ import annotations

from walter_bridge.protocol import WalterRpcError
from walter_bridge.workbenches import WORKBENCH_WRITE_METHODS

_READ_METHODS = {
    "walter.hello",
    "walter.get_request_status",
    "inspect_document",
    "query_document",
    "query_sub_elements",
    "get_selection",
    "capture_viewport",
    "audit_geometry",
    "brep_local_clearance",
    "audit_dfm",
    "get_workbench_capabilities",
    "get_fem_capabilities",
    "get_cam_capabilities",
    "inspect_cam_job",
    "search_reusable_tools",
    "set_agent_status",
    "get_agent_status",
    "get_background_job_status",
    "cancel_background_job",
}
_CAM_WRITE_METHODS = {
    "create_cam_job",
    "add_cam_toolbit",
    "add_cam_operation",
}
_MODELING_WRITE_METHODS = {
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
}
_WRITE_METHODS = (
    {
        "create_box",
        "resize_box",
        "cleanup_model_tree",
        "execute_freecad_python",
        "run_fem_analysis",
        "create_techdraw_page",
        "run_reusable_tool",
        "save_document_as",
    }
    | _MODELING_WRITE_METHODS
    | set(WORKBENCH_WRITE_METHODS)
    | _CAM_WRITE_METHODS
)
_LIFECYCLE_METHODS = {"create_document", "open_document", "activate_document"}
_EXTERNAL_SIDE_EFFECT_METHODS = {
    "export_manufacturing",
    "export_semantic_snapshot",
    "capture_viewport_asset",
    "export_techdraw_pdf",
    "slice_for_3d_printing",
    "export_gcode",
    "export_robotics_model",
}
_JOURNALED_METHODS = _WRITE_METHODS | _LIFECYCLE_METHODS | _EXTERNAL_SIDE_EFFECT_METHODS
_SESSION_MUTATING_METHODS = _JOURNALED_METHODS | {
    "set_agent_status",
    "cancel_background_job",
}
SESSION_MODES = frozenset({"read_only", "write"})

WRITE_ACTION_LABELS: dict[str, str] = {
    "attach_reference_image": "Attach calibrated reference image",
    "create_box": "Create native box",
    "resize_box": "Resize native box",
    "cleanup_model_tree": "Clean up model tree",
    "create_body": "Create native body",
    "create_varset": "Create parameter set",
    "set_parameter": "Set parameter",
    "set_object_property": "Set object property",
    "create_sketch": "Create native sketch",
    "add_sketch_geometry_and_constraints": "Constrain native sketch",
    "add_datum_plane": "Create native datum plane",
    "add_pad": "Create native pad",
    "add_pocket": "Create native pocket",
    "add_revolution": "Create native revolution",
    "add_loft": "Create native loft",
    "add_pattern": "Create native pattern",
    "add_dressup": "Create native dress-up",
    "add_countersunk_hole_pattern": "Create native countersunk hole pattern",
    "create_assembly": "Create native assembly",
    "add_assembly_component": "Add native assembly component link",
    "add_assembly_joint": "Create native assembly joint",
    "add_sheetmetal_base_wall": "Create native SheetMetal base wall",
    "add_sheetmetal_bend": "Create native SheetMetal bend",
    "unfold_sheetmetal": "Unfold native SheetMetal model",
    "add_fastener": "Add native Fasteners hardware",
    "add_fastener_to_holes": "Add Fasteners hardware to hole pattern",
    "create_cam_job": "Create native CAM job",
    "add_cam_toolbit": "Add native CAM toolbit",
    "add_cam_operation": "Add native CAM operation",
    "execute_freecad_python": "Execute controlled Python",
    "run_fem_analysis": "Run native FEM analysis",
    "create_techdraw_page": "Create native TechDraw page",
    "run_reusable_tool": "Run reusable FreeCAD tool",
    "save_document_as": "Save FreeCAD document as",
}


def is_mutating_method(method: str) -> bool:
    """Return whether a bridge method can mutate the live document or environment."""
    return method in _SESSION_MUTATING_METHODS


def enforce_session_mode(
    method: str,
    session_mode: str = "write",
) -> None:
    """Reject a write before it can enter the main-thread execution queue."""
    if session_mode not in SESSION_MODES:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "walter.hello session_mode must be 'read_only' or 'write'",
            data={"session_mode": session_mode},
        )
    if session_mode == "read_only" and is_mutating_method(method):
        raise WalterRpcError(
            "READ_ONLY_SESSION_FORBIDDEN",
            f"{method} is forbidden for a read-only bridge session",
            data={"method": method, "session_mode": session_mode},
        )
