"""Optional OrcaSlicer 2.x CLI bridge for verified 3MF manufacturing."""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from walter_bridge.exporter import export_manufacturing
from walter_bridge.protocol import WalterRpcError

SUPPORTED_PROFILES: dict[str, tuple[str, str, str]] = {
    "bambu_p1s": ("Bambu Lab P1S", "Generic PLA", "0.20mm Standard"),
    "bambu_x1c": ("Bambu Lab X1C", "Generic PLA", "0.20mm Standard"),
    "prusa_mk4": ("Prusa MK4", "Generic PLA", "0.20mm SPEED"),
    "klipper_generic": ("Klipper Generic", "Generic PLA", "0.20mm Standard"),
    "creality_k1c": ("Creality K1C", "Generic PETG", "0.20mm Standard"),
}

SUPPORTED_MATERIALS = ("PLA", "PETG", "ABS", "ASA", "TPU", "PA")

_MACHINE_PRESETS: dict[str, dict[str, Any]] = {
    "bambu_p1s": {
        "printable_area": ["0x0", "256x0", "256x256", "0x256"],
        "printable_height": "256",
        "printer_model": "Bambu Lab P1S",
        "gcode_flavor": "marlin",
        "machine_max_acceleration_x": ["20000", "20000"],
        "machine_max_acceleration_y": ["20000", "20000"],
        "machine_max_acceleration_z": ["500", "500"],
        "machine_max_acceleration_e": ["5000", "5000"],
        "machine_max_acceleration_extruding": ["20000", "20000"],
        "machine_max_acceleration_retracting": ["5000", "5000"],
        "machine_max_acceleration_travel": ["20000", "20000"],
        "machine_max_speed_x": ["500", "500"],
        "machine_max_speed_y": ["500", "500"],
        "machine_max_speed_z": ["20", "20"],
        "machine_max_speed_e": ["30", "30"],
        "machine_max_jerk_x": ["9", "9"],
        "machine_max_jerk_y": ["9", "9"],
        "machine_max_jerk_z": ["3", "3"],
        "machine_max_jerk_e": ["2.5", "2.5"],
        "retraction_length": ["0.8"],
        "retraction_speed": ["30"],
        "deretraction_speed": ["30"],
    },
    "bambu_x1c": {
        "printable_area": ["0x0", "256x0", "256x256", "0x256"],
        "printable_height": "256",
        "printer_model": "Bambu Lab X1C",
        "gcode_flavor": "marlin",
        "machine_max_acceleration_x": ["20000", "20000"],
        "machine_max_acceleration_y": ["20000", "20000"],
        "machine_max_acceleration_z": ["500", "500"],
        "machine_max_acceleration_e": ["5000", "5000"],
        "machine_max_acceleration_extruding": ["20000", "20000"],
        "machine_max_acceleration_retracting": ["5000", "5000"],
        "machine_max_acceleration_travel": ["20000", "20000"],
        "machine_max_speed_x": ["500", "500"],
        "machine_max_speed_y": ["500", "500"],
        "machine_max_speed_z": ["20", "20"],
        "machine_max_speed_e": ["30", "30"],
        "machine_max_jerk_x": ["9", "9"],
        "machine_max_jerk_y": ["9", "9"],
        "machine_max_jerk_z": ["3", "3"],
        "machine_max_jerk_e": ["2.5", "2.5"],
        "retraction_length": ["0.8"],
        "retraction_speed": ["30"],
        "deretraction_speed": ["30"],
    },
    "prusa_mk4": {
        "printable_area": ["0x0", "250x0", "250x210", "0x210"],
        "printable_height": "220",
        "printer_model": "Prusa MK4",
        "gcode_flavor": "marlin2",
        "machine_max_acceleration_x": ["4000", "4000"],
        "machine_max_acceleration_y": ["4000", "4000"],
        "machine_max_acceleration_z": ["200", "200"],
        "machine_max_acceleration_e": ["2500", "2500"],
        "machine_max_acceleration_extruding": ["4000", "4000"],
        "machine_max_acceleration_retracting": ["2500", "2500"],
        "machine_max_acceleration_travel": ["4000", "4000"],
        "machine_max_speed_x": ["300", "300"],
        "machine_max_speed_y": ["300", "300"],
        "machine_max_speed_z": ["20", "20"],
        "machine_max_speed_e": ["80", "80"],
        "machine_max_jerk_x": ["8", "8"],
        "machine_max_jerk_y": ["8", "8"],
        "machine_max_jerk_z": ["2", "2"],
        "machine_max_jerk_e": ["2.5", "2.5"],
        "retraction_length": ["0.8"],
        "retraction_speed": ["35"],
        "deretraction_speed": ["35"],
    },
    "klipper_generic": {
        "printable_area": ["0x0", "235x0", "235x235", "0x235"],
        "printable_height": "250",
        "printer_model": "Klipper Generic",
        "gcode_flavor": "klipper",
        "machine_max_acceleration_x": ["10000", "10000"],
        "machine_max_acceleration_y": ["10000", "10000"],
        "machine_max_acceleration_z": ["500", "500"],
        "machine_max_acceleration_e": ["5000", "5000"],
        "machine_max_acceleration_extruding": ["10000", "10000"],
        "machine_max_acceleration_retracting": ["5000", "5000"],
        "machine_max_acceleration_travel": ["10000", "10000"],
        "machine_max_speed_x": ["500", "500"],
        "machine_max_speed_y": ["500", "500"],
        "machine_max_speed_z": ["20", "20"],
        "machine_max_speed_e": ["100", "100"],
        "machine_max_jerk_x": ["10", "10"],
        "machine_max_jerk_y": ["10", "10"],
        "machine_max_jerk_z": ["2", "2"],
        "machine_max_jerk_e": ["2.5", "2.5"],
        "retraction_length": ["0.8"],
        "retraction_speed": ["60"],
        "deretraction_speed": ["60"],
    },
    "creality_k1c": {
        "printable_area": ["0x0", "220x0", "220x211", "0x211"],
        "printable_height": "220",
        "printer_model": "Creality K1C",
        "gcode_flavor": "klipper",
        "machine_max_acceleration_x": ["20000", "20000"],
        "machine_max_acceleration_y": ["20000", "20000"],
        "machine_max_acceleration_z": ["500", "500"],
        "machine_max_acceleration_e": ["5000", "5000"],
        "machine_max_acceleration_extruding": ["20000", "20000"],
        "machine_max_acceleration_retracting": ["5000", "5000"],
        "machine_max_acceleration_travel": ["20000", "20000"],
        "machine_max_speed_x": ["600", "600"],
        "machine_max_speed_y": ["600", "600"],
        "machine_max_speed_z": ["20", "20"],
        "machine_max_speed_e": ["100", "100"],
        "machine_max_jerk_x": ["12", "12"],
        "machine_max_jerk_y": ["12", "12"],
        "machine_max_jerk_z": ["2", "2"],
        "machine_max_jerk_e": ["2.5", "2.5"],
        "retraction_length": ["0.7"],
        "retraction_speed": ["150"],
        "deretraction_speed": ["150"],
    },
}

