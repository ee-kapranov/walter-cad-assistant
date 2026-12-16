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

    camera_definition = view.getCamera()
    state: dict[str, Any] = {
        "cameraDefinition": camera_definition,
        "viewportMapping": camera.viewportMapping.getValue(),
        "orientationQuaternion": camera.orientation.getValue().getValue(),
    }
    lines = camera_definition.splitlines()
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
    for _pass in range(2):
        for name, value in state.items():
            if name in {"cameraDefinition", "orientationQuaternion"}:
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
    from PySide import QtCore

    application = QtCore.QCoreApplication.instance()
    if application is not None:
        application.processEvents()
    set_camera = getattr(view, "setCamera", None)
    if callable(set_camera):
        set_camera(state["cameraDefinition"])
    else:
        for name in ("nearDistance", "farDistance"):
            if name in state:
                getattr(camera, name).setValue(state[name])
        return
    camera.orientation.setValue(*state["orientationQuaternion"])
    for name in ("nearDistance", "farDistance"):
        if name in state:
            getattr(camera, name).setValue(state[name])


def _frame_calibrated_plane(
    view: Any,
    document: Any,
    object_name: Any,
    view_name: str,
    resolution: list[int],
) -> float:
    if not isinstance(object_name, str) or not object_name:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "frame_object_name must be a non-empty string",
        )
    frame_object = document.getObject(object_name)
    if frame_object is None or getattr(frame_object, "TypeId", "") != "Image::ImagePlane":
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Frame object {object_name!r} must be an Image::ImagePlane",
            data={"frame_object_name": object_name},
        )
    width = float(frame_object.XSize.Value)
    height = float(frame_object.YSize.Value)
    placement = frame_object.Placement
    import FreeCAD as App

    corners = [
        placement.multVec(App.Vector(x, y, 0.0))
        for x in (-width / 2.0, width / 2.0)
        for y in (-height / 2.0, height / 2.0)
    ]
    axes = {
        "top": ("x", "y"),
        "front": ("x", "z"),
        "right": ("y", "z"),
    }
    if view_name not in axes:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "frame_object_name is supported only for top, front, or right views",
        )
    projected_axes = axes[view_name]
    horizontal = [float(getattr(point, projected_axes[0])) for point in corners]
    vertical = [float(getattr(point, projected_axes[1])) for point in corners]
    horizontal_extent = max(horizontal) - min(horizontal)
    vertical_extent = max(vertical) - min(vertical)
    if horizontal_extent <= 0 or vertical_extent <= 0:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Reference frame has zero projected extent for the requested view",
        )
    aspect = resolution[0] / resolution[1]
    camera_height = max(vertical_extent, horizontal_extent / aspect)
    camera = view.getCameraNode()
    position = [float(component) for component in camera.position.getValue()]
    center = [
        (max(horizontal) + min(horizontal)) / 2.0,
        (max(vertical) + min(vertical)) / 2.0,
    ]
    if view_name == "top":
        position[0], position[1] = center
    elif view_name == "front":
        position[0], position[2] = center
    else:
        position[1], position[2] = center
    view.setCameraType("Orthographic")
    camera = view.getCameraNode()
    camera.position.setValue(*position)
    camera.height.setValue(camera_height)
    camera.touch()
    view.redraw()
    return camera_height / resolution[1]


def _publish_viewport_batch(
    staged: list[tuple[Path, bytes]],
    *,
    overwrite: bool,
) -> None:
    if not staged:
        return
    temporary_paths: list[Path] = []
    previous: dict[Path, bytes | None] = {}
    published: list[Path] = []
    try:
        for output_path, payload in staged:
            previous[output_path] = output_path.read_bytes() if output_path.exists() else None
            if output_path.exists() and not overwrite:
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    "Viewport output already exists; set overwrite=true to replace it",
                    data={"output_path": str(output_path)},
                )
            fd, temporary_name = tempfile.mkstemp(
                prefix=f".{output_path.stem}.walter-",
                suffix=".tmp",
                dir=output_path.parent,
            )
            os.close(fd)
            temporary_path = Path(temporary_name)
            temporary_path.write_bytes(payload)
            temporary_paths.append(temporary_path)
        for (output_path, _payload), temporary_path in zip(
            staged,
            temporary_paths,
            strict=True,
        ):
            os.replace(temporary_path, output_path)
            published.append(output_path)
    except BaseException:
        for output_path in reversed(published):
            old_payload = previous[output_path]
            if old_payload is None:
                output_path.unlink(missing_ok=True)
            else:
                output_path.write_bytes(old_payload)
        raise
    finally:
        for temporary_path in temporary_paths:
            temporary_path.unlink(missing_ok=True)


