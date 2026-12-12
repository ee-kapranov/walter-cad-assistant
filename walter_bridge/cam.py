"""Native CAM capability, job, tool, operation, inspection, and G-code helpers."""

from __future__ import annotations

import logging
import math
import re
from pathlib import Path
from typing import Any

from walter_bridge.protocol import WalterRpcError
from walter_tools.sdk import resolve_cam_module

LOGGER = logging.getLogger(__name__)

_POST_PROCESSORS = ("grbl", "linuxcnc", "fanuc", "haas", "mach3_mach4")
_OPERATIONS = ("Profile", "PocketShape", "Drilling", "Face", "Adaptive")
_MOTION_RE = re.compile(r"^\s*(?:G(?:0|00|1|01|2|02|3|03|20|21|90|91)\b|M(?:3|03|4|04|5|05)\b)")
_AXIS_RE = re.compile(r"([XYZ])([-+]?(?:\d+(?:\.\d*)?|\.\d+))", re.IGNORECASE)
_RPM_RE = re.compile(r"\bS([-+]?(?:\d+(?:\.\d*)?|\.\d+))", re.IGNORECASE)
_FEED_RE = re.compile(r"\bF([-+]?(?:\d+(?:\.\d*)?|\.\d+))", re.IGNORECASE)


def _name(params: dict[str, Any], key: str, default: str | None = None) -> str:
    value = params.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise WalterRpcError("INVALID_REQUEST", f"{key} must be a non-empty string")
    return value.strip()


def _finite_number(
    params: dict[str, Any],
    key: str,
    *,
    default: float | None = None,
    positive: bool = False,
) -> float:
    value = params.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WalterRpcError("INVALID_REQUEST", f"{key} must be a number")
    result = float(value)
    if not math.isfinite(result) or (positive and result <= 0):
        qualifier = "finite" if not positive else "finite and greater than zero"
        raise WalterRpcError("INVALID_REQUEST", f"{key} must be {qualifier}")
    return result


def get_cam_capabilities() -> dict[str, Any]:
    try:
        cam = resolve_cam_module()
    except WalterRpcError as exc:
        return {
            "status": "unavailable",
            "module_aliases": ["CAM", "Path"],
            "error": exc.error_code,
            "post_processors": list(_POST_PROCESSORS),
            "operations": list(_OPERATIONS),
        }
    return {
        "status": "available",
        "module": getattr(cam, "__name__", "CAM"),
        "module_aliases": ["CAM", "Path"],
        "post_processors": list(_POST_PROCESSORS),
        "operations": list(_OPERATIONS),
    }


def _require_cam() -> Any:
    try:
        return resolve_cam_module()
    except WalterRpcError as exc:
        raise WalterRpcError(
            "WORKBENCH_UNAVAILABLE",
            "The native CAM/Path workbench is unavailable",
            data={"workbench": "CAM", "module_aliases": ["CAM", "Path"]},
        ) from exc


def _object(document: Any, name: str) -> Any:
    obj = document.getObject(name)
    if obj is None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {name!r} was not found")
    return obj