_FILAMENT_PRESETS: dict[str, dict[str, Any]] = {
    "PLA": {
        "filament_type": ["PLA"],
        "filament_density": ["1.24"],
        "filament_max_volumetric_speed": ["21"],
        "nozzle_temperature": ["215"],
        "nozzle_temperature_initial_layer": ["220"],
        "textured_plate_temp": ["60"],
        "textured_plate_temp_initial_layer": ["60"],
        "fan_min_speed": ["60"],
        "fan_max_speed": ["100"],
        "overhang_fan_speed": ["100"],
        "overhang_fan_threshold": ["50%"],
        "fan_cooling_layer_time": ["60"],
    },
    "PETG": {
        "filament_type": ["PETG"],
        "filament_density": ["1.27"],
        "filament_max_volumetric_speed": ["18"],
        "nozzle_temperature": ["255"],
        "nozzle_temperature_initial_layer": ["255"],
        "textured_plate_temp": ["70"],
        "textured_plate_temp_initial_layer": ["70"],
        "fan_min_speed": ["10"],
        "fan_max_speed": ["40"],
        "overhang_fan_speed": ["70"],
        "overhang_fan_threshold": ["75%"],
        "fan_cooling_layer_time": ["60"],
    },
    "ABS": {
        "filament_type": ["ABS"],
        "filament_density": ["1.04"],
        "filament_max_volumetric_speed": ["16"],
        "nozzle_temperature": ["260"],
        "nozzle_temperature_initial_layer": ["260"],
        "textured_plate_temp": ["100"],
        "textured_plate_temp_initial_layer": ["100"],
        "fan_min_speed": ["0"],
        "fan_max_speed": ["20"],
        "overhang_fan_speed": ["50"],
        "overhang_fan_threshold": ["75%"],
        "fan_cooling_layer_time": ["30"],
    },
    "ASA": {
        "filament_type": ["ASA"],
        "filament_density": ["1.07"],
        "filament_max_volumetric_speed": ["16"],
        "nozzle_temperature": ["265"],
        "nozzle_temperature_initial_layer": ["265"],
        "textured_plate_temp": ["100"],
        "textured_plate_temp_initial_layer": ["100"],
        "fan_min_speed": ["0"],
        "fan_max_speed": ["25"],
        "overhang_fan_speed": ["50"],
        "overhang_fan_threshold": ["75%"],
        "fan_cooling_layer_time": ["30"],
    },
    "TPU": {
        "filament_type": ["TPU"],
        "filament_density": ["1.21"],
        "filament_max_volumetric_speed": ["4"],
        "nozzle_temperature": ["225"],
        "nozzle_temperature_initial_layer": ["225"],
        "textured_plate_temp": ["50"],
        "textured_plate_temp_initial_layer": ["50"],
        "fan_min_speed": ["50"],
        "fan_max_speed": ["100"],
        "overhang_fan_speed": ["100"],
        "overhang_fan_threshold": ["50%"],
        "fan_cooling_layer_time": ["60"],
    },
    "PA": {
        "filament_type": ["PA"],
        "filament_density": ["1.14"],
        "filament_max_volumetric_speed": ["12"],
        "nozzle_temperature": ["280"],
        "nozzle_temperature_initial_layer": ["280"],
        "textured_plate_temp": ["90"],
        "textured_plate_temp_initial_layer": ["90"],
        "fan_min_speed": ["0"],
        "fan_max_speed": ["15"],
        "overhang_fan_speed": ["40"],
        "overhang_fan_threshold": ["75%"],
        "fan_cooling_layer_time": ["25"],
    },
}


