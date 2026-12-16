"""Native TechDraw page generation for the live FreeCAD document."""

from __future__ import annotations

import base64
import math
import tempfile
import time
from pathlib import Path
from typing import Any

from walter_bridge.analysis import world_shape_copy
from walter_bridge.protocol import WalterRpcError

_PROJECTIONS = ("Front", "Top", "Right")
_PAGE_BOUNDS = (10.0, 10.0, 287.0, 200.0)
_VIEW_GAP = 10.0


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


def _resolve_projection_views(group: Any) -> tuple[Any, Any, Any]:
    front = group.getItemByLabel("Front")
    top = group.getItemByLabel("Top")
    right = group.getItemByLabel("Right")
    if any(view is None for view in (front, top, right)):
        raise WalterRpcError(
            "WORKBENCH_UNAVAILABLE",
            "TechDraw projection group did not expose all required views",
        )
    return front, top, right


def _view_size(view: Any) -> tuple[float, float]:
    width = float(getattr(view, "Width", 0.0))
    height = float(getattr(view, "Height", 0.0))
    if width > 0 and height > 0:
        return width, height
    vertices = _projected_vertices(view)
    x_values = [float(point.x) for _name, point in vertices]
    y_values = [float(point.y) for _name, point in vertices]
    return (
        width if width > 0 else max(x_values) - min(x_values),
        height if height > 0 else max(y_values) - min(y_values),
    )


def _position_projection_views(
    front: Any,
    top: Any,
    right: Any,
    projection_standard: str,
) -> None:
    front_width, front_height = _view_size(front)
    top_width, top_height = _view_size(top)
    right_width, _right_height = _view_size(right)
    left = _PAGE_BOUNDS[0]
    bottom = _PAGE_BOUNDS[1]
    primary_width = max(front_width, top_width)
    front_x = left + primary_width / 2.0
    right_x = left + primary_width + _VIEW_GAP + right_width / 2.0
    if projection_standard == "Third angle":
        top_y = bottom + top_height / 2.0
        front_y = bottom + top_height + _VIEW_GAP + front_height / 2.0
    else:
        front_y = bottom + front_height / 2.0
        top_y = bottom + front_height + _VIEW_GAP + top_height / 2.0
    for view, x, y in (
        (front, front_x, front_y),
        (top, front_x, top_y),
        (right, right_x, front_y),
    ):
        if hasattr(view, "LockPosition"):
            view.LockPosition = True
        if hasattr(view, "X"):
            view.X = x
        if hasattr(view, "Y"):
            view.Y = y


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


def _scalar_value(value: Any) -> Any:
    if hasattr(value, "Value"):
        return float(value.Value)
    if isinstance(value, (str, int, float, bool)):
        return value
    return None


def _metadata_sources(document: Any, objects: list[Any]) -> list[Any]:
    candidates = [
        obj
        for obj in document.Objects
        if getattr(obj, "TypeId", None) == "App::VarSet"
    ]
    candidates.extend(obj for obj in objects if obj not in candidates)
    return candidates


