"""Main-thread viewport capture with guaranteed user-view restoration."""

from __future__ import annotations

import base64
import hashlib
import math
import os
import tempfile
from pathlib import Path
from typing import Any

from walter_bridge.protocol import ProtocolViolation, WalterRpcError, encode_message

_VIEW_COMMANDS = {
    "iso": "viewAxonometric",
    "front": "viewFront",
    "top": "viewTop",
    "right": "viewRight",
}
_CAMERA_FIELDS = (
    "viewportMapping",
    "position",
    "orientation",
    "nearDistance",
    "farDistance",
    "aspectRatio",
    "focalDistance",
    "height",
    "heightAngle",
)


def _normalize_clip_plane(value: Any) -> dict[str, list[float]]:
    if not isinstance(value, dict) or set(value) != {"point", "normal"}:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "clip_plane must contain exactly point and normal",
        )

    def vector(name: str) -> list[float]:
        raw = value[name]
        if (
            not isinstance(raw, (list, tuple))
            or len(raw) != 3
            or any(
                isinstance(item, bool)
                or not isinstance(item, (int, float))
                or not math.isfinite(item)
                for item in raw
            )
        ):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"clip_plane.{name} must contain three finite numbers",
            )
        return [float(item) for item in raw]

    point = vector("point")
    normal = vector("normal")
    magnitude = math.hypot(*normal)
    if magnitude <= 1e-12:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "clip_plane.normal must not be a zero vector",
        )
    return {
        "point": point,
        "normal": [component / magnitude for component in normal],
    }


def _enable_clip_plane(view: Any, clip_plane: dict[str, list[float]]) -> None:
    try:
        import FreeCAD as App

        view.toggleClippingPlane(
            1,
            False,
            True,
            App.Placement(
                App.Vector(*clip_plane["point"]),
                App.Rotation(
                    App.Vector(0.0, 0.0, 1.0),
                    App.Vector(*clip_plane["normal"]),
                ),
            ),
        )
    except (AttributeError, ImportError, RuntimeError, TypeError) as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Temporary viewport clipping is unavailable in this FreeCAD runtime",
        ) from exc
    if not bool(view.hasClippingPlane()):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "FreeCAD did not activate the requested clipping plane",
        )
    view.redraw()


def _snapshot_camera(view: Any) -> dict[str, Any]:
    try:
        from pivy import coin

        camera = view.getCameraNode()
    except (ImportError, RuntimeError) as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Exact viewport camera snapshot is unavailable in this FreeCAD runtime",
        ) from exc
    if not camera.isOfType(coin.SoCamera.getClassTypeId()):
        raise WalterRpcError("INVALID_REQUEST", "FreeCAD view does not expose a Coin3D camera")

    state: dict[str, Any] = {
        "viewportMapping": camera.viewportMapping.getValue(),
        "orientationQuaternion": camera.orientation.getValue().getValue(),
    }
    lines = view.getCamera().splitlines()
    field_names = set(_CAMERA_FIELDS)
    for raw_line in lines:
        tokens = raw_line.strip().split()
        if len(tokens) < 2 or tokens[0] not in field_names:
            continue
        name = tokens[0]
        try:
            values = tuple(float(token) for token in tokens[1:])
        except ValueError:
            continue
        state[name] = values if name in {"position", "orientation"} else values[0]
    missing = {"position", "orientation"} - state.keys()
    if missing:
        missing_fields = ", ".join(sorted(missing))
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"FreeCAD returned an incomplete camera definition (missing {missing_fields})",
        )
    return state


def _restore_camera(view: Any, state: dict[str, Any]) -> None:
    camera = view.getCameraNode()
    for name, value in state.items():
        if name == "orientationQuaternion":
            continue
        field = getattr(camera, name)
        if name == "position":
            field.setValue(*value)
        elif name == "orientation":
            continue
        else:
            field.setValue(value)
    camera.orientation.setValue(*state["orientationQuaternion"])
    camera.touch()
    view.redraw()