def _object_names(params: dict[str, Any]) -> list[str]:
    value = params.get("object_names")
    if not isinstance(value, list) or not value:
        raise WalterRpcError("INVALID_REQUEST", "object_names must be a non-empty array")
    names: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"object_names[{index}] must be a non-empty string",
            )
        names.append(item.strip())
    if len(set(names)) != len(names):
        raise WalterRpcError("INVALID_REQUEST", "object_names must not contain duplicates")
    return names


def _positive_timeout(params: dict[str, Any]) -> float:
    value = params.get("timeout_ms", 30000)
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise WalterRpcError("INVALID_REQUEST", "timeout_ms must be a positive integer")
    return min(float(value) / 1000.0, 55.0)


def _optional_float(
    params: dict[str, Any],
    name: str,
    *,
    minimum: float,
    maximum: float,
    exclusive_min: bool = False,
) -> float | None:
    value = params.get(name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be a finite number")
    too_low = result <= minimum if exclusive_min else result < minimum
    if too_low or result > maximum:
        op = ">" if exclusive_min else ">="
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{name} must be {op} {minimum:g} and <= {maximum:g}",
        )
    return result


def _optional_int(
    params: dict[str, Any],
    name: str,
    *,
    minimum: int,
    maximum: int,
) -> int | None:
    value = params.get(name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{name} must be an integer from {minimum} to {maximum}",
        )
    return value


def _validate_z_bands(value: Any) -> list[dict[str, Any]] | None:
    if value is None:
        return None
    if not isinstance(value, list) or not value or len(value) > 20:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "z_bands must be a non-empty list of at most 20 band definitions",
        )
    bands: list[dict[str, Any]] = []
    for index, raw in enumerate(value):
        if not isinstance(raw, dict):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"z_bands[{index}] must be an object with label, z_min, and z_max",
            )
        label = raw.get("label")
        z_min = raw.get("z_min")
        z_max = raw.get("z_max")
        if not isinstance(label, str) or not label.strip():
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"z_bands[{index}].label must be a non-empty string",
            )
        if (
            isinstance(z_min, bool)
            or not isinstance(z_min, (int, float))
            or not math.isfinite(float(z_min))
            or isinstance(z_max, bool)
            or not isinstance(z_max, (int, float))
            or not math.isfinite(float(z_max))
        ):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"z_bands[{index}] z_min and z_max must be finite numbers",
            )
        if float(z_min) >= float(z_max):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"z_bands[{index}] requires z_min < z_max",
            )
        bands.append(
            {
                "label": label.strip(),
                "z_min": float(z_min),
                "z_max": float(z_max),
            }
        )
    return bands


def _discover_orca_appimage() -> str | None:
    appimage_dir = Path.home() / "Apps" / "OrcaSlicer"
    if not appimage_dir.is_dir():
        return None
    candidates = [
        path
        for path in appimage_dir.glob("OrcaSlicer*.AppImage")
        if path.is_file()
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return str(candidates[0])


def _discover_orca_binary(explicit: str | None) -> str | None:
    if explicit is not None:
        return explicit
    env_binary = os.environ.get("WALTER_ORCASLICER_BINARY")
    if env_binary and env_binary.strip():
        return env_binary.strip()
    path_binary = shutil.which("orca-slicer") or shutil.which("OrcaSlicer")
    if path_binary:
        return path_binary
    return _discover_orca_appimage()


def _load_profile_override(raw_path: str | None, *, label: str) -> dict[str, Any] | None:
    if raw_path is None:
        return None
    candidate = Path(raw_path).expanduser()
    if candidate.suffix.lower() != ".json":
        return None
    resolved = candidate.resolve()
    if not resolved.is_file():
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{label} JSON file does not exist: {resolved}",
        )
    try:
        loaded = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Could not parse {label} JSON file: {exc}",
        ) from exc
    if not isinstance(loaded, dict):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{label} JSON file must contain an object",
        )
    loaded.pop("inherits", None)
    return loaded