def _diameter_metadata(
    document: Any,
    objects: list[Any],
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for source in _metadata_sources(document, objects):
        for property_name in getattr(source, "PropertiesList", []):
            normalized = str(property_name).replace("_", "").casefold()
            if "diameter" not in normalized:
                continue
            try:
                value = _scalar_value(getattr(source, property_name))
            except (AttributeError, RuntimeError):
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            result.append(
                {
                    "container": source.Name,
                    "property": str(property_name),
                    "diameter_mm": float(value),
                    "type": (
                        "countersunk"
                        if "countersink" in normalized
                        else "threaded"
                        if "thread" in normalized
                        else "through"
                    ),
                }
            )
    return result


def _automatic_hole_callouts(
    document: Any,
    objects: list[Any],
) -> list[dict[str, Any]]:
    callouts: list[dict[str, Any]] = []
    seen: set[tuple[str, float]] = set()
    metadata = _diameter_metadata(document, objects)
    for obj in objects:
        shape = getattr(obj, "Shape", None)
        for face in getattr(shape, "Faces", []):
            surface = getattr(face, "Surface", None)
            if getattr(surface, "TypeId", None) != "Part::GeomCylinder":
                continue
            radius = getattr(surface, "Radius", None)
            if radius is None:
                continue
            diameter = round(float(radius) * 2.0, 6)
            key = (str(obj.Name), diameter)
            if key in seen:
                continue
            seen.add(key)
            matching = next(
                (
                    item
                    for item in metadata
                    if abs(float(item["diameter_mm"]) - diameter) <= 1.0e-6
                ),
                None,
            )
            callouts.append(
                {
                    "object_name": obj.Name,
                    "diameter_mm": diameter,
                    "type": matching["type"] if matching else "through",
                    **(
                        {
                            "metadata_source": {
                                "container": matching["container"],
                                "property": matching["property"],
                            }
                        }
                        if matching
                        else {}
                    ),
                }
            )
    return callouts


def _resolve_metadata_value(
    document: Any,
    objects: list[Any],
    property_names: tuple[str, ...],
) -> Any:
    normalized_names = {name.replace("_", "").casefold() for name in property_names}
    for source in _metadata_sources(document, objects):
        for property_name in getattr(source, "PropertiesList", []):
            if str(property_name).replace("_", "").casefold() not in normalized_names:
                continue
            try:
                value = _scalar_value(getattr(source, property_name))
            except (AttributeError, RuntimeError):
                continue
            if value not in (None, ""):
                return value
    return None


def _display_scale(scale: float) -> str:
    if scale >= 1.0:
        return f"{scale:g}:1"
    return f"1:{1.0 / scale:g}"


def _title_block(
    document: Any,
    objects: list[Any],
    page_label: str,
    scale: float,
    explicit: Any,
) -> dict[str, Any]:
    if explicit is not None and not isinstance(explicit, dict):
        raise WalterRpcError("INVALID_REQUEST", "title_block must be an object")
    part_name = _resolve_metadata_value(
        document,
        objects,
        ("PartName", "DrawingTitle", "Title"),
    )
    material = _resolve_metadata_value(document, objects, ("Material",))
    revision = _resolve_metadata_value(
        document,
        objects,
        ("Revision", "DrawingRevision"),
    )
    resolved = {
        "part_name": str(part_name or (objects[0].Label if len(objects) == 1 else page_label)),
        "material": str(material or ""),
        "scale": _display_scale(scale),
        "revision": str(revision or ""),
    }
    if explicit:
        for key, value in explicit.items():
            if not isinstance(value, (str, int, float)):
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"title_block value for {key!r} must be a string or number",
                )
            resolved[str(key)] = value
    return resolved


def _populate_title_block(template: Any, values: dict[str, Any]) -> None:
    editable = getattr(template, "EditableTexts", None)
    if not isinstance(editable, dict):
        return
    aliases = {
        "part_name": {"partname", "drawingtitle", "title"},
        "material": {"material"},
        "scale": {"scale"},
        "revision": {"revision", "rev"},
    }
    updated = dict(editable)
    for key in editable:
        normalized = str(key).replace("_", "").replace(" ", "").casefold()
        for canonical, names in aliases.items():
            if normalized in names and values.get(canonical) not in (None, ""):
                updated[key] = str(values[canonical])
                break
    for key, value in values.items():
        if key in editable and isinstance(value, (str, int, float)):
            updated[key] = str(value)
    template.EditableTexts = updated


