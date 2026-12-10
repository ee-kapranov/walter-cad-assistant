"""Native reference-image attachment for calibrated O.S.C.A.R. assets."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from walter_bridge.inspector import object_summary
from walter_bridge.protocol import WalterRpcError

_RASTER_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp"}
_MAX_IMAGE_BYTES = 50 * 1024 * 1024
_MAX_IMAGE_PIXELS = 50_000_000


def _finite_number(params: dict[str, Any], name: str, *, positive: bool = False) -> float:
    value = params.get(name)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be a number")
    result = float(value)
    if not math.isfinite(result) or (positive and result <= 0):
        qualifier = "positive and finite" if positive else "finite"
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be {qualifier}")
    return result


def _image_path(value: Any) -> tuple[Path, tuple[int, int]]:
    if not isinstance(value, str) or not value.strip():
        raise WalterRpcError("INVALID_REQUEST", "image_path must be a non-empty string")
    path = Path(value).expanduser().resolve()
    if not path.is_file():
        raise WalterRpcError(
            "ASSET_NOT_FOUND",
            f"Reference image does not exist or is not a file: {path}",
            data={"image_path": str(path)},
        )
    if path.stat().st_size > _MAX_IMAGE_BYTES:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Reference image exceeds the 50 MiB safety limit",
            data={"image_path": str(path)},
        )
    if path.suffix.casefold() not in _RASTER_SUFFIXES:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Reference image must be PNG, JPEG, or BMP",
            data={"image_path": str(path)},
        )
    try:
        with path.open("rb") as stream:
            header = stream.read(16)
    except OSError as exc:
        raise WalterRpcError(
            "ASSET_NOT_FOUND",
            f"Reference image is unreadable: {exc}",
            data={"image_path": str(path)},
        ) from exc
    supported_signature = (
        header.startswith(b"\x89PNG\r\n\x1a\n")
        or header.startswith(b"\xff\xd8\xff")
        or header.startswith(b"BM")
    )
    if not supported_signature:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Reference image content does not match a supported raster format",
            data={"image_path": str(path)},
        )
    try:
        from PIL import Image
    except ImportError as exc:
        raise WalterRpcError(
            "VERIFIER_UNAVAILABLE",
            "Pillow is unavailable for reference image verification",
        ) from exc
    try:
        with Image.open(path) as decoded:
            width, height = decoded.size
            if width * height > _MAX_IMAGE_PIXELS:
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    "Reference image exceeds the 50 megapixel safety limit",
                    data={"image_path": str(path)},
                )
            decoded.verify()
        with Image.open(path) as decoded:
            decoded.load()
    except WalterRpcError:
        raise
    except Exception as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Reference image could not be decoded: {exc}",
            data={"image_path": str(path)},
        ) from exc
    if width <= 0 or height <= 0:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Reference image dimensions could not be decoded",
            data={"image_path": str(path)},
        )
    return path, (width, height)


def _offset(value: Any) -> list[float]:
    if (
        not isinstance(value, (list, tuple))
        or len(value) != 3
        or any(
            isinstance(item, bool)
            or not isinstance(item, (int, float))
            or not math.isfinite(item)
            for item in value
        )
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "origin_offset_mm must contain three finite numbers",
        )
    return [float(item) for item in value]


def attach_reference_image(document: Any, app: Any, params: dict[str, Any]) -> dict[str, Any]:
    """Attach one calibrated raster to a native orthographic image plane."""
    path, image_dimensions = _image_path(params.get("image_path"))
    width = _finite_number(params, "width_mm", positive=True)
    height = _finite_number(params, "height_mm", positive=True)
    transparency = _finite_number(params, "transparency")
    if not 0 <= transparency <= 100:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "transparency must be from 0 to 100",
        )
    plane = params.get("plane")
    if plane not in {"XY", "XZ", "YZ"}:
        raise WalterRpcError("INVALID_REQUEST", "plane must be XY, XZ, or YZ")
    origin = _offset(params.get("origin_offset_mm"))
    raw_name = params.get("object_name", "OscarReferenceImage")
    if not isinstance(raw_name, str) or not raw_name:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "object_name must be a non-empty string when provided",
        )
    if document.getObject(raw_name) is not None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {raw_name!r} already exists",
            data={"object_name": raw_name},
        )
    image = document.addObject("Image::ImagePlane", raw_name)
    image.Label = str(params.get("label", "O.S.C.A.R. Reference Image"))
    image.ImageFile = str(path)
    image.XSize = width
    image.YSize = height
    if plane == "XY":
        rotation = app.Rotation()
    elif plane == "XZ":
        rotation = app.Rotation(app.Vector(1.0, 0.0, 0.0), 90.0)
    else:
        rotation = app.Rotation(app.Vector(0.0, 1.0, 0.0), -90.0)
    local_center = rotation.multVec(app.Vector(width / 2.0, height / 2.0, 0.0))
    image.Placement = app.Placement(
        app.Vector(
            origin[0] + local_center.x,
            origin[1] + local_center.y,
            origin[2] + local_center.z,
        ),
        rotation,
    )
    view_object = getattr(image, "ViewObject", None)
    if view_object is not None and hasattr(view_object, "Transparency"):
        view_object.Transparency = int(round(transparency))
    return {
        "object": object_summary(image, include_visibility=False),
        "image_path": str(path),
        "pixel_dimensions": list(image_dimensions),
        "plane": plane,
        "width_mm": width,
        "height_mm": height,
        "origin_offset_mm": origin,
        "placement_origin_mm": [
            float(image.Placement.Base.x),
            float(image.Placement.Base.y),
            float(image.Placement.Base.z),
        ],
        "transparency": transparency,
    }