def _fmt_num(value: float) -> str:
    return f"{value:g}"


def _build_machine_config(
    preset_key: str,
    *,
    name: str,
    nozzle_mm: float | None,
    override: dict[str, Any] | None,
) -> dict[str, Any]:
    base = _MACHINE_PRESETS.get(preset_key, _MACHINE_PRESETS["klipper_generic"])
    nozzle = nozzle_mm if nozzle_mm is not None else 0.4
    config: dict[str, Any] = {
        "type": "machine",
        "name": name,
        "from": "User",
        "nozzle_diameter": [_fmt_num(nozzle)],
        "max_layer_height": [_fmt_num(round(nozzle * 0.8, 3))],
        "min_layer_height": [_fmt_num(round(nozzle * 0.2, 3))],
        "z_hop": ["0"],
        "single_extruder_multi_material": "0",
        "printer_settings_id": name,
        **base,
    }
    if override:
        config.update(override)
        config["type"] = "machine"
        if nozzle_mm is not None:
            config["nozzle_diameter"] = [_fmt_num(nozzle)]
            config["max_layer_height"] = [_fmt_num(round(nozzle * 0.8, 3))]
            config["min_layer_height"] = [_fmt_num(round(nozzle * 0.2, 3))]
    return config


def _build_process_config(
    *,
    name: str,
    nozzle_mm: float | None,
    layer_height_mm: float | None,
    wall_loops: int | None,
    infill_percent: float | None,
    infill_pattern: str | None,
    speed_mm_s: float | None,
    enable_support: bool | None,
    override: dict[str, Any] | None,
) -> dict[str, Any]:
    nozzle = nozzle_mm if nozzle_mm is not None else 0.4
    layer_height = layer_height_mm if layer_height_mm is not None else round(nozzle * 0.5, 3)
    line_width = round(nozzle * 1.125, 3)
    inner_width = round(nozzle * 1.05, 3)
    speed = speed_mm_s if speed_mm_s is not None else 150.0
    config: dict[str, Any] = {
        "type": "process",
        "name": name,
        "from": "User",
        "layer_height": _fmt_num(layer_height),
        "initial_layer_print_height": _fmt_num(layer_height),
        "line_width": _fmt_num(line_width),
        "initial_layer_line_width": _fmt_num(line_width),
        "outer_wall_line_width": _fmt_num(line_width),
        "inner_wall_line_width": _fmt_num(inner_width),
        "internal_solid_infill_line_width": _fmt_num(line_width),
        "sparse_infill_line_width": _fmt_num(line_width),
        "top_surface_line_width": _fmt_num(line_width),
        "wall_loops": str(wall_loops if wall_loops is not None else 3),
        "top_shell_layers": "3",
        "bottom_shell_layers": "3",
        "sparse_infill_density": (
            f"{_fmt_num(infill_percent if infill_percent is not None else 15.0)}%"
        ),
        "sparse_infill_pattern": infill_pattern or "gyroid",
        "outer_wall_speed": _fmt_num(speed),
        "inner_wall_speed": _fmt_num(speed),
        "sparse_infill_speed": _fmt_num(speed),
        "internal_solid_infill_speed": _fmt_num(speed),
        "top_surface_speed": _fmt_num(speed),
        "gap_infill_speed": _fmt_num(min(speed, 120.0)),
        "initial_layer_speed": _fmt_num(min(speed, 100.0)),
        "initial_layer_infill_speed": _fmt_num(min(speed, 120.0)),
        "bridge_speed": _fmt_num(min(speed, 80.0)),
        "travel_speed": "500",
        "default_acceleration": "10000",
        "outer_wall_acceleration": "10000",
        "inner_wall_acceleration": "10000",
        "initial_layer_acceleration": "12000",
        "top_surface_acceleration": "7000",
        "enable_arc_fitting": "1",
        "filter_out_gap_fill": "0",
        "detect_thin_wall": "0",
        "wall_generator": "arachne",
        "brim_type": "no_brim",
        "enable_support": "1" if enable_support else "0",
        "print_settings_id": name,
    }
    if override:
        config.update(override)
        config["type"] = "process"
        if layer_height_mm is not None:
            config["layer_height"] = _fmt_num(layer_height_mm)
            config["initial_layer_print_height"] = _fmt_num(layer_height_mm)
        if wall_loops is not None:
            config["wall_loops"] = str(wall_loops)
        if infill_percent is not None:
            config["sparse_infill_density"] = f"{_fmt_num(infill_percent)}%"
        if infill_pattern is not None:
            config["sparse_infill_pattern"] = infill_pattern
        if speed_mm_s is not None:
            for key in (
                "outer_wall_speed",
                "inner_wall_speed",
                "sparse_infill_speed",
                "internal_solid_infill_speed",
                "top_surface_speed",
            ):
                config[key] = _fmt_num(speed_mm_s)
        if enable_support is not None:
            config["enable_support"] = "1" if enable_support else "0"
    return config