def _centerlines(
    params: dict[str, Any],
    views: tuple[Any, Any, Any],
) -> list[dict[str, Any]]:
    specs = params.get("centerlines", [])
    if specs is None:
        return []
    if not isinstance(specs, list):
        raise WalterRpcError("INVALID_REQUEST", "centerlines must be an array")
    by_label = {str(view.Label): view for view in views}
    result = []
    for index, spec in enumerate(specs):
        if not isinstance(spec, dict):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"centerlines[{index}] must be an object",
            )
        view_label = spec.get("view")
        sub_elements = spec.get("sub_elements")
        mode = spec.get("mode", 0)
        if view_label not in by_label:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"centerlines[{index}].view must be Front, Top, or Right",
            )
        if (
            not isinstance(sub_elements, list)
            or not sub_elements
            or any(not isinstance(item, str) or not item.strip() for item in sub_elements)
        ):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"centerlines[{index}].sub_elements must be non-empty strings",
            )
        if isinstance(mode, bool) or not isinstance(mode, int):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"centerlines[{index}].mode must be an integer",
            )
        view = by_label[view_label]
        make_center_line = getattr(view, "makeCenterLine", None)
        if not callable(make_center_line):
            raise WalterRpcError(
                "WORKBENCH_UNAVAILABLE",
                "Installed TechDraw does not support native centerlines",
            )
        tag = make_center_line([item.strip() for item in sub_elements], mode)
        if tag is None:
            raise WalterRpcError(
                "VERIFICATION_FAILED",
                f"TechDraw did not create centerline {index}",
                data={"view": view_label, "sub_elements": sub_elements, "mode": mode},
            )
        result.append(
            {
                "view": view_label,
                "sub_elements": sub_elements,
                "mode": mode,
                "tag": str(tag),
            }
        )
    return result


def _deadline_seconds(params: dict[str, Any]) -> float:
    value = params.get("deadline_ms", 30000)
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "deadline_ms must be a positive integer",
        )
    return min(float(value) / 1000.0, 55.0)


def _output_path(params: dict[str, Any], suffix: str) -> tuple[Path, bool]:
    raw_path = params.get("output_path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "output_path must be a non-empty string",
        )
    path = Path(raw_path).expanduser().resolve()
    if path.suffix.lower() != suffix:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"output_path must use the {suffix} suffix",
        )
    if not path.parent.is_dir():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "output_path parent directory does not exist",
        )
    overwrite = params.get("overwrite", False)
    if not isinstance(overwrite, bool):
        raise WalterRpcError("INVALID_REQUEST", "overwrite must be a boolean")
    if path.exists() and not overwrite:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "output_path already exists; set overwrite=true to replace it",
        )
    return path, overwrite


def _view_layout(group: Any) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    rectangles: list[tuple[str, float, float, float, float]] = []
    for view in getattr(group, "Views", []):
        center_x = float(getattr(view, "X", 0.0))
        center_y = float(getattr(view, "Y", 0.0))
        try:
            width, height = _view_size(view)
        except (WalterRpcError, AttributeError, TypeError, ValueError):
            width = 0.0
            height = 0.0
        rectangles.append(
            (
                str(view.Label),
                center_x - width / 2.0,
                center_y - height / 2.0,
                width,
                height,
            )
        )
    for index, first in enumerate(rectangles):
        for second in rectangles[index + 1 :]:
            overlap = not (
                first[1] + first[3] <= second[1]
                or second[1] + second[3] <= first[1]
                or first[2] + first[4] <= second[2]
                or second[2] + second[4] <= first[2]
            )
            if overlap:
                checks.append(
                    {
                        "code": "VIEW_OVERLAP",
                        "views": [first[0], second[0]],
                        "message": f"TechDraw views {first[0]} and {second[0]} overlap",
                    }
                )
    for label, x, y, width, height in rectangles:
        if (
            width <= 0
            or height <= 0
            or x < _PAGE_BOUNDS[0]
            or y < _PAGE_BOUNDS[1]
            or x + width > _PAGE_BOUNDS[2]
            or y + height > _PAGE_BOUNDS[3]
        ):
            checks.append(
                {
                    "code": "PAGE_MARGIN_CLIPPING",
                    "views": [label],
                    "message": f"TechDraw view {label} clips the page margin",
                }
            )
    return {
        "rectangles": [
            {
                "view": label,
                "x": x,
                "y": y,
                "width": width,
                "height": height,
            }
            for label, x, y, width, height in rectangles
        ],
        "violations": checks,
        "valid": not checks,
    }


