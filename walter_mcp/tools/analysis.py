"""Geometry and DFM audit MCP tools."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field

from walter_mcp import server as _srv
from walter_mcp.audit import get_last_result_id
from walter_mcp.schemas import (
    ClipPlaneInput,
    MeasurePairInput,
    RegionBoxInput,
    Vector2Input,
    Vector3Input,
    _params,
)
from walter_mcp.server import server
from walter_mcp.tools._helpers import _auto_record_verification


@server.tool()
def audit_geometry(
    object_names: Annotated[list[str], Field(min_length=1)],
    interference_threshold: Annotated[
        float,
        Field(ge=0, allow_inf_nan=False),
    ] = 0.05,
    measure_pairs: Annotated[
        list[MeasurePairInput],
        Field(min_length=1, max_length=32),
    ]
    | None = None,
    scope: Literal["full", "validity_only", "bbox_prefiltered"] = "full",
    skip_cots_step: bool = False,
    timeout_s: Annotated[
        float | None,
        Field(ge=1.0, le=120.0, allow_inf_nan=False),
    ] = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Audit native geometry validity and thresholded pairwise interference read-only."""
    rpc_timeout = min(timeout_s + 2.0, 240.0) if timeout_s is not None else None
    rpc_params = _params(
        doc_name=doc_name,
        object_names=object_names,
        interference_threshold=interference_threshold,
        measure_pairs=measure_pairs,
        scope=scope,
        skip_cots_step=skip_cots_step,
        timeout_s=timeout_s,
    )
    if rpc_timeout is not None:
        result = _srv.client.call("audit_geometry", rpc_params, timeout=rpc_timeout)
    else:
        result = _srv.client.call("audit_geometry", rpc_params)
    if isinstance(result, dict):
        valid_geom = bool(result.get("valid_geometry", False))
        has_interference = bool(result.get("interference", False))
        degraded = bool(result.get("degraded", False))
        pairs = result.get("pairs") if isinstance(result.get("pairs"), list) else []
        objects = result.get("objects") if isinstance(result.get("objects"), list) else []
        warnings = result.get("warnings") if isinstance(result.get("warnings"), list) else []
        defects: list[dict[str, Any]] = []
        for obj in objects:
            if isinstance(obj, dict) and obj.get("valid_geometry") is False:
                defects.append(
                    {
                        "severity": "major",
                        "target": str(obj.get("Name") or ""),
                        "message": "Invalid geometry or BOP check failure",
                    }
                )
        for pair in pairs:
            if isinstance(pair, dict) and pair.get("interference") is True:
                defects.append(
                    {
                        "severity": "major",
                        "target": f"{pair.get('first', '')} vs {pair.get('second', '')}",
                        "message": "Pairwise solid interference detected",
                        "measured": pair.get("common_volume"),
                        "expected": f"<= {interference_threshold}",
                    }
                )
        if not valid_geom or has_interference:
            status = "fail"
        elif degraded:
            status = "warning"
        else:
            status = "pass"
        collision_count = sum(
            1 for pair in pairs if isinstance(pair, dict) and pair.get("interference") is True
        )
        metrics: dict[str, Any] = {
            "valid_geometry": valid_geom,
            "interference": has_interference,
            "object_count": len(objects) or len(object_names),
            "collision_count": collision_count,
            "warning_count": len(warnings),
            "interference_threshold": interference_threshold,
            "scope": str(result.get("scope") or scope),
        }
        if degraded:
            metrics["degraded"] = True
        if isinstance(result.get("distance_measurements"), list):
            metrics["distance_measurement_count"] = len(result["distance_measurements"])
        _auto_record_verification(
            result,
            check_type="geometry",
            status=status,
            summary=(
                f"Geometry audit on {len(object_names)} object(s): "
                f"valid={valid_geom}, interference={has_interference}, "
                f"collisions={collision_count}"
                f"{', degraded=True' if degraded else ''}."
            ),
            part_ref=", ".join(object_names),
            source="auto:audit_geometry",
            metrics=metrics,
            defects=defects[:50],
        )
    return result