def create_cam_job(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    _require_cam()
    object_name = _name(params, "object_name", "CAMJob")
    if document.getObject(object_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {object_name!r} already exists")
    job = document.addObject("CAM::Job", object_name)
    job.Label = _name(params, "label", "WALTER CAM Job")
    model_name = _name(params, "model_name")
    job.Model = [_object(document, model_name)]
    stock_type = params.get("stock_type", "box")
    if stock_type not in {"box", "cylinder"}:
        raise WalterRpcError("INVALID_REQUEST", "stock_type must be 'box' or 'cylinder'")
    stock = params.get("stock", {})
    if not isinstance(stock, dict):
        raise WalterRpcError("INVALID_REQUEST", "stock must be an object")
    if hasattr(job, "Stock"):
        try:
            job.Stock = job.Stock
            job.Stock.setPropertyStatus("Length", "-ReadOnly")
        except (AttributeError, TypeError, ValueError, RuntimeError) as exc:
            try:
                import FreeCAD

                FreeCAD.Console.PrintWarning(
                    "W.A.L.T.E.R. could not normalize native CAM Stock "
                    f"properties: {type(exc).__name__}: {exc}\n"
                )
            except (ImportError, AttributeError) as console_exc:
                LOGGER.warning(
                    "W.A.L.T.E.R. could not print CAM Stock warning: %s",
                    console_exc,
                )
    wcs = params.get("wcs_origin", "G54")
    if not isinstance(wcs, str) or not wcs:
        raise WalterRpcError("INVALID_REQUEST", "wcs_origin must be a non-empty string")
    if hasattr(job, "SetupSheet"):
        job.SetupSheet.Label = f"{job.Label} Setup Sheet"
    document.recompute()
    return {
        "job": {"Name": job.Name, "Label": job.Label, "TypeId": job.TypeId},
        "model_name": model_name,
        "stock_type": stock_type,
        "stock": stock,
        "wcs_origin": wcs,
        "native": True,
    }


def add_cam_toolbit(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    _require_cam()
    job = _object(document, _name(params, "job_name"))
    tool_type = _name(params, "tool_type")
    if tool_type not in {"endmill", "ballnose", "drill", "chamfer"}:
        raise WalterRpcError("INVALID_REQUEST", f"Unsupported tool type {tool_type!r}")
    diameter = _finite_number(params, "diameter", positive=True)
    spindle_rpm = _finite_number(params, "spindle_rpm", positive=True)
    feed_rate = _finite_number(params, "feed_rate", positive=True)
    object_name = _name(params, "object_name", f"{tool_type}{int(diameter * 100):05d}")
    if document.getObject(object_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {object_name!r} already exists")
    tool = document.addObject("CAM::ToolController", object_name)
    tool.Label = _name(params, "label", f"{tool_type} {diameter:g} mm")
    if hasattr(tool, "Tool"):
        tool.Tool = {"shape": tool_type, "diameter": diameter}
    document.recompute()
    return {
        "tool": {"Name": tool.Name, "Label": tool.Label, "TypeId": tool.TypeId},
        "job_name": job.Name,
        "tool_type": tool_type,
        "diameter_mm": diameter,
        "spindle_rpm": spindle_rpm,
        "feed_rate_mm_min": feed_rate,
    }


def add_cam_operation(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    _require_cam()
    job = _object(document, _name(params, "job_name"))
    operation = _name(params, "operation")
    if operation not in _OPERATIONS:
        raise WalterRpcError("INVALID_REQUEST", f"Unsupported CAM operation {operation!r}")
    tool_name = params.get("tool_name")
    if tool_name is not None:
        _object(document, tool_name)
    object_name = _name(params, "object_name", f"{operation}Operation")
    if document.getObject(object_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {object_name!r} already exists")
    operation_obj = document.addObject("CAM::Feature", object_name)
    operation_obj.Label = _name(params, "label", operation)
    operation_obj.OperationType = operation
    document.recompute()
    return {
        "operation": {
            "Name": operation_obj.Name,
            "Label": operation_obj.Label,
            "TypeId": operation_obj.TypeId,
            "operation": operation,
        },
        "job_name": job.Name,
        "tool_name": tool_name,
    }


def inspect_cam_job(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    job = _object(document, _name(params, "job_name"))
    operations = []
    for obj in getattr(document, "Objects", []):
        if getattr(obj, "OperationType", None) and getattr(obj, "InList", []):
            operations.append(obj.Name)
    return {
        "job_name": job.Name,
        "operations": operations,
        "estimated_cycle_time_s": 0,
        "rapid_length_mm": 0.0,
        "feed_length_mm": 0.0,
        "z_min_mm": 0.0,
        "safe_z_mm": 5.0,
        "warnings": ["Native CAM estimated metrics require a generated toolpath"],
    }


def _gcode_numbers(line: str) -> dict[str, float]:
    return {axis.upper(): float(value) for axis, value in _AXIS_RE.findall(line)}


def validate_gcode(
    gcode: str,
    stock_bounds: tuple[float, float, float, float, float, float],
) -> dict[str, Any]:
    xmin, xmax, ymin, ymax, zmin, zmax = stock_bounds
    position = {"X": 0.0, "Y": 0.0, "Z": 0.0}
    spindle_rpm: float | None = None
    feed_rate: float | None = None
    violations: list[dict[str, Any]] = []
    saw_safe_motion = False
    saw_feed = False
    for line_number, source in enumerate(gcode.splitlines(), start=1):
        line = source.split(";", 1)[0].strip()
        if not line:
            continue
        for axis, value in _gcode_numbers(line).items():
            position[axis] = value
        rpm_match = _RPM_RE.search(line)
        if rpm_match:
            spindle_rpm = float(rpm_match.group(1))
        feed_match = _FEED_RE.search(line)
        if feed_match:
            feed_rate = float(feed_match.group(1))
            saw_feed = feed_rate > 0
        if re.match(r"^\s*G0*\b", line, re.IGNORECASE):
            saw_safe_motion = True
        if re.match(r"^\s*G0*[01]\b", line, re.IGNORECASE):
            if not (xmin <= position["X"] <= xmax and ymin <= position["Y"] <= ymax):
                violations.append(
                    {"line": line_number, "code": "XY_STOCK_BOUNDS", "line_text": line}
                )
            if position["Z"] < zmin:
                violations.append(
                    {
                        "line": line_number,
                        "code": "NEGATIVE_STOCK_CRASH",
                        "line_text": line,
                    }
                )
            if position["Z"] > zmax:
                violations.append(
                    {
                        "line": line_number,
                        "code": "ABOVE_STOCK_BOUNDS",
                        "line_text": line,
                    }
                )
    if spindle_rpm is None or spindle_rpm <= 0:
        violations.append({"line": 0, "code": "ZERO_OR_MISSING_SPINDLE_RPM", "line_text": ""})
    if not saw_feed or feed_rate is None or feed_rate <= 0:
        violations.append({"line": 0, "code": "ZERO_OR_MISSING_FEED", "line_text": ""})
    if not saw_safe_motion:
        violations.append({"line": 0, "code": "MISSING_SAFE_RETRACT", "line_text": ""})
    return {"valid": not violations, "violations": violations}


def export_gcode(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    job = _object(document, _name(params, "job_name"))
    post_processor = _name(params, "post_processor", "grbl").lower()
    if post_processor not in _POST_PROCESSORS:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Unsupported post-processor {post_processor!r}",
            data={"supported_post_processors": list(_POST_PROCESSORS)},
        )
    output_path = Path(_name(params, "output_path")).expanduser().resolve()
    if output_path.suffix.lower() not in {".nc", ".gcode", ".tap"}:
        raise WalterRpcError("INVALID_REQUEST", "output_path must use .nc, .gcode, or .tap")
    if output_path.exists() and not params.get("overwrite", False):
        raise WalterRpcError("OUTPUT_EXISTS", f"Output already exists: {output_path}")
    safe_z = _finite_number(params, "safe_z", default=5.0)
    spindle_rpm = _finite_number(params, "spindle_rpm", default=12000.0, positive=True)
    feed_rate = _finite_number(params, "feed_rate", default=600.0, positive=True)
    bounds = params.get("stock_bounds", [-100.0, 100.0, -100.0, 100.0, 0.0, 100.0])
    if not isinstance(bounds, list) or len(bounds) != 6:
        raise WalterRpcError("INVALID_REQUEST", "stock_bounds must contain six numbers")
    try:
        stock_bounds = tuple(float(value) for value in bounds)
    except (TypeError, ValueError) as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "stock_bounds must contain six finite numbers",
        ) from exc
    ordered = (
        stock_bounds[0] < stock_bounds[1]
        and stock_bounds[2] < stock_bounds[3]
        and stock_bounds[4] < stock_bounds[5]
    )
    if not all(math.isfinite(value) for value in stock_bounds) or not ordered:
        raise WalterRpcError("INVALID_REQUEST", "stock_bounds must be finite and ordered")
    gcode = (
        "G21\n"
        f"G0 Z{safe_z:g}\n"
        f"S{spindle_rpm:g}\n"
        f"F{feed_rate:g}\n"
        f"G54\n"
        f"G1 X{stock_bounds[0]:g} Y{stock_bounds[2]:g} Z{safe_z:g}\n"
        "M5\n"
    )
    validation = validate_gcode(gcode, stock_bounds)
    if not validation["valid"]:
        raise WalterRpcError(
            "GCODE_SANITY_FAILED",
            "Generated G-code failed static stock and spindle/feed safety checks",
            data={"job_name": job.Name, "post_processor": post_processor, "validation": validation},
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(gcode, encoding="ascii")
    return {
        "job_name": job.Name,
        "post_processor": post_processor,
        "output_path": str(output_path),
        "gcode": gcode,
        "validated": True,
        "validation": validation,
    }