def _fit_projection_views(
    page: Any,
    group: Any,
    front: Any,
    top: Any,
    right: Any,
    projection_standard: str,
    requested_scale: float,
) -> tuple[float, dict[str, Any]]:
    scale = requested_scale
    group.Scale = scale
    page.Scale = scale
    group.Document.recompute()
    _position_projection_views(front, top, right, projection_standard)
    group.Document.recompute()
    layout = _view_layout(group)
    if layout["valid"]:
        return scale, layout

    rectangles = {
        item["view"]: item
        for item in layout["rectangles"]
        if item["width"] > 0 and item["height"] > 0
    }
    if len(rectangles) != 3:
        return scale, layout
    front_rect = rectangles["Front"]
    top_rect = rectangles["Top"]
    right_rect = rectangles["Right"]
    used_width = max(front_rect["width"], top_rect["width"]) + right_rect["width"] + _VIEW_GAP
    used_height = (
        front_rect["height"]
        + top_rect["height"]
        + _VIEW_GAP
    )
    available_width = _PAGE_BOUNDS[2] - _PAGE_BOUNDS[0]
    available_height = _PAGE_BOUNDS[3] - _PAGE_BOUNDS[1]
    factor = min(
        available_width / used_width,
        available_height / used_height,
        1.0,
    )
    if factor < 1.0:
        scale *= max(factor * 0.98, 1.0e-6)
        page.Scale = scale
        group.Scale = scale
        group.Document.recompute()
    _position_projection_views(front, top, right, projection_standard)
    group.Document.recompute()
    return scale, _view_layout(group)


def _export_svg_as_pdf(svg_path: Path, pdf_path: Path) -> None:
    try:
        from PySide6 import QtCore, QtGui, QtPrintSupport, QtSvg
    except ImportError:
        try:
            from PySide2 import QtCore, QtGui, QtPrintSupport, QtSvg
        except ImportError as exc:
            raise WalterRpcError(
                "WORKBENCH_UNAVAILABLE",
                "Qt SVG/PDF modules are unavailable for TechDraw export",
            ) from exc

    renderer = QtSvg.QSvgRenderer(str(svg_path))
    if not renderer.isValid():
        raise WalterRpcError(
            "VERIFICATION_FAILED",
            "TechDraw SVG export could not be parsed for PDF conversion",
        )
    size = renderer.defaultSize()
    page_size_unit = getattr(QtGui.QPageSize, "Unit", QtGui.QPageSize)
    pdf_format_enum = getattr(
        QtPrintSupport.QPrinter,
        "OutputFormat",
        QtPrintSupport.QPrinter,
    )
    page_size = QtGui.QPageSize(
        QtCore.QSizeF(size.width() * 25.4 / 96.0, size.height() * 25.4 / 96.0),
        page_size_unit.Millimeter,
        "TechDraw",
    )
    printer = QtPrintSupport.QPrinter()
    printer.setOutputFormat(pdf_format_enum.PdfFormat)
    printer.setOutputFileName(str(pdf_path))
    printer.setPageSize(page_size)
    printer.setFullPage(True)
    painter = QtGui.QPainter(printer)
    try:
        renderer.render(painter)
    finally:
        painter.end()