@server.tool()
def brep_local_clearance(
    object_names: Annotated[list[str], Field(min_length=2, max_length=16)],
    region_box: RegionBoxInput | None = None,
    center: Vector3Input | None = None,
    half_extents: Vector3Input | None = None,
    radius: Annotated[float, Field(gt=0, allow_inf_nan=False)] | None = None,
    section_plane: ClipPlaneInput | None = None,
    interference_threshold: Annotated[
        float,
        Field(ge=0, allow_inf_nan=False),
    ] = 0.05,
    min_required_clearance_mm: Annotated[
        float,
        Field(ge=0, allow_inf_nan=False),
    ]
    | None = None,
    contact_max_mm: Annotated[float, Field(ge=0, allow_inf_nan=False)] = 0.05,
    tight_fit_max_mm: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 0.20,
    clearance_fit_max_mm: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 0.50,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Verify local OpenCASCADE B-Rep clearance/interference inside a world-space 3D ROI."""
    result = _srv.client.call(
        "brep_local_clearance",
        _params(
            doc_name=doc_name,
            object_names=object_names,
            region_box=region_box,
            center=center,
            half_extents=half_extents,
            radius=radius,
            section_plane=section_plane,
            interference_threshold=interference_threshold,
            min_required_clearance_mm=min_required_clearance_mm,
            contact_max_mm=contact_max_mm,
            tight_fit_max_mm=tight_fit_max_mm,
            clearance_fit_max_mm=clearance_fit_max_mm,
        ),
    )
    if isinstance(result, dict):
        passed = bool(result.get("passed", False))
        has_interference = bool(result.get("interference", False))
        min_clearance_mm = result.get("min_clearance_mm")
        pairs = result.get("pairs") if isinstance(result.get("pairs"), list) else []
        defects: list[dict[str, Any]] = []
        for pair in pairs:
            if not isinstance(pair, dict):
                continue
            target = f"{pair.get('first', '')} vs {pair.get('second', '')}"
            if pair.get("interference") is True:
                defects.append(
                    {
                        "severity": "major",
                        "target": target,
                        "message": "Local B-Rep interference detected inside ROI",
                        "measured": pair.get("local_common_volume_mm3"),
                        "expected": f"<= {interference_threshold}",
                    }
                )
            elif pair.get("meets_min_clearance") is False:
                defects.append(
                    {
                        "severity": "major",
                        "target": target,
                        "message": "Local B-Rep clearance below required minimum inside ROI",
                        "measured": pair.get("local_distance_mm"),
                        "expected": f">= {min_required_clearance_mm}",
                    }
                )
        collision_count = sum(
            1 for pair in pairs if isinstance(pair, dict) and pair.get("interference") is True
        )
        metrics: dict[str, Any] = {
            "verification_scope": result.get("verification_scope", "brep_local_3d"),
            "passed": passed,
            "interference": has_interference,
            "collision_count": collision_count,
            "pair_count": len(pairs),
            "min_clearance_mm": min_clearance_mm,
            "interference_threshold": interference_threshold,
        }
        if min_required_clearance_mm is not None:
            metrics["min_required_clearance_mm"] = min_required_clearance_mm
        _auto_record_verification(
            result,
            check_type="geometry",
            status="pass" if passed else "fail",
            summary=(
                f"Local B-Rep clearance check on {len(object_names)} object(s): "
                f"passed={passed}, interference={has_interference}, "
                f"min_clearance_mm={min_clearance_mm}."
            ),
            part_ref=", ".join(object_names),
            source="auto:brep_local_clearance",
            metrics=metrics,
            defects=defects[:50],
        )
    return result



def _round_dfm_numbers(value: Any, *, digits: int = 4) -> Any:
    if isinstance(value, float):
        return round(value, digits)
    if isinstance(value, list):
        return [_round_dfm_numbers(item, digits=digits) for item in value]
    if isinstance(value, dict):
        return {
            key: _round_dfm_numbers(item, digits=digits)
            for key, item in value.items()
        }
    return value



def _group_dfm_violations(
    violations: list[dict[str, Any]],
    *,
    max_examples: int = 3,
) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in violations:
        if not isinstance(item, dict):
            continue
        key = (str(item.get("code") or "UNKNOWN"), str(item.get("severity") or "error"))
        groups.setdefault(key, []).append(item)
    grouped: list[dict[str, Any]] = []
    for code, severity in sorted(groups):
        items = groups[(code, severity)]
        grouped.append(
            {
                "code": code,
                "severity": severity,
                "count": len(items),
                "object_names": sorted(
                    {str(v["object_name"]) for v in items if v.get("object_name")}
                ),
                "examples": [_round_dfm_numbers(v) for v in items[:max_examples]],
            }
        )
    return grouped



@server.tool()
def audit_dfm(
    object_names: Annotated[list[str], Field(min_length=1)],
    process: Literal["fdm", "sheet_metal", "cnc", "injection_molding"] = "fdm",
    vendor_profile: Literal[
        "sendcutsend",
        "xometry_eu",
        "laserhub_eu",
        "ua_workshop",
    ]
    | None = None,
    min_wall_thickness: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 0.8,
    max_overhang_angle: Annotated[
        float,
        Field(ge=0, le=90, allow_inf_nan=False),
    ] = 45.0,
    min_bend_radius_factor: Annotated[
        float,
        Field(ge=0, allow_inf_nan=False),
    ] = 1.0,
    min_bend_feature_clearance: Annotated[
        float,
        Field(ge=0, allow_inf_nan=False),
    ] = 1.0,
    min_k_factor: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)] = 0.0,
    max_k_factor: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)] = 1.0,
    min_internal_corner_radius: Annotated[
        float,
        Field(ge=0, allow_inf_nan=False),
    ] = 1.0,
    max_tool_reach: Annotated[float, Field(ge=0, allow_inf_nan=False)] = 50.0,
    stock_object_name: Annotated[str | None, Field(min_length=1)] = None,
    stock_allowance: Annotated[
        float | None,
        Field(ge=0, allow_inf_nan=False),
    ] = None,
    fixture_object_names: Annotated[
        list[Annotated[str, Field(min_length=1)]] | None,
        Field(min_length=1),
    ] = None,
    tool_diameter: Annotated[
        float | None,
        Field(gt=0, allow_inf_nan=False),
    ] = None,
    holder_diameter: Annotated[
        float | None,
        Field(gt=0, allow_inf_nan=False),
    ] = None,
    tool_stickout: Annotated[
        float | None,
        Field(gt=0, allow_inf_nan=False),
    ] = None,
    tool_taper_angle: Annotated[
        float | None,
        Field(ge=0, le=89.999, allow_inf_nan=False),
    ] = None,
    tool_axis: Vector3Input | None = None,
    pull_direction: Vector3Input | None = None,
    min_draft_angle: Annotated[float, Field(ge=0, le=90, allow_inf_nan=False)] = 1.0,
    max_wall_thickness_ratio: Annotated[
        float,
        Field(gt=0, allow_inf_nan=False),
    ] = 1.5,
    lateral_toolpath_points: Annotated[
        list[Vector2Input] | None,
        Field(min_length=2),
    ] = None,
    interference_threshold: Annotated[
        float,
        Field(ge=0, allow_inf_nan=False),
    ] = 0.05,
    highlight: bool = False,
    compact: bool = True,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Audit native FDM, SheetMetal, or CNC DFM rules with exact sub-element highlighting."""
    process_params = {
        "fdm": {
            "min_wall_thickness": min_wall_thickness,
            "max_overhang_angle": max_overhang_angle,
        },
        "sheet_metal": {
            "min_bend_radius_factor": min_bend_radius_factor,
            "min_bend_feature_clearance": min_bend_feature_clearance,
            "min_k_factor": min_k_factor,
            "max_k_factor": max_k_factor,
        },
        "cnc": {
            "min_internal_corner_radius": min_internal_corner_radius,
            "max_tool_reach": max_tool_reach,
            "stock_object_name": stock_object_name,
            "stock_allowance": stock_allowance,
            "fixture_object_names": fixture_object_names,
            "tool_diameter": tool_diameter,
            "holder_diameter": holder_diameter,
            "tool_stickout": tool_stickout,
            "tool_taper_angle": tool_taper_angle,
            "tool_axis": tool_axis,
            "lateral_toolpath_points": lateral_toolpath_points,
        },
        "injection_molding": {
            "pull_direction": pull_direction,
            "min_draft_angle": min_draft_angle,
            "max_wall_thickness_ratio": max_wall_thickness_ratio,
        },
    }[process]
    result = _srv.client.call(
        "audit_dfm",
        _params(
            doc_name=doc_name,
            object_names=object_names,
            process=process,
            vendor_profile=vendor_profile,
            interference_threshold=interference_threshold,
            highlight=highlight,
            **process_params,
        ),
    )
    if isinstance(result, dict):
        is_valid = bool(result.get("valid", False))
        violations = result.get("violations") if isinstance(result.get("violations"), list) else []
        scope_limits = (
            result.get("scope_limitations")
            if isinstance(result.get("scope_limitations"), list)
            else []
        )
        geom = result.get("geometry") if isinstance(result.get("geometry"), dict) else {}
        geom_bad = (
            geom.get("valid_geometry") is False or geom.get("interference") is True
        )
        if is_valid:
            dfm_status = "pass"
        elif not violations and not geom_bad and scope_limits:
            dfm_status = "warning"
        else:
            dfm_status = "fail"
        defects: list[dict[str, Any]] = []
        for item in violations[:50]:
            if isinstance(item, dict):
                defect: dict[str, Any] = {
                    "severity": str(item.get("severity") or "major"),
                    "target": str(
                        item.get("sub_element")
                        or item.get("object_name")
                        or item.get("code")
                        or ""
                    ),
                    "message": str(item.get("message") or item.get("code") or "DFM violation"),
                }
                if item.get("measured") is not None:
                    defect["measured"] = item["measured"]
                if item.get("limit") is not None:
                    defect["expected"] = item["limit"]
                defects.append(defect)
        _auto_record_verification(
            result,
            check_type="dfm",
            status=dfm_status,
            summary=(
                f"DFM audit ({process}"
                + (f"/{vendor_profile}" if vendor_profile else "")
                + f"): {len(violations)} violation(s), {len(scope_limits)} scope limitation(s)."
            ),
            part_ref=", ".join(object_names),
            source="auto:audit_dfm",
            metrics={
                "process": process,
                "vendor_profile": vendor_profile,
                "violation_count": len(violations),
                "scope_limitation_count": len(scope_limits),
                "valid": is_valid,
            },
            defects=defects,
        )
        if isinstance(result.get("violations"), list):
            if compact:
                grouped = _group_dfm_violations(violations)
                compacted = dict(result)
                compacted["violations"] = grouped
                compacted["compact"] = True
                compacted["rule_count"] = len(grouped)
                if violations:
                    stored_id = get_last_result_id()
                    if stored_id is None:
                        stored_id = _srv.audit_log.store_result(
                            method="audit_dfm",
                            bridge_request_id=0,
                            result=result,
                        )
                    if stored_id is not None:
                        compacted["result_id"] = stored_id
                    if any(group["count"] > 3 for group in grouped):
                        compacted["hint"] = (
                            "Violations grouped by rule (top 3 examples/rule); "
                            "pass compact=false or call "
                            "query_mcp_result(result_id=..., item_path='violations') "
                            "for the full flat list."
                        )
                return compacted
            return {**result, "compact": False}
    return result

