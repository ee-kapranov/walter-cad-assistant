"""Mutating bridge RPC dispatch helper, rollback snapshots, and box builders."""

from __future__ import annotations

from typing import Any

from walter_bridge.cam import (
    add_cam_operation,
    add_cam_toolbit,
    create_cam_job,
)
from walter_bridge.cleanup import cleanup_model_tree
from walter_bridge.documents import save_document_as
from walter_bridge.execution import execute_python
from walter_bridge.fem import _restore_visual_state, _snapshot_visual_state
from walter_bridge.handlers import _MODELING_WRITE_METHODS
from walter_bridge.modeling import execute_modeling
from walter_bridge.protocol import WalterRpcError
from walter_bridge.reference import attach_reference_image
from walter_bridge.workbenches import WORKBENCH_WRITE_METHODS, execute_workbench


def _disp_mod() -> Any:
    import walter_bridge.dispatcher as disp_mod

    return disp_mod


def _number(params: dict[str, Any], name: str, default: float) -> float:
    value = params.get(name, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be a positive number")
    return float(value)


def _status_strings(obj: Any) -> list[str]:
    status = obj.getStatusString() if hasattr(obj, "getStatusString") else ""
    if isinstance(status, str):
        return [status] if status else []
    return [str(item) for item in status]


def _object_name(params: dict[str, Any], name: str, default: str) -> str:
    value = params.get(name, default)
    if not isinstance(value, str) or not value.strip():
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be a non-empty string")
    return value.strip()


def capture_rollback_state(
    gui: Any,
    method: str,
    params: dict[str, Any],
    document: Any,
) -> dict[str, Any]:
    """Snapshot mutable state needed to roll back a failed write transaction."""
    object_names_before = {obj.Name for obj in document.Objects}
    body_tips_before = {
        obj.Name: getattr(obj, "Tip", None)
        for obj in document.Objects
        if obj.TypeId == "PartDesign::Body"
    }
    dressup_bases_before = {
        obj.Name: (obj.Base[0], list(obj.Base[1]))
        for obj in document.Objects
        if obj.TypeId
        in {
            "PartDesign::Fillet",
            "PartDesign::Chamfer",
            "PartDesign::Draft",
        }
        and isinstance(obj.Base, tuple)
        and len(obj.Base) == 2
        and obj.Base[0] is not None
    }
    fem_visual_state = (
        _snapshot_visual_state(gui, document) if method == "run_fem_analysis" else None
    )
    cleanup_visibility_before = (
        {
            obj.Name: bool(obj.ViewObject.Visibility)
            for obj in document.Objects
            if getattr(obj, "ViewObject", None) is not None
        }
        if method == "cleanup_model_tree"
        else None
    )
    property_expression_before: tuple[Any, str, str | None] | None = None
    if (
        method == "set_object_property"
        and params.get("mode") in {"expression", "clear_expression"}
        and isinstance(params.get("object_name"), str)
        and isinstance(params.get("property_name"), str)
    ):
        property_object = document.getObject(params["object_name"])
        if property_object is not None:
            current_expression = next(
                (
                    str(item[1])
                    for item in getattr(property_object, "ExpressionEngine", [])
                    if isinstance(item, (list, tuple))
                    and len(item) >= 2
                    and str(item[0]) == params["property_name"]
                ),
                None,
            )
            property_expression_before = (
                property_object,
                params["property_name"],
                current_expression,
            )
    return {
        "object_names_before": object_names_before,
        "body_tips_before": body_tips_before,
        "dressup_bases_before": dressup_bases_before,
        "fem_visual_state": fem_visual_state,
        "cleanup_visibility_before": cleanup_visibility_before,
        "property_expression_before": property_expression_before,
    }


def restore_rollback_state(
    gui: Any,
    tool_loader: Any,
    document: Any,
    rollback: dict[str, Any],
    usage_token: Any,
) -> None:
    """Restore document, visibility, and tool usage state after abortTransaction."""
    object_names_before = rollback["object_names_before"]
    body_tips_before = rollback["body_tips_before"]
    dressup_bases_before = rollback["dressup_bases_before"]
    fem_visual_state = rollback["fem_visual_state"]
    cleanup_visibility_before = rollback["cleanup_visibility_before"]
    property_expression_before = rollback["property_expression_before"]
    if property_expression_before is not None:
        expression_object, property_name, expression = property_expression_before
        live_expression_object = document.getObject(expression_object.Name)
        if live_expression_object is not None:
            expression_object = live_expression_object
            expression_object.setExpression(property_name, expression)
    for obj_name in [
        obj.Name
        for obj in reversed(list(document.Objects))
        if obj.Name not in object_names_before
    ]:
        if document.getObject(obj_name) is not None:
            document.removeObject(obj_name)
    for obj_name, (base, sub_elements) in dressup_bases_before.items():
        dressup = document.getObject(obj_name)
        if dressup is not None and document.getObject(base.Name) is base:
            dressup.Base = (base, sub_elements)
    for body_name, tip in body_tips_before.items():
        body = document.getObject(body_name)
        if body is not None and tip is not None:
            body.Tip = tip
    document.recompute()
    if cleanup_visibility_before is not None:
        for obj in document.Objects:
            object_view = getattr(obj, "ViewObject", None)
            if obj.Name in cleanup_visibility_before and object_view is not None:
                object_view.Visibility = cleanup_visibility_before[obj.Name]
    _restore_visual_state(gui, document, fem_visual_state)
    if usage_token is not None:
        tool_loader.rollback_usage(usage_token)


def mutate_document(
    dispatcher: Any,
    method: str,
    params: dict[str, Any],
    document: Any,
) -> dict[str, Any]:
    if method in _MODELING_WRITE_METHODS:
        if method == "attach_reference_image":
            return attach_reference_image(document, dispatcher.app, params)
        return execute_modeling(method, params, document, app=dispatcher.app)
    if method == "create_cam_job":
        return create_cam_job(document, params)
    if method == "add_cam_toolbit":
        return add_cam_toolbit(document, params)
    if method == "add_cam_operation":
        return add_cam_operation(document, params)
    if method in WORKBENCH_WRITE_METHODS:
        return execute_workbench(method, params, document, app=dispatcher.app)
    if method == "execute_freecad_python":
        return execute_python(
            document=document,
            params=params,
        )
    if method == "cleanup_model_tree":
        return cleanup_model_tree(document, params)
    if method == "save_document_as":
        return save_document_as(document, params)
    if method == "run_fem_analysis":
        return _disp_mod().run_fem_analysis(
            dispatcher.app,
            document,
            dispatcher.revisions.revision(document),
            params,
            gui=dispatcher.gui,
        )
    if method == "create_techdraw_page":
        return _disp_mod().create_techdraw_page(
            dispatcher.app,
            document,
            params,
        )
    if method == "run_reusable_tool":
        tool_id = _object_name(params, "tool_id", "")
        tool_params = params.get("params")
        if not isinstance(tool_params, dict):
            raise WalterRpcError("INVALID_REQUEST", "params must be an object")
        freecad_version = ".".join(str(part) for part in dispatcher.app.Version()[:3])
        result, usage_token = dispatcher.tool_loader.run(
            document=document,
            tool_id=tool_id,
            params=tool_params,
            freecad_version=freecad_version,
        )
        payload = {**result, "_walter_usage_token": usage_token}
        doc_file_path = str(getattr(document, "FileName", "") or "")
        if doc_file_path and "file_path" not in payload:
            payload["file_path"] = doc_file_path
        return payload
    if method == "create_box":
        return create_box(params, document)
    if method == "resize_box":
        return resize_box(params, document)
    raise AssertionError(f"Unhandled write method {method}")


def create_box(params: dict[str, Any], document: Any) -> dict[str, Any]:
    body_name = _object_name(params, "body_name", "Body")
    box_name = _object_name(params, "object_name", "Box")
    length = _number(params, "length", 10.0)
    width = _number(params, "width", 10.0)
    height = _number(params, "height", 10.0)
    body = document.getObject(body_name)
    if body is None:
        body = document.addObject("PartDesign::Body", body_name)
    if body.TypeId != "PartDesign::Body":
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {body_name!r} is not a PartDesign Body",
            data={"object_type": body.TypeId},
        )
    if document.getObject(box_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {box_name!r} already exists")
    box = body.newObject("PartDesign::AdditiveBox", box_name)
    box.Label = str(params.get("label", "WALTER Box"))
    box.Length = length
    box.Width = width
    box.Height = height
    body.Tip = box
    return {
        "body": {"Name": body.Name, "Label": body.Label, "TypeId": body.TypeId},
        "object": {"Name": box.Name, "Label": box.Label, "TypeId": box.TypeId},
    }


def resize_box(params: dict[str, Any], document: Any) -> dict[str, Any]:
    object_name = _object_name(params, "object_name", "")
    box = document.getObject(object_name)
    if box is None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {object_name!r} was not found")
    if box.TypeId != "PartDesign::AdditiveBox":
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {object_name!r} is not a PartDesign AdditiveBox",
            data={"object_type": box.TypeId},
        )
    current_length = getattr(box.Length, "Value", box.Length)
    current_width = getattr(box.Width, "Value", box.Width)
    current_height = getattr(box.Height, "Value", box.Height)
    box.Length = _number(params, "length", float(current_length))
    box.Width = _number(params, "width", float(current_width))
    box.Height = _number(params, "height", float(current_height))
    result_length = getattr(box.Length, "Value", box.Length)
    result_width = getattr(box.Width, "Value", box.Width)
    result_height = getattr(box.Height, "Value", box.Height)
    return {
        "object": {
            "Name": box.Name,
            "Label": box.Label,
            "TypeId": box.TypeId,
            "length": float(result_length),
            "width": float(result_width),
            "height": float(result_height),
        }
    }