def capture_viewport(
    gui: Any,
    *,
    doc_name: Any = None,
    views: Any = None,
    display_mode: Any = "rendered",
    clip_plane: Any = None,
    resolution: Any = None,
) -> dict[str, Any]:
    """Capture PNGs while restoring the user's camera and visual state."""
    normalized_clip_plane = (
        None if clip_plane is None else _normalize_clip_plane(clip_plane)
    )
    view_names = ["iso"] if views is None else views
    if (
        not isinstance(view_names, list)
        or not view_names
        or len(view_names) > 8
        or any(name not in _VIEW_COMMANDS for name in view_names)
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"views must be a list containing: {', '.join(_VIEW_COMMANDS)}",
        )
    if display_mode not in {"rendered", "wireframe"}:
        raise WalterRpcError("INVALID_REQUEST", "display_mode must be rendered or wireframe")
    width_height = [1024, 768] if resolution is None else resolution
    if (
        not isinstance(width_height, list)
        or len(width_height) != 2
        or any(isinstance(item, bool) or not isinstance(item, int) for item in width_height)
        or any(item < 1 or item > 2048 for item in width_height)
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "resolution must be [width, height] with values from 1 to 2048",
        )

    active = gui.ActiveDocument
    if active is None and doc_name is None:
        raise WalterRpcError("NO_ACTIVE_DOCUMENT", "FreeCAD GUI has no active document")
    target_name = doc_name or active.Document.Name
    try:
        target = gui.getDocument(target_name)
    except RuntimeError as exc:
        raise WalterRpcError(
            "NO_ACTIVE_DOCUMENT",
            f"GUI document {target_name!r} is not open",
            data={"doc_name": target_name},
        ) from exc
    if target is None or target.ActiveView is None:
        raise WalterRpcError("INVALID_REQUEST", f"Document {target_name!r} has no active view")
    view = target.ActiveView
    if normalized_clip_plane is not None:
        has_clipping_plane = getattr(view, "hasClippingPlane", None)
        if not callable(has_clipping_plane):
            raise WalterRpcError(
                "INVALID_REQUEST",
                "Temporary viewport clipping is unavailable in this FreeCAD runtime",
            )
        if bool(has_clipping_plane()):
            raise WalterRpcError(
                "INVALID_REQUEST",
                "Disable the active viewport clipping plane before requesting "
                "a W.A.L.T.E.R. section",
            )
    original_camera = _snapshot_camera(view)
    animation_enabled = bool(view.isAnimationEnabled())
    view.stopAnimating()
    view.setAnimationEnabled(False)
    display_states: list[tuple[Any, bool, str]] = []
    active_document_name = active.Document.Name if active is not None else None
    temporary_clip_attempted = False

    try:
        gui.setActiveDocument(target_name)
        if normalized_clip_plane is not None:
            temporary_clip_attempted = True
            _enable_clip_plane(view, normalized_clip_plane)
        for obj in target.Document.Objects:
            view_object = getattr(obj, "ViewObject", None)
            if view_object is None:
                continue
            visibility = bool(view_object.Visibility)
            current_mode = str(view_object.DisplayMode)
            display_states.append((view_object, visibility, current_mode))
            if display_mode == "wireframe":
                supported_modes = [str(mode) for mode in view_object.listDisplayModes()]
                if "Wireframe" in supported_modes:
                    view_object.DisplayMode = "Wireframe"

        images = []
        for name in view_names:
            getattr(view, _VIEW_COMMANDS[name])()
            view.fitAll()
            fd, filename = tempfile.mkstemp(prefix=f"walter-{name}-", suffix=".png")
            os.close(fd)
            path = Path(filename)
            try:
                view.saveImage(str(path), width_height[0], width_height[1], "White")
                payload = path.read_bytes()
            finally:
                path.unlink(missing_ok=True)
            images.append(
                {
                    "view": name,
                    "mime_type": "image/png",
                    "width": width_height[0],
                    "height": width_height[1],
                    "data_base64": base64.b64encode(payload).decode("ascii"),
                    "sha256": hashlib.sha256(payload).hexdigest(),
                }
            )
        result = {
            "doc_name": target_name,
            "display_mode": display_mode,
            "clip_plane": normalized_clip_plane,
            "images": images,
        }
        try:
            encode_message({"jsonrpc": "2.0", "id": 0, "result": result})
        except ProtocolViolation as exc:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Viewport capture exceeds the bridge frame limit: {exc}",
            ) from exc
        return result
    finally:
        try:
            if temporary_clip_attempted and view.hasClippingPlane():
                view.toggleClippingPlane(0, False, True)
                view.redraw()
        finally:
            try:
                for view_object, visibility, original_mode in display_states:
                    view_object.DisplayMode = original_mode
                    view_object.Visibility = visibility
            finally:
                try:
                    if active_document_name is not None:
                        gui.setActiveDocument(active_document_name)
                finally:
                    try:
                        from PySide import QtCore

                        application = QtCore.QCoreApplication.instance()
                        if application is not None:
                            application.processEvents()
                    finally:
                        try:
                            _restore_camera(view, original_camera)
                        finally:
                            view.setAnimationEnabled(animation_enabled)