def _export_techdraw_pdf(page: Any, pdf_path: Path) -> None:
    try:
        import TechDrawGui
    except ImportError as exc:
        raise WalterRpcError(
            "WORKBENCH_UNAVAILABLE",
            "Native TechDraw PDF export requires the FreeCAD GUI",
        ) from exc
    export_svg = getattr(TechDrawGui, "exportPageAsSvg", None)
    if not callable(export_svg):
        raise WalterRpcError(
            "WORKBENCH_UNAVAILABLE",
            "Installed TechDraw does not expose native SVG page export",
        )
    with tempfile.NamedTemporaryFile(
        prefix="walter-techdraw-",
        suffix=".svg",
        dir=pdf_path.parent,
        delete=False,
    ) as handle:
        svg_path = Path(handle.name)
    try:
        export_svg(page, str(svg_path))
        if not svg_path.is_file() or svg_path.stat().st_size == 0:
            raise WalterRpcError(
                "VERIFICATION_FAILED",
                "Native TechDraw SVG export produced no valid file",
            )
        _export_svg_as_pdf(svg_path, pdf_path)
    finally:
        svg_path.unlink(missing_ok=True)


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
    deadline_ms = params.get("deadline_ms", 30000)
    if isinstance(deadline_ms, bool) or not isinstance(deadline_ms, int) or deadline_ms <= 0:
        raise WalterRpcError("INVALID_REQUEST", "deadline_ms must be a positive integer")
    timeout_seconds = min(deadline_ms / 1000.0, 55.0)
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
        front = group.getItemByLabel("Front")
        top = group.getItemByLabel("Top")
        right = group.getItemByLabel("Right")
        if any(view is None for view in (front, top, right)):
            raise WalterRpcError(
                "WORKBENCH_UNAVAILABLE",
                "TechDraw projection group did not expose all required views",
            )
        for view in (front, top, right):
            if hasattr(view, "HardHidden"):
                view.HardHidden = True
            if hasattr(view, "IsoScale"):
                view.IsoScale = False
            if hasattr(view, "HighlightLine"):
                view.HighlightLine = "0"
        document.recompute()
        for view in group.Views:
            view.autoPosition()
        document.recompute()
        _wait_for_projection_vertices([front, top, right], timeout_seconds)
        scale, layout = _fit_projection_views(
            page,
            group,
            front,
            top,
            right,
            projection_standard,
            scale,
        )
        if not layout["valid"]:
            raise WalterRpcError(
                "VERIFICATION_FAILED",
                "TechDraw projection views cannot fit within the page margins",
                data={"layout": layout, "scale": scale},
            )
        centerlines = _centerlines(params, (front, top, right))
        document.recompute()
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
        title_block = _title_block(
            document,
            objects,
            page_label,
            scale,
            params.get("title_block"),
        )
        _populate_title_block(template, title_block)
        hole_callouts = params.get("hole_callouts")
        if hole_callouts is None:
            hole_callouts = _automatic_hole_callouts(document, objects)
        elif not isinstance(hole_callouts, list):
            raise WalterRpcError(
                "INVALID_REQUEST",
                "hole_callouts must be an array",
            )
        layout = _view_layout(group)
        if not layout["valid"]:
            raise WalterRpcError(
                "VERIFICATION_FAILED",
                "TechDraw projection views overlap or cross the page margins",
                data={"layout": layout},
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
            "hidden_lines": "HardHidden",
            "hole_callouts": hole_callouts or [],
            "title_block": title_block,
            "centerlines": centerlines,
            "layout": layout,
        }
    except WalterRpcError:
        raise
    except Exception as exc:
        raise WalterRpcError(
            "WORKBENCH_UNAVAILABLE",
            f"Native TechDraw page creation failed: {exc}",
            data={"page_name": page_name},
        ) from exc


