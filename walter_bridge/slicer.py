"""Optional OrcaSlicer CLI bridge for verified 3MF manufacturing."""

from __future__ import annotations

import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Any

from walter_bridge.exporter import export_manufacturing
from walter_bridge.protocol import WalterRpcError

SUPPORTED_PROFILES = {
    "bambu_p1s": ("Bambu P1S", "Generic PLA", "0.20mm Standard"),
    "bambu_x1c": ("Bambu X1C", "Generic PLA", "0.20mm Standard"),
    "prusa_mk4": ("Prusa MK4", "Generic PLA", "0.20mm SPEED"),
    "klipper_generic": ("Klipper Generic", "Generic PLA", "0.20mm Standard"),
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
    if not isinstance(printer_profile, str) or printer_profile not in SUPPORTED_PROFILES:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Unsupported printer_profile {printer_profile!r}",
            data={"supported_profiles": sorted(SUPPORTED_PROFILES)},
        )
    printer_name, filament_name, process_name = SUPPORTED_PROFILES[printer_profile]
    filament_profile = params.get("filament_profile")
    process_profile = params.get("process_profile")
    if filament_profile is not None:
        if not isinstance(filament_profile, str) or not filament_profile.strip():
            raise WalterRpcError("INVALID_REQUEST", "filament_profile must be a non-empty string")
        filament_name = filament_profile.strip()
    if process_profile is not None:
        if not isinstance(process_profile, str) or not process_profile.strip():
            raise WalterRpcError("INVALID_REQUEST", "process_profile must be a non-empty string")
        process_name = process_profile.strip()

    output_raw = params.get("output_3mf")
    if not isinstance(output_raw, str) or not output_raw.strip():
        raise WalterRpcError("INVALID_REQUEST", "output_3mf must be a non-empty string")
    output_3mf = Path(output_raw).expanduser().resolve()
    if output_3mf.suffix.lower() != ".3mf":
        raise WalterRpcError("INVALID_REQUEST", "output_3mf must use the .3mf suffix")
    if not output_3mf.parent.is_dir():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "output_3mf parent directory does not exist",
        )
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

    binary_name = params.get("orca_slicer_binary")
    if binary_name is not None:
        if not isinstance(binary_name, str) or not binary_name.strip():
            raise WalterRpcError("INVALID_REQUEST", "orca_slicer_binary must be a non-empty string")
        binary_name = binary_name.strip()
    else:
        binary_name = shutil.which("orca-slicer") or shutil.which("OrcaSlicer")
    if not binary_name:
        raise WalterRpcError(
            "SLICER_UNAVAILABLE",
            "OrcaSlicer was not found",
            data={
                "install": "Install OrcaSlicer and add orca-slicer to PATH",
                "doctor": "Run walter mcp doctor",
            },
        )

    gcode_raw = params.get("gcode_output")
    gcode_path = (
        Path(gcode_raw).expanduser().resolve()
        if isinstance(gcode_raw, str) and gcode_raw.strip()
        else output_3mf.with_suffix(".gcode")
    )
    command = [
        binary_name,
        "--datadir",
        str(Path.home() / ".config" / "OrcaSlicer"),
        "--printer",
        printer_name,
        "--filament",
        filament_name,
        "--slice",
        "0",
        "--export-gcode",
        "--outputdir",
        str(gcode_path.parent),
        str(output_3mf),
    ]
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

    candidates = sorted(
        gcode_path.parent.glob("*.gcode"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    selected_gcode = (
        gcode_path
        if gcode_path.is_file()
        else candidates[0]
        if candidates
        else gcode_path
    )
    parsed_gcode = _parse_gcode(selected_gcode)
    parsed_3mf = _parse_3mf(output_3mf)
    return {
        "verified_3mf": export,
        "gcode_output": str(gcode_path),
        "printer_profile": printer_profile,
        "printer_name": printer_name,
        "filament_profile": filament_profile or filament_name,
        "process_profile": process_profile or process_name,
        **parsed_gcode,
        **parsed_3mf,
        "state_revision": state_revision,
    }
