"""Native TechDraw page generation for the live FreeCAD document."""

from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Any

from walter_bridge.analysis import world_shape_copy
from walter_bridge.protocol import WalterRpcError

_PROJECTIONS = ("Front", "Top", "Right")


def _object_names(params: dict[str, Any]) -> list[str]:
    value = params.get("object_names")
    if not isinstance(value, list) or not value:
        raise WalterRpcError("INVALID_REQUEST", "object_names must be a non-empty array")
    names = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"object_names[{index}] must be a non-empty string",
            )
        names.append(item.strip())
    if len(set(names)) != len(names):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "object_names must not contain duplicates",
        )
    return names


def _name(params: dict[str, Any], property_name: str, default: str) -> str:
    value = params.get(property_name, default)
    if not isinstance(value, str) or not value.strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{property_name} must be a non-empty string",
        )
    return value.strip()


def _positive_scale(params: dict[str, Any]) -> float:
    value = params.get("scale", 1.0)
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        or float(value) <= 0
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "scale must be a finite positive number",
        )
    return float(value)


def _template_path(app: Any, params: dict[str, Any]) -> Path:
    raw_path = params.get("template_path")
    if raw_path is None:
        path = Path(app.getResourceDir()) / "Mod/TechDraw/Templates"
        path /= "Default_Template_A4_Landscape.svg"
    elif not isinstance(raw_path, str) or not raw_path.strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "template_path must be a non-empty string when provided",
        )
    else:
        path = Path(raw_path).expanduser().resolve()
    if not path.is_file():
        raise WalterRpcError(
            "WORKBENCH_UNAVAILABLE",
            "TechDraw SVG template was not found",
            data={"template_path": str(path)},
        )
    return path


def _projection_standard(params: dict[str, Any]) -> str:
    value = params.get("projection_standard", "first_angle")
    mapping = {
        "first_angle": "First angle",
        "third_angle": "Third angle",
    }
    if value not in mapping:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "projection_standard must be first_angle or third_angle",
        )
    return mapping[value]


def _projected_vertices(view: Any) -> list[tuple[str, Any]]:
    count = len(view.getVisibleVertexes()) + len(view.getHiddenVertexes())
    vertices: list[tuple[str, Any]] = []
    for index in range(count):
        try:
            point = view.getVertexByIndex(index).Point
        except (AttributeError, RuntimeError, ValueError):
            continue
        vertices.append((f"Vertex{index}", point))
    if len(vertices) < 2:
        raise WalterRpcError(
            "VERIFICATION_FAILED",
            "TechDraw projection did not expose enough geometry vertices",
            data={"view": view.Label},
        )
    return vertices


def _extreme_references(
    view: Any,
    axis: str,
) -> tuple[list[str], float]:
    vertices = _projected_vertices(view)
    minimum = min(vertices, key=lambda item: float(getattr(item[1], axis)))
    maximum = max(vertices, key=lambda item: float(getattr(item[1], axis)))
    value = float(getattr(maximum[1], axis) - getattr(minimum[1], axis))
    if value <= 0:
        raise WalterRpcError(
            "VERIFICATION_FAILED",
            "TechDraw projection produced a zero-length overall dimension",
            data={"view": view.Label, "axis": axis},
        )
    return [minimum[0], maximum[0]], value


def _wait_for_projection_vertices(views: list[Any], timeout_seconds: float = 5.0) -> None:
    try:
        from PySide import QtCore
    except ImportError:
        QtCore = None
    application = QtCore.QCoreApplication.instance() if QtCore is not None else None
    deadline = time.monotonic() + timeout_seconds
    while True:
        ready = all(
            len(view.getVisibleVertexes()) + len(view.getHiddenVertexes()) >= 2
            for view in views
        )
        if ready:
            return
        if time.monotonic() >= deadline:
            raise WalterRpcError(
                "TIMEOUT_EXCEEDED",
                "TechDraw projection geometry did not finish within the deadline",
                data={"views": [view.Label for view in views]},
            )
        if application is not None:
            application.processEvents()
        time.sleep(0.01)


def _dimension(
    document: Any,
    page: Any,
    view: Any,
    name: str,
    label: str,
    dimension_type: str,
    axis: str,
) -> dict[str, Any]:
    references, expected_value = _extreme_references(view, axis)
    dimension = document.addObject("TechDraw::DrawViewDimension", name)
    dimension.Label = label
    page.addView(dimension)
    dimension.Type = dimension_type
    dimension.References2D = [(view, tuple(references))]
    return {
        "Name": dimension.Name,
        "Label": dimension.Label,
        "Type": dimension_type,
        "view": view.Label,
        "expected_value": expected_value,
    }