def _infer_material(filament_name: str, explicit_material: str | None) -> str:
    if explicit_material is not None:
        upper = explicit_material.strip().upper()
        if upper not in SUPPORTED_MATERIALS:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Unsupported material {explicit_material!r}",
                data={"supported_materials": list(SUPPORTED_MATERIALS)},
            )
        return upper
    upper = filament_name.upper()
    for material in SUPPORTED_MATERIALS:
        if re.search(rf"\b{re.escape(material)}\b", upper):
            return material
    return "PLA"


def _build_filament_config(
    *,
    name: str,
    material: str,
    override: dict[str, Any] | None,
) -> dict[str, Any]:
    preset = _FILAMENT_PRESETS.get(material, _FILAMENT_PRESETS["PLA"])
    config: dict[str, Any] = {
        "type": "filament",
        "name": name,
        "from": "User",
        "filament_diameter": ["1.75"],
        "filament_flow_ratio": ["0.98"],
        "slow_down_for_layer_cooling": ["1"],
        "filament_settings_id": [name],
        **preset,
    }
    if override:
        config.update(override)
        config["type"] = "filament"
    return config


def _first_number(pattern: str, text: str) -> float | None:
    match = re.search(pattern, text, flags=re.IGNORECASE)
    return float(match.group(1)) if match else None


def _clock_seconds(text: str) -> float | None:
    match = re.search(
        r"(\d+)\s*h(?:ours?)?\s*(\d+)\s*m(?:in(?:ute)?s?)?",
        text,
        flags=re.IGNORECASE,
    )
    if match:
        return float(int(match.group(1)) * 3600 + int(match.group(2)) * 60)
    match = re.search(r"(\d+):(\d{2})(?::(\d{2}))?", text)
    if match:
        hours = int(match.group(1))
        minutes = int(match.group(2))
        seconds = int(match.group(3) or "0")
        return float(hours * 3600 + minutes * 60 + seconds)
    match = re.search(r"estimated printing time[^=]*=\s*([\d.]+)\s*s", text, re.I)
    return float(match.group(1)) if match else None


