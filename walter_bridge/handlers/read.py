"""Read-only bridge RPC dispatch handler."""

from __future__ import annotations

from typing import Any

from walter_bridge import __version__
from walter_bridge.analysis import audit_geometry, brep_local_clearance
from walter_bridge.cam import get_cam_capabilities, inspect_cam_job
from walter_bridge.dfm import audit_dfm
from walter_bridge.fem import get_fem_capabilities
from walter_bridge.inspector import (
    get_selection,
    inspect_document,
    query_document,
    query_document_batch,
    query_sub_elements,
    resolve_document,
    sanitize_model_string,
)
from walter_bridge.protocol import PROTOCOL_VERSION, WalterRpcError
from walter_bridge.viewport import capture_viewport
from walter_bridge.workbenches import get_workbench_capabilities


def execute_read(dispatcher: Any, method: str, params: dict[str, Any]) -> dict[str, Any]:
    """Dispatch a read-only or status bridge method on the Qt main thread."""
    import walter_bridge.dispatcher as disp_mod

    if method == "walter.hello":
        document = dispatcher.app.ActiveDocument
        return {
            "protocol_version": PROTOCOL_VERSION,
            "bridge_instance_id": dispatcher._bridge_instance_id,
            "bridge_version": __version__,
            "freecad_version": list(dispatcher.app.Version()),
            "process_id": __import__("os").getpid(),
            "supported_methods": sorted(
                disp_mod._READ_METHODS
                | disp_mod._WRITE_METHODS
                | disp_mod._LIFECYCLE_METHODS
                | disp_mod._EXTERNAL_SIDE_EFFECT_METHODS
            ),
            "active_documents": sorted(dispatcher.app.listDocuments()),
            "partial_documents": sorted(
                name
                for name, doc in dispatcher.app.listDocuments().items()
                if bool(getattr(doc, "Partial", False))
            ),
            "active_document": document.Name if document is not None else None,
            "active_document_file_path": (
                sanitize_model_string(getattr(document, "FileName", "") or "") or None
                if document is not None
                else None
            ),
            "state_revision": dispatcher.revisions.revision(document) if document else 0,
            "agent_status": dispatcher.agent_status.snapshot(),
        }
    if method == "walter.get_request_status":
        return dispatcher.get_request_status(params.get("request_id"))
    if method == "set_agent_status":
        return dispatcher._set_agent_status(params)
    if method == "get_agent_status":
        return dispatcher.agent_status.snapshot()
    if method == "get_background_job_status":
        return dispatcher.get_background_job_status(params.get("job_id"))
    if method == "cancel_background_job":
        return dispatcher.cancel_background_job(params.get("job_id"))
    if method == "get_workbench_capabilities":
        return get_workbench_capabilities()
    if method == "get_fem_capabilities":
        return get_fem_capabilities()
    if method == "get_cam_capabilities":
        return get_cam_capabilities()
    if method == "inspect_cam_job":
        document = resolve_document(dispatcher.app, params.get("doc_name"))
        return inspect_cam_job(document, params)
    if method == "search_reusable_tools":
        return dispatcher.tool_loader.search(
            query=params.get("query", ""),
            category=params.get("category"),
        )
    if method == "inspect_document":
        document = (
            resolve_document(dispatcher.app, params.get("doc_name"))
            if params.get("doc_name") is not None
            else dispatcher.app.ActiveDocument
        )
        state_revision = (
            dispatcher.revisions.revision(document) if document is not None else 0
        )
        return inspect_document(
            dispatcher.app,
            state_revision,
            doc_name=params.get("doc_name"),
            depth=params.get("depth", 2),
            object_filter=params.get("filter"),
            offset=params.get("offset", 0),
            limit=params.get("limit", 200),
            since_revision=params.get("since_revision"),
            revision_observer=dispatcher.revisions,
        )
    if method == "query_document":
        if params.get("queries") is not None:
            return query_document_batch(
                dispatcher.app,
                dispatcher.revisions,
                queries=params.get("queries"),
                top_level_params=params,
            )
        document = resolve_document(dispatcher.app, params.get("doc_name"))
        return query_document(
            dispatcher.app,
            dispatcher.revisions.revision(document),
            doc_name=params.get("doc_name"),
            object_names=params.get("object_names"),
            type_ids=params.get("type_ids"),
            type_id_contains=params.get("type_id_contains"),
            name_contains=params.get("name_contains"),
            name_patterns=params.get("name_patterns"),
            fields=params.get("fields"),
            property_names=params.get("property_names"),
            shape_fields=params.get("shape_fields"),
            coordinate_space=params.get("coordinate_space", "object_shape"),
            only_with_expressions=params.get("only_with_expressions", False),
            compact=params.get("compact", True),
            offset=params.get("offset", 0),
            limit=params.get("limit", 50),
        )
    document = resolve_document(dispatcher.app, params.get("doc_name"))
    if method == "audit_geometry":
        return audit_geometry(
            document,
            dispatcher.revisions.revision(document),
            params,
        )
    if method == "brep_local_clearance":
        return brep_local_clearance(
            document,
            dispatcher.revisions.revision(document),
            params,
        )
    if method == "audit_dfm":
        return audit_dfm(
            dispatcher.gui,
            document,
            dispatcher.revisions.revision(document),
            params,
        )
    if method == "query_sub_elements":
        return query_sub_elements(
            dispatcher.app,
            dispatcher.revisions.revision(document),
            doc_name=params.get("doc_name"),
            object_name=params.get("object_name"),
            sub_element_types=params.get("sub_element_types"),
            geometry_types=params.get("geometry_types"),
            min_area=params.get("min_area"),
            max_area=params.get("max_area"),
            min_length=params.get("min_length"),
            max_length=params.get("max_length"),
            x_range=params.get("x_range"),
            y_range=params.get("y_range"),
            z_range=params.get("z_range"),
            normal_direction=params.get("normal_direction"),
            min_normal_alignment=params.get("min_normal_alignment"),
            sort_by=params.get("sort_by"),
            compact=params.get("compact", True),
            coordinate_space=params.get("coordinate_space", "object_shape"),
            offset=params.get("offset", 0),
            limit=params.get("limit", 100),
        )
    if method == "get_selection":
        dispatcher._require_gui()
        return get_selection(
            dispatcher.gui,
            doc_name=params.get("doc_name"),
            coordinate_space=params.get("coordinate_space", "object_shape"),
        )
    if method == "capture_viewport":
        dispatcher._require_gui()
        return capture_viewport(
            dispatcher.gui,
            doc_name=params.get("doc_name"),
            views=params.get("views"),
            display_mode=params.get("display_mode", "rendered"),
            clip_plane=params.get("clip_plane"),
            resolution=params.get("resolution"),
            frame_object_name=params.get("frame_object_name"),
            preset=params.get("preset", "custom"),
            section_axis=params.get("section_axis"),
        )
    if method == "capture_viewport_asset":
        dispatcher._require_gui()
        return capture_viewport(
            dispatcher.gui,
            doc_name=params.get("doc_name"),
            views=params.get("views"),
            display_mode=params.get("display_mode", "rendered"),
            clip_plane=params.get("clip_plane"),
            resolution=params.get("resolution"),
            output_dir=params.get("output_dir"),
            overwrite=params.get("overwrite", False),
            frame_object_name=params.get("frame_object_name"),
            preset=params.get("preset", "custom"),
            section_axis=params.get("section_axis"),
        )
    raise WalterRpcError(
        "INVALID_REQUEST",
        f"Unsupported bridge method {method!r}",
        jsonrpc_code=-32601,
    )

