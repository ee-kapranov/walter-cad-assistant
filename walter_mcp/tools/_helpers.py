"""Shared project memory and verification log helpers for MCP tool modules."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from walter_bridge.project import normalize_document_ref
from walter_mcp import server as _srv
from walter_mcp.project_handoff import ProjectHandoffError, ProjectHandoffStore
from walter_mcp.project_memory import ProjectMemoryError, ProjectMemoryStore
from walter_mcp.verification_log import VerificationLogError, VerificationLogStore


def _project_memory_store(
    *,
    project_dir: str | None = None,
    document_path: str | None = None,
) -> ProjectMemoryStore:
    if project_dir is None and document_path is None:
        document_path = _active_project_document_path()
    if document_path is not None:
        store = ProjectMemoryStore.for_document(document_path)
        if (
            project_dir is not None
            and store.root != Path(project_dir).expanduser().resolve()
        ):
            raise ProjectMemoryError(
                "project_dir does not match the root resolved from document_path"
            )
        return store
    assert project_dir is not None
    return ProjectMemoryStore(Path(project_dir))



def _active_document_context() -> tuple[str, int | None]:
    """Return `(resolved_file_path, live_state_revision)` via lightweight `walter.hello`."""
    hello = _srv.client.call("walter.hello")
    raw_rev = hello.get("state_revision")
    live_rev = (
        raw_rev
        if isinstance(raw_rev, int) and not isinstance(raw_rev, bool) and raw_rev >= 0
        else None
    )
    if "active_document_file_path" in hello:
        file_path = hello.get("active_document_file_path")
    else:
        inspection = _srv.client.call("inspect_document")
        file_path = inspection.get("file_path")
        if live_rev is None:
            fallback_rev = inspection.get("state_revision")
            live_rev = (
                fallback_rev
                if isinstance(fallback_rev, int)
                and not isinstance(fallback_rev, bool)
                and fallback_rev >= 0
                else None
            )
    if not isinstance(file_path, str) or not file_path.strip():
        raise ProjectMemoryError(
            "A saved active FCStd document is required for project memory"
        )
    return str(Path(file_path).expanduser().resolve()), live_rev


def _active_project_document_path() -> str:
    document_path, _live_rev = _active_document_context()
    return document_path



def _verification_log_store(
    *,
    project_dir: str | None = None,
    document_path: str | None = None,
) -> VerificationLogStore:
    if project_dir is None and document_path is None:
        document_path = _active_project_document_path()
    if document_path is not None:
        store = VerificationLogStore.for_document(document_path)
        if (
            project_dir is not None
            and store.root != Path(project_dir).expanduser().resolve()
        ):
            raise VerificationLogError(
                "project_dir does not match the root resolved from document_path"
            )
        return store
    assert project_dir is not None
    return VerificationLogStore(Path(project_dir))


def _project_handoff_store(
    *,
    project_dir: str | None = None,
    document_path: str | None = None,
) -> ProjectHandoffStore:
    if project_dir is None and document_path is None:
        document_path = _active_project_document_path()
    if document_path is not None:
        store = ProjectHandoffStore.for_document(document_path)
        if (
            project_dir is not None
            and store.root != Path(project_dir).expanduser().resolve()
        ):
            raise ProjectHandoffError(
                "project_dir does not match the root resolved from document_path"
            )
        return store
    assert project_dir is not None
    return ProjectHandoffStore(Path(project_dir))



def _auto_record_verification(
    result: dict[str, Any],
    *,
    check_type: str,
    status: str,
    summary: str,
    part_ref: str | None = None,
    source: str,
    metrics: dict[str, Any] | None = None,
    defects: list[dict[str, Any]] | None = None,
    dedupe_key: str | None = None,
) -> None:
    file_path = result.get("file_path")
    if not isinstance(file_path, str) or not file_path.strip():
        return
    raw_rev = result.get("state_revision")
    state_revision = (
        raw_rev
        if isinstance(raw_rev, int) and not isinstance(raw_rev, bool) and raw_rev >= 0
        else None
    )
    try:
        store = VerificationLogStore.for_document(file_path)
        recorded = store.append(
            check_type=check_type,
            status=status,
            summary=summary,
            document_path=file_path,
            part_ref=part_ref,
            state_revision=state_revision,
            source=source,
            metrics=metrics,
            defects=defects,
            dedupe_key=dedupe_key,
        )
        result["verification_record_id"] = recorded["entry_id"]
    except (VerificationLogError, ProjectMemoryError, ValueError, OSError) as exc:
        result["verification_log_warning"] = str(exc)



def _auto_record_fem_result(
    payload: dict[str, Any],
    *,
    fallback_part_ref: str | None = None,
    dedupe_key: str | None = None,
) -> None:
    if not isinstance(payload, dict) or payload.get("solved") is not True:
        return
    results = payload.get("results") if isinstance(payload.get("results"), dict) else {}
    analysis_type = str(payload.get("analysis_type") or "static")
    safety_factor = results.get("safety_factor")
    convergence = payload.get("convergence")
    status = "pass"
    if (
        (isinstance(safety_factor, (int, float)) and safety_factor < 1.0)
        or (isinstance(convergence, dict) and convergence.get("converged") is False)
    ):
        status = "warning"
    sources = payload.get("sources")
    source_names = [
        str(item.get("Name"))
        for item in (sources if isinstance(sources, list) else [])
        if isinstance(item, dict) and isinstance(item.get("Name"), str)
    ]
    part_ref = ", ".join(source_names) if source_names else fallback_part_ref
    metrics: dict[str, Any] = {"analysis_type": analysis_type}
    for key in (
        "max_von_mises_mpa",
        "max_displacement_mm",
        "safety_factor",
        "modal_frequencies_hz",
        "eigenfrequencies_hz",
    ):
        if key in results and results[key] is not None:
            metrics[key] = results[key]
    if isinstance(convergence, dict):
        metrics["convergence"] = {
            key: convergence[key]
            for key in (
                "converged",
                "stress_delta_pct",
                "displacement_delta_pct",
                "coarse_mesh_size_mm",
                "fine_mesh_size_mm",
            )
            if key in convergence
        }
    summary = f"FEM {analysis_type} solve completed ({status})."
    if isinstance(results.get("max_von_mises_mpa"), (int, float)):
        summary = (
            f"FEM {analysis_type} solve: max von Mises "
            f"{results['max_von_mises_mpa']:.2f} MPa"
        )
        if isinstance(results.get("max_displacement_mm"), (int, float)):
            summary += f", max disp {results['max_displacement_mm']:.4f} mm"
        if isinstance(safety_factor, (int, float)):
            summary += f", SF {safety_factor:.2f}"
        summary += "."
    _auto_record_verification(
        payload,
        check_type="fem",
        status=status,
        summary=summary,
        part_ref=part_ref,
        source="auto:run_fem_analysis",
        metrics=metrics,
        dedupe_key=dedupe_key,
    )


def _auto_record_stl_slice_verification(
    result: dict[str, Any],
    *,
    tool_params: dict[str, Any],
) -> None:
    file_path = result.get("file_path")
    if not isinstance(file_path, str) or not file_path.strip():
        result["verification_log_warning"] = (
            "A saved active FCStd document is required to record verification results"
        )
        return
    from walter_bridge.mesh_slices import build_slice_verification_payload

    payload = build_slice_verification_payload(
        result,
        part_ref=tool_params.get("object_name"),
    )
    _auto_record_verification(
        result,
        check_type=payload["check_type"],
        status=payload["status"],
        summary=payload["summary"],
        part_ref=payload["part_ref"],
        source="auto:stl_slice_inspector",
        metrics=payload["metrics"],
        defects=payload["defects"],
    )


def _auto_record_assembly_skeleton_verification(
    result: dict[str, Any],
    *,
    tool_params: dict[str, Any],
) -> None:
    file_path = result.get("file_path")
    if not isinstance(file_path, str) or not file_path.strip():
        result["verification_log_warning"] = (
            "A saved active FCStd document is required to record verification results"
        )
        return
    from walter_bridge.assembly_audit import build_assembly_skeleton_verification_payload

    payload = build_assembly_skeleton_verification_payload(
        result,
        part_ref=tool_params.get("assembly_name"),
    )
    _auto_record_verification(
        result,
        check_type=payload["check_type"],
        status=payload["status"],
        summary=payload["summary"],
        part_ref=payload["part_ref"],
        source="auto:assembly_skeleton_audit",
        metrics=payload["metrics"],
        defects=payload["defects"],
    )



def _active_project_memory_target(
    *,
    project_dir: str | None = None,
    document_path: str | None = None,
) -> tuple[ProjectMemoryStore, str | None, str]:
    if project_dir is None and document_path is None:
        document_path = _active_project_document_path()
    if document_path is not None:
        resolved_doc_path = str(Path(document_path).expanduser().resolve())
        store = ProjectMemoryStore.for_document(resolved_doc_path)
        if (
            project_dir is not None
            and store.root != Path(project_dir).expanduser().resolve()
        ):
            raise ProjectMemoryError(
                "project_dir does not match the root resolved from document_path"
            )
        return (
            store,
            resolved_doc_path,
            normalize_document_ref(store.root, document_path=resolved_doc_path),
        )
    assert project_dir is not None
    return ProjectMemoryStore(Path(project_dir)), None, "*"