def capture_viewport(
    gui: Any,
    *,
    doc_name: Any = None,
    views: Any = None,
    display_mode: Any = "rendered",
    clip_plane: Any = None,
    resolution: Any = None,
    output_dir: Any = None,
    overwrite: Any = False,
    frame_object_name: Any = None,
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
    maximum_resolution = 4096 if output_dir is not None else 2048
    if (
        not isinstance(width_height, list)
        or len(width_height) != 2
        or any(isinstance(item, bool) or not isinstance(item, int) for item in width_height)
        or any(item < 1 or item > maximum_resolution for item in width_height)
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "resolution must be [width, height] with values from 1 to "
            f"{maximum_resolution}",
        )
    if not isinstance(overwrite, bool):
        raise WalterRpcError("INVALID_REQUEST", "overwrite must be a boolean")
    output_directory: Path | None = None
    if output_dir is not None:
        if not isinstance(output_dir, str) or not output_dir:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "output_dir must be a non-empty string when provided",
            )
        output_directory = Path(output_dir).expanduser().resolve()
        if not output_directory.is_dir():
            raise WalterRpcError(
                "INVALID_REQUEST",
                "output_dir must already exist",
                data={"output_dir": str(output_directory)},
            )
    if frame_object_name is not None and (
        not isinstance(frame_object_name, str) or not frame_object_name
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "frame_object_name must be a non-empty string when provided",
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
    destination_paths: dict[str, Path] = {}
    if output_directory is not None:
        if len(set(view_names)) != len(view_names):
            raise WalterRpcError(
                "INVALID_REQUEST",
                "views must not contain duplicates when publishing assets",
            )
        destination_paths = {
            name: (
                output_directory / f"{target_name}-{display_mode}-{name}.png"
            )
            for name in view_names
        }
        for output_path in destination_paths.values():
            if output_path.exists() and not overwrite:
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    "Viewport output already exists; set overwrite=true to replace it",
                    data={"output_path": str(output_path)},
                )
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
    reference_images: list[Any] = []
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
            if getattr(obj, "TypeId", "") == "Image::ImagePlane":
                reference_images.append(view_object)
            if display_mode == "wireframe":
                supported_modes = [str(mode) for mode in view_object.listDisplayModes()]
                if "Wireframe" in supported_modes:
                    view_object.DisplayMode = "Wireframe"

        images = []
        staged: list[tuple[Path, bytes]] = []
        for name in view_names:
            getattr(view, _VIEW_COMMANDS[name])()
            if display_mode == "wireframe":
                for reference_image in reference_images:
                    reference_image.Visibility = True
            pixel_scale_mm = None
            if frame_object_name is not None:
                pixel_scale_mm = _frame_calibrated_plane(
                    view,
                    target.Document,
                    frame_object_name,
                    name,
                    width_height,
                )
            else:
                view.fitAll()
            if display_mode == "wireframe":
                for reference_image in reference_images:
                    reference_image.Visibility = False
            fd, filename = tempfile.mkstemp(prefix=f"walter-{name}-", suffix=".png")
            os.close(fd)
            path = Path(filename)
            try:
                view.saveImage(str(path), width_height[0], width_height[1], "White")
                payload = path.read_bytes()
            finally:
                path.unlink(missing_ok=True)
            image = {
                "view": name,
                "mime_type": "image/png",
                "width": width_height[0],
                "height": width_height[1],
                "sha256": hashlib.sha256(payload).hexdigest(),
            }
            if pixel_scale_mm is not None:
                image["pixel_scale_mm"] = pixel_scale_mm
            if output_directory is not None:
                output_path = destination_paths[name]
                staged.append((output_path, payload))
                image["output_path"] = str(output_path)
                image["byte_size"] = len(payload)
            else:
                image["data_base64"] = base64.b64encode(payload).decode("ascii")
            images.append(image)
        _publish_viewport_batch(staged, overwrite=overwrite)
        result = {
            "doc_name": target_name,
            "display_mode": display_mode,
            "clip_plane": normalized_clip_plane,
            "images": images,
            **({"output_dir": str(output_directory)} if output_directory else {}),
            **({"frame_object_name": frame_object_name} if frame_object_name else {}),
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