def _parse_statistics_json(
    path: Path,
    z_bands: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    summary = data.get("summary")
    if not isinstance(summary, dict):
        return {}

    total_time = summary.get("time")
    travel_time = summary.get("travel_time")
    total_volume = summary.get("volume")
    total_weight = summary.get("weight")
    layer_count = summary.get("layer_count")

    result: dict[str, Any] = {
        "print_time_seconds": (
            round(float(total_time), 2) if isinstance(total_time, (int, float)) else None
        ),
        "travel_time_seconds": (
            round(float(travel_time), 2) if isinstance(travel_time, (int, float)) else None
        ),
        "filament_volume_mm3": (
            round(float(total_volume), 2) if isinstance(total_volume, (int, float)) else None
        ),
        "filament_grams": (
            round(float(total_weight), 2) if isinstance(total_weight, (int, float)) else None
        ),
        "layer_count": int(layer_count) if isinstance(layer_count, (int, float)) else None,
    }

    filaments = summary.get("filaments")
    if isinstance(filaments, list) and filaments and isinstance(filaments[0], dict):
        first = filaments[0]
        if isinstance(first.get("length"), (int, float)):
            result["filament_length_mm"] = round(float(first["length"]), 2)
        support = first.get("support")
        if (
            isinstance(support, dict)
            and isinstance(support.get("volume"), (int, float))
            and isinstance(total_volume, (int, float))
            and float(total_volume) > 0
        ):
            result["support_volume_ratio"] = round(
                float(support["volume"]) / float(total_volume),
                4,
            )

    raw_features = summary.get("features")
    if isinstance(raw_features, dict):
        features: dict[str, dict[str, float]] = {}
        for feat_name, metrics in raw_features.items():
            if not isinstance(metrics, dict):
                continue
            entry: dict[str, float] = {}
            if isinstance(metrics.get("time"), (int, float)):
                entry["time_s"] = round(float(metrics["time"]), 2)
            if isinstance(metrics.get("weight"), (int, float)):
                entry["weight_g"] = round(float(metrics["weight"]), 2)
            if entry:
                features[str(feat_name)] = entry
        if features:
            result["feature_breakdown"] = features

    if z_bands and isinstance(data.get("layers"), list):
        layers = [layer for layer in data["layers"] if isinstance(layer, dict)]
        total_time_f = float(total_time) if isinstance(total_time, (int, float)) else 0.0
        breakdown: list[dict[str, Any]] = []
        for band in z_bands:
            z_min = band["z_min"]
            z_max = band["z_max"]
            selected = [
                layer
                for layer in layers
                if isinstance(layer.get("z"), (int, float))
                and z_min <= float(layer["z"]) < z_max
            ]
            band_time = sum(
                float(layer["time"])
                for layer in selected
                if isinstance(layer.get("time"), (int, float))
            )
            band_travel = sum(
                float(layer["travel_time"])
                for layer in selected
                if isinstance(layer.get("travel_time"), (int, float))
            )
            band_volume = sum(
                float(layer["volume"])
                for layer in selected
                if isinstance(layer.get("volume"), (int, float))
            )
            band_weight = sum(
                float(layer["weight"])
                for layer in selected
                if isinstance(layer.get("weight"), (int, float))
            )
            breakdown.append(
                {
                    "label": band["label"],
                    "z_min": z_min,
                    "z_max": z_max,
                    "layer_count": len(selected),
                    "time_seconds": round(band_time, 2),
                    "time_share_pct": round((band_time / total_time_f) * 100.0, 2)
                    if total_time_f > 0
                    else 0.0,
                    "travel_time_seconds": round(band_travel, 2),
                    "volume_mm3": round(band_volume, 2),
                    "weight_grams": round(band_weight, 2),
                }
            )
        result["z_band_breakdown"] = breakdown

    return result


def _parse_gcode(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    text = path.read_text(encoding="utf-8", errors="replace")
    estimated_seconds = _clock_seconds(text)
    print_time_seconds = None
    if estimated_seconds is not None:
        print_time_seconds = estimated_seconds
    for pattern in (
        r"time:\s*(\d+(?:\.\d+)?)",
        r";TIME:\s*(\d+(?:\.\d+)?)",
    ):
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            print_time_seconds = float(match.group(1))
            break
    filament_grams = _first_number(
        r"(?:filament used(?: \[g\])?|filament_used_g)[^\d]*([\d.]+)",
        text,
    )
    filament_mm = _first_number(
        r"(?:filament used(?: \[mm\])?|filament_used_mm)[^\d]*([\d.]+)",
        text,
    )
    support_volume = _first_number(
        r"(?:support volume(?: ratio)?)[^\d]*([\d.]+)",
        text,
    )
    warnings = []
    lowered = text.lower()
    if "floating" in lowered or "cantilever" in lowered:
        warnings.append("floating_cantilever")
    if "bridge" in lowered and "unprintable" in lowered:
        warnings.append("unprintable_bridge")
    return {
        "print_time_seconds": print_time_seconds,
        "filament_grams": filament_grams,
        "filament_length_mm": filament_mm,
        "support_volume_ratio": support_volume,
        "warnings": sorted(set(warnings)),
    }


def _parse_3mf(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    result: dict[str, Any] = {}
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            result["metadata_files"] = sorted(names)
            candidates = [
                name for name in names
                if name.lower().endswith(("metadata.model.xml", "model_settings.config"))
            ]
            for name in candidates:
                text = archive.read(name).decode("utf-8", errors="replace")
                grams = _first_number(r"(?:filament[^>]*gram|weight)[^0-9]*([\d.]+)", text)
                if grams is not None:
                    result["filament_grams"] = grams
    except (OSError, zipfile.BadZipFile):
        return {}
    return result


def slice_for_3d_printing(
    app: Any,
    document: Any,
    state_revision: int,
    params: dict[str, Any],
) -> dict[str, Any]:
    names = _object_names(params)
    timeout_seconds = _positive_timeout(params)

    printer_profile = params.get("printer_profile", "bambu_p1s")
    if not isinstance(printer_profile, str) or not printer_profile.strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "printer_profile must be a non-empty string",
        )
    printer_profile = printer_profile.strip()
    printer_override = _load_profile_override(printer_profile, label="printer_profile")
    if printer_override is None:
        if printer_profile not in SUPPORTED_PROFILES:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Unsupported printer_profile {printer_profile!r}",
                data={"supported_profiles": sorted(SUPPORTED_PROFILES)},
            )
        preset_key = printer_profile
        printer_name, default_filament, default_process = SUPPORTED_PROFILES[preset_key]
    else:
        preset_key = "klipper_generic"
        printer_name = str(printer_override.get("name") or Path(printer_profile).stem)
        default_filament, default_process = "Generic PLA", "0.20mm Standard"

    filament_profile = params.get("filament_profile")
    process_profile = params.get("process_profile")
    if filament_profile is not None and (
        not isinstance(filament_profile, str) or not filament_profile.strip()
    ):
        raise WalterRpcError("INVALID_REQUEST", "filament_profile must be a non-empty string")
    if process_profile is not None and (
        not isinstance(process_profile, str) or not process_profile.strip()
    ):
        raise WalterRpcError("INVALID_REQUEST", "process_profile must be a non-empty string")
    filament_profile = filament_profile.strip() if isinstance(filament_profile, str) else None
    process_profile = process_profile.strip() if isinstance(process_profile, str) else None
    filament_override = _load_profile_override(filament_profile, label="filament_profile")
    process_override = _load_profile_override(process_profile, label="process_profile")

    nozzle_mm = _optional_float(params, "nozzle_mm", minimum=0.0, maximum=2.0, exclusive_min=True)
    layer_height_mm = _optional_float(
        params,
        "layer_height_mm",
        minimum=0.0,
        maximum=1.5,
        exclusive_min=True,
    )
    wall_loops = _optional_int(params, "wall_loops", minimum=1, maximum=20)
    infill_percent = _optional_float(params, "infill_percent", minimum=0.0, maximum=100.0)
    infill_pattern_raw = params.get("infill_pattern")
    infill_pattern: str | None = None
    if infill_pattern_raw is not None:
        if not isinstance(infill_pattern_raw, str) or not infill_pattern_raw.strip():
            raise WalterRpcError("INVALID_REQUEST", "infill_pattern must be a non-empty string")
        infill_pattern = infill_pattern_raw.strip()
    speed_mm_s = _optional_float(
        params,
        "speed_mm_s",
        minimum=0.0,
        maximum=1000.0,
        exclusive_min=True,
    )
    material_raw = params.get("material")
    if material_raw is not None and (
        not isinstance(material_raw, str) or not material_raw.strip()
    ):
        raise WalterRpcError("INVALID_REQUEST", "material must be a non-empty string")
    enable_support = params.get("enable_support")
    if enable_support is not None and not isinstance(enable_support, bool):
        raise WalterRpcError("INVALID_REQUEST", "enable_support must be a boolean")
    export_gcode_flag = params.get("export_gcode", False)
    if not isinstance(export_gcode_flag, bool):
        raise WalterRpcError("INVALID_REQUEST", "export_gcode must be a boolean")
    z_bands = _validate_z_bands(params.get("z_bands"))

    output_raw = params.get("output_3mf")
    if not isinstance(output_raw, str) or not output_raw.strip():
        raise WalterRpcError("INVALID_REQUEST", "output_3mf must be a non-empty string")
    output_3mf = Path(output_raw).expanduser().resolve()
    if output_3mf.suffix.lower() != ".3mf":
        raise WalterRpcError("INVALID_REQUEST", "output_3mf must use the .3mf suffix")
    output_3mf.parent.mkdir(parents=True, exist_ok=True)
    overwrite = params.get("overwrite", False)
    if not isinstance(overwrite, bool):
        raise WalterRpcError("INVALID_REQUEST", "overwrite must be a boolean")
    if output_3mf.exists() and not overwrite:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "output_3mf already exists; set overwrite=true to replace it",
        )

    export = export_manufacturing(
        app,
        document,
        state_revision,
        {
            "format": "3mf",
            "object_names": names,
            "output_path": str(output_3mf),
            "overwrite": overwrite,
        },
    )

    explicit_binary = params.get("orca_slicer_binary")
    if explicit_binary is not None:
        if not isinstance(explicit_binary, str) or not explicit_binary.strip():
            raise WalterRpcError("INVALID_REQUEST", "orca_slicer_binary must be a non-empty string")
        explicit_binary = explicit_binary.strip()
    binary_name = _discover_orca_binary(explicit_binary)
    if not binary_name:
        raise WalterRpcError(
            "SLICER_UNAVAILABLE",
            "OrcaSlicer was not found",
            data={
                "install": (
                    "Install OrcaSlicer, add orca-slicer to PATH, set "
                    "WALTER_ORCASLICER_BINARY, or place OrcaSlicer*.AppImage in "
                    "~/Apps/OrcaSlicer"
                ),
                "doctor": "Run walter mcp doctor",
            },
        )

    gcode_raw = params.get("gcode_output")
    has_gcode_output = isinstance(gcode_raw, str) and bool(gcode_raw.strip())
    want_gcode = bool(export_gcode_flag or has_gcode_output)
    gcode_path = (
        Path(gcode_raw).expanduser().resolve()
        if has_gcode_output
        else output_3mf.with_suffix(".gcode")
    )
    if want_gcode:
        gcode_path.parent.mkdir(parents=True, exist_ok=True)

    filament_name = (
        str(filament_override.get("name"))
        if filament_override and filament_override.get("name")
        else (filament_profile or default_filament)
    )
    process_name = (
        str(process_override.get("name"))
        if process_override and process_override.get("name")
        else (process_profile or default_process)
    )
    material = _infer_material(filament_name, material_raw)

    machine_config = _build_machine_config(
        preset_key,
        name=printer_name,
        nozzle_mm=nozzle_mm,
        override=printer_override,
    )
    process_config = _build_process_config(
        name=process_name,
        nozzle_mm=nozzle_mm,
        layer_height_mm=layer_height_mm,
        wall_loops=wall_loops,
        infill_percent=infill_percent,
        infill_pattern=infill_pattern,
        speed_mm_s=speed_mm_s,
        enable_support=enable_support,
        override=process_override,
    )
    filament_config = _build_filament_config(
        name=filament_name,
        material=material,
        override=filament_override,
    )

    with tempfile.TemporaryDirectory(prefix="walter-orca-") as temp_dir:
        temp_path = Path(temp_dir)
        machine_json = temp_path / "machine.json"
        process_json = temp_path / "process.json"
        filament_json = temp_path / "filament.json"
        machine_json.write_text(json.dumps(machine_config, indent=2), encoding="utf-8")
        process_json.write_text(json.dumps(process_config, indent=2), encoding="utf-8")
        filament_json.write_text(json.dumps(filament_config, indent=2), encoding="utf-8")

        slice_out_dir = gcode_path.parent if want_gcode else (temp_path / "out")
        slice_out_dir.mkdir(parents=True, exist_ok=True)
        command = [
            binary_name,
            "--load-settings",
            f"{machine_json};{process_json}",
            "--load-filaments",
            str(filament_json),
            "--orient",
            "0",
            "--slice",
            "0",
            "--export-statistics",
        ]
        if want_gcode:
            command.append("--export-gcode")
        command.extend(["--outputdir", str(slice_out_dir), str(output_3mf)])

        try:
            completed = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
            )
        except subprocess.TimeoutExpired as exc:
            raise WalterRpcError(
                "TIMEOUT_EXCEEDED",
                "OrcaSlicer slicing exceeded timeout_ms",
                data={"timeout_ms": int(timeout_seconds * 1000)},
            ) from exc
        except OSError as exc:
            raise WalterRpcError(
                "SLICER_UNAVAILABLE",
                f"Could not execute OrcaSlicer: {exc}",
            ) from exc
        if completed.returncode != 0:
            raise WalterRpcError(
                "SLICER_FAILED",
                "OrcaSlicer returned a non-zero exit code",
                data={
                    "returncode": completed.returncode,
                    "stderr": (completed.stderr or "").strip()[-4000:],
                    "stdout": (completed.stdout or "").strip()[-4000:],
                },
            )

        stats_candidates = sorted(
            slice_out_dir.glob("*.statistics.json"),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        parsed_stats = (
            _parse_statistics_json(stats_candidates[0], z_bands=z_bands)
            if stats_candidates
            else {}
        )
        parsed_gcode: dict[str, Any] = {}
        if want_gcode:
            gcode_candidates = sorted(
                slice_out_dir.glob("*.gcode"),
                key=lambda path: path.stat().st_mtime,
                reverse=True,
            )
            selected_gcode = (
                gcode_path
                if gcode_path.is_file()
                else gcode_candidates[0]
                if gcode_candidates
                else None
            )
            if selected_gcode is not None:
                if has_gcode_output and selected_gcode != gcode_path and selected_gcode.is_file():
                    shutil.copy2(selected_gcode, gcode_path)
                    selected_gcode = gcode_path
                parsed_gcode = _parse_gcode(selected_gcode)

    parsed_3mf = _parse_3mf(output_3mf)
    merged: dict[str, Any] = {
        "print_time_seconds": None,
        "filament_grams": None,
        "filament_length_mm": None,
        "support_volume_ratio": None,
        "warnings": [],
        **parsed_3mf,
        **parsed_gcode,
    }
    for key, value in parsed_stats.items():
        if value is not None or key not in merged:
            merged[key] = value
    return {
        "verified_3mf": export,
        "gcode_output": str(gcode_path) if want_gcode else None,
        "printer_profile": printer_profile,
        "printer_name": printer_name,
        "filament_profile": filament_profile or filament_name,
        "process_profile": process_profile or process_name,
        "material": material,
        **merged,
        "state_revision": state_revision,
    }