def create_techdraw_page(
    app: Any,
    document: Any,
    params: dict[str, Any],
) -> dict[str, Any]:
    """Create one native three-view TechDraw page in the active transaction."""
    try:
        import Part
        import TechDraw  # noqa: F401
    except ImportError as exc:
        raise WalterRpcError(
            "WORKBENCH_UNAVAILABLE",
            "FreeCAD TechDraw workbench modules are unavailable",
        ) from exc

    names = _object_names(params)
    page_name = _name(params, "page_name", "WALTERDrawing")
    page_label = _name(params, "page_label", "WALTER Drawing")
    if document.getObject(page_name) is not None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {page_name!r} already exists",
            data={"object_name": page_name},
        )
    scale = _positive_scale(params)
    template_path = _template_path(app, params)
    projection_standard = _projection_standard(params)
    objects = []
    shapes = []
    for name in names:
        obj = document.getObject(name)
        if obj is None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Object {name!r} was not found",
                data={"object_name": name},
            )
        shape = world_shape_copy(obj)
        if shape.isNull() or not len(shape.Faces):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Object {name!r} does not contain drawable geometry",
                data={"object_name": name},
            )
        if not shape.isValid():
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Object {name!r} has invalid geometry",
                data={"object_name": name},
            )
        objects.append(obj)
        shapes.append(shape)
    compound = Part.makeCompound(shapes)
    box = compound.BoundBox
    if any(length <= 0 for length in (box.XLength, box.YLength, box.ZLength)):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "TechDraw overall dimensions require three-dimensional source geometry",
        )

    template = None
    try:
        page = document.addObject("TechDraw::DrawPage", page_name)
        page.Label = page_label
        page.Scale = scale
        page.ProjectionType = projection_standard
        template = document.addObject(
            "TechDraw::DrawSVGTemplate",
            f"{page_name}Template",
        )
        template.Template = str(template_path)
        page.Template = template
        group = document.addObject(
            "TechDraw::DrawProjGroup",
            f"{page_name}Projections",
        )
        page.addView(group)
        group.Source = objects
        group.ScaleType = "Page"
        group.Scale = scale
        group.ProjectionType = projection_standard
        for projection in _PROJECTIONS:
            if group.addProjection(projection) is None:
                raise WalterRpcError(
                    "WORKBENCH_UNAVAILABLE",
                    f"TechDraw could not create the {projection} projection",
                    data={"projection": projection},
                )
        document.recompute()
        for view in group.Views:
            view.autoPosition()
        document.recompute()

        front = group.getItemByLabel("Front")
        top = group.getItemByLabel("Top")
        right = group.getItemByLabel("Right")
        if any(view is None for view in (front, top, right)):
            raise WalterRpcError(
                "WORKBENCH_UNAVAILABLE",
                "TechDraw projection group did not expose all required views",
            )
        _wait_for_projection_vertices([front, top, right])
        dimensions = [
            _dimension(
                document,
                page,
                front,
                f"{page_name}OverallWidth",
                f"{page_name} Overall Width",
                "DistanceX",
                "x",
            ),
            _dimension(
                document,
                page,
                front,
                f"{page_name}OverallHeight",
                f"{page_name} Overall Height",
                "DistanceY",
                "y",
            ),
            _dimension(
                document,
                page,
                right,
                f"{page_name}OverallDepth",
                f"{page_name} Overall Depth",
                "DistanceX",
                "x",
            ),
        ]
        document.recompute()
        dimension_objects = [
            document.getObject(item["Name"]) for item in dimensions
        ]
        if any(
            dimension is None
            or dimension.TypeId != "TechDraw::DrawViewDimension"
            or not dimension.References2D
            for dimension in dimension_objects
        ):
            raise WalterRpcError(
                "VERIFICATION_FAILED",
                "TechDraw did not create linked native dimensions",
            )
        return {
            "page": {
                "Name": page.Name,
                "Label": page.Label,
                "TypeId": page.TypeId,
            },
            "template": {
                "Name": template.Name,
                "TypeId": template.TypeId,
                "path": str(template_path),
            },
            "projection_group": {
                "Name": group.Name,
                "TypeId": group.TypeId,
                "views": [
                    {"Name": view.Name, "Label": view.Label, "TypeId": view.TypeId}
                    for view in group.Views
                ],
            },
            "dimensions": dimensions,
            "source_object_names": names,
            "projection_standard": params.get("projection_standard", "first_angle"),
            "scale": scale,
        }
    except WalterRpcError:
        raise
    except Exception as exc:
        raise WalterRpcError(
            "WORKBENCH_UNAVAILABLE",
            f"Native TechDraw page creation failed: {exc}",
            data={"page_name": page_name},
        ) from exc