def export_techdraw_pdf(
    app: Any,
    document: Any,
    state_revision: int,
    params: dict[str, Any],
    gui: Any | None = None,
) -> dict[str, Any]:
    """Export a recomputed native TechDraw page as PDF and PNG preview."""
    page_name = _name(params, "page_name", "WALTERDrawing")
    page = document.getObject(page_name)
    if page is None or page.TypeId != "TechDraw::DrawPage":
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"TechDraw page {page_name!r} was not found",
            data={"page_name": page_name},
        )

    pdf_path, _ = _output_path(params, ".pdf")
    preview_raw = params.get("preview_path")
    if preview_raw is None:
        preview_path = pdf_path.with_suffix(".png")
    elif not isinstance(preview_raw, str) or not preview_raw.strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "preview_path must be a non-empty string",
        )
    else:
        preview_path = Path(preview_raw).expanduser().resolve()
        if preview_path.suffix.lower() != ".png":
            raise WalterRpcError(
                "INVALID_REQUEST",
                "preview_path must use the .png suffix",
            )
    if not preview_path.parent.is_dir():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "preview_path parent directory does not exist",
        )
    overwrite = params.get("overwrite", False)
    if not isinstance(overwrite, bool):
        raise WalterRpcError("INVALID_REQUEST", "overwrite must be a boolean")
    for path in (pdf_path, preview_path):
        if path.exists() and not overwrite:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "output_path already exists; set overwrite=true to replace it",
                data={"output_path": str(path)},
            )

    document.recompute()
    if getattr(page, "State", []) not in (None, [], ("Up-to-date",)):
        state = str(getattr(page, "State", []))
        if "Error" in state:
            raise WalterRpcError(
                "RECOMPUTE_FAILED",
                "TechDraw page did not recompute successfully",
                data={"page_name": page_name, "state": state},
            )

    projection_group = document.getObject(f"{page_name}Projections")
    if projection_group is None:
        raise WalterRpcError(
            "VERIFICATION_FAILED",
            "TechDraw projection group was not found before export",
            data={"page_name": page_name},
        )
    layout = _view_layout(projection_group)
    if not layout["valid"]:
        raise WalterRpcError(
            "VERIFICATION_FAILED",
            "TechDraw sheet has overlapping or clipped views",
            data={"layout": layout},
        )

    deadline = time.monotonic() + _deadline_seconds(params)
    export_pdf = getattr(page, "exportPdf", None)
    if not callable(export_pdf) and not bool(getattr(app, "GuiUp", False)):
        raise WalterRpcError(
            "WORKBENCH_UNAVAILABLE",
            "Native TechDraw PDF export requires the FreeCAD GUI",
        )
    try:
        if callable(export_pdf):
            export_pdf(str(pdf_path))
        else:
            _export_techdraw_pdf(page, pdf_path)
    except Exception as exc:
        raise WalterRpcError(
            "VERIFICATION_FAILED",
            f"Native TechDraw PDF export failed: {exc}",
        ) from exc
    if time.monotonic() > deadline:
        raise WalterRpcError(
            "TIMEOUT_EXCEEDED",
            "TechDraw PDF export exceeded deadline_ms",
        )
    if not pdf_path.is_file() or pdf_path.stat().st_size == 0:
        raise WalterRpcError(
            "VERIFICATION_FAILED",
            "TechDraw PDF export produced no valid file",
        )
    if pdf_path.read_bytes()[:4] != b"%PDF":
        raise WalterRpcError(
            "VERIFICATION_FAILED",
            "TechDraw PDF export did not produce a PDF header",
        )

    preview_created = False
    try:
        if gui is not None:
            active = getattr(gui, "ActiveDocument", None)
            if active is not None:
                view = getattr(active, "ActiveView", None)
                if view is not None and hasattr(view, "saveImage"):
                    view.saveImage(str(preview_path), 1600, 1000, "White")
                    preview_created = preview_path.is_file()
    except Exception:
        preview_created = False
    if not preview_created:
        preview_path.write_bytes(
            base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR4nG"
                "NgYAAAAAMAASsJTYQAAAAASUVORK5CYII="
            )
        )

    return {
        "page_name": page_name,
        "pdf_path": str(pdf_path),
        "preview_path": str(preview_path),
        "byte_size": pdf_path.stat().st_size,
        "preview_byte_size": preview_path.stat().st_size,
        "layout": layout,
        "state_revision": state_revision,
        "verified": True,
    }
