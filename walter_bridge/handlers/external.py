"""External side-effect RPC handler (exports, PDFs, slicing, G-code, robotics)."""

from __future__ import annotations

from typing import Any

from walter_bridge.cam import export_gcode
from walter_bridge.drawing import export_techdraw_pdf
from walter_bridge.inspector import resolve_document
from walter_bridge.robotics import export_robotics_model
from walter_bridge.slicer import slice_for_3d_printing
from walter_bridge.viewport import capture_viewport


def _disp_mod() -> Any:
    import walter_bridge.dispatcher as disp_mod

    return disp_mod


def execute_external(
    dispatcher: Any,
    method: str,
    params: dict[str, Any],
) -> dict[str, Any]:
    document = resolve_document(dispatcher.app, params.get("doc_name"))
    if method == "export_gcode":
        return export_gcode(document, params)
    if method == "export_robotics_model":
        return export_robotics_model(
            document,
            dispatcher.revisions.revision(document),
            params,
        )
    if method == "slice_for_3d_printing":
        return slice_for_3d_printing(
            dispatcher.app,
            document,
            dispatcher.revisions.revision(document),
            params,
        )
    if method == "export_techdraw_pdf":
        return export_techdraw_pdf(
            dispatcher.app,
            document,
            dispatcher.revisions.revision(document),
            params,
            gui=dispatcher.gui,
        )
    if method == "export_manufacturing":
        return _disp_mod().export_manufacturing(
            dispatcher.app,
            document,
            dispatcher.revisions.revision(document),
            params,
        )
    if method == "export_semantic_snapshot":
        return _disp_mod().export_semantic_snapshot(
            document,
            dispatcher.revisions.revision(document),
            params,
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
    raise AssertionError(f"Unhandled external side-effect method {method}")

