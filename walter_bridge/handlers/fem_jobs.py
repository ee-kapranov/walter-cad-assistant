"""Background FreeCAD FEM worker orchestration and artifact merge helpers."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any

from walter_bridge.fem import (
    _capture_heatmap,
    _restore_visual_state,
    _snapshot_visual_state,
    is_fem_artifact_object,
)
from walter_bridge.inspector import (
    is_edit_mode_active,
    resolve_document,
    sanitize_model_string,
)
from walter_bridge.protocol import WalterRpcError


def _disp_mod() -> Any:
    import walter_bridge.dispatcher as disp_mod

    return disp_mod


def start_background_fem(dispatcher: Any, call: Any) -> Any:
    document = resolve_document(dispatcher.app, call.params.get("doc_name"))
    if is_edit_mode_active(dispatcher.app, document, dispatcher.gui):
        dispatcher.agent_status.set(
            "paused_edit_mode",
            "Waiting for FreeCAD edit mode to close",
            agent_name=call.agent_name,
            agent_role=call.agent_role,
        )
        raise WalterRpcError(
            "BUSY_IN_EDIT_MODE",
            "FreeCAD has an active Task Panel or Sketch edit mode",
        )
    dispatcher.revisions.check(document, call.params.get("expected_revision"))
    timeout = float(call.params.get("timeout_seconds", 45.0))
    workspace = Path(tempfile.mkdtemp(prefix="walter-fem-job-"))
    snapshot = workspace / f"{document.Name}.FCStd"
    try:
        document.saveCopy(str(snapshot))
        params = dict(call.params)
        params.pop("request_id", None)
        params.pop("deadline_ms", None)
        params["capture_heatmap"] = False
        dispatcher.agent_status.set(
            "solving",
            "Preparing isolated FEM solve",
            agent_name=call.agent_name,
            agent_role=call.agent_role,
        )
        job = dispatcher.worker.start_python_job(
            executable=_disp_mod().resolve_freecadcmd(dispatcher.app),
            module="walter_bridge.fem",
            request={
                "document_path": str(snapshot),
                "source_file_path": (
                    sanitize_model_string(getattr(document, "FileName", "") or "")
                    or None
                ),
                "state_revision": dispatcher.revisions.revision(document),
                "params": params,
            },
            timeout_seconds=timeout + 2.0,
            workspace=workspace,
            retain_workspace_on_success=True,
        )
    except Exception:
        shutil.rmtree(workspace, ignore_errors=True)
        raise
    dispatcher.agent_status.set(
        "solving",
        "Running isolated Gmsh/CalculiX analysis",
        ttl_seconds=timeout + 30.0,
        active_job_id=job.job_id,
        agent_name=call.agent_name,
        agent_role=call.agent_role,
    )
    return job


def poll_background_calls(dispatcher: Any) -> int:
    completed = 0
    for job_id, call in list(dispatcher._background_calls.items()):
        job_status = dispatcher.worker.status(job_id)
        if job_status is None or job_status["status"] == "running":
            continue
        dispatcher._background_calls.pop(job_id, None)
        if job_status["status"] == "completed":
            try:
                result = complete_background_fem(dispatcher, 
                    call,
                    dict(job_status.get("result") or {}),
                )
                call.future.set_result(
                    {
                        **result,
                        "job_id": job_id,
                        "job_status": "completed",
                    }
                )
                if call.request_id is not None:
                    dispatcher._journal_update(
                        call.request_id,
                        status="committed",
                        state_revision=result.get("state_revision"),
                    )
            except BaseException as exc:
                call.future.set_exception(exc)
                if call.request_id is not None:
                    dispatcher._journal_update(
                        call.request_id,
                        status="aborted",
                        error_code=getattr(exc, "error_code", "INTERNAL_ERROR"),
                    )
            finally:
                release = getattr(dispatcher.worker, "release", None)
                if callable(release):
                    release(job_id)
        else:
            job_result = job_status.get("result")
            result_error_code = (
                job_result.get("error_code")
                if isinstance(job_result, dict)
                else None
            )
            error_code = {
                "timed_out": "TIMEOUT_EXCEEDED",
                "cancelled": "CANCELLED",
                "failed": "SOLVER_FAILED",
            }.get(job_status["status"], "SOLVER_FAILED")
            if (
                job_status["status"] == "failed"
                and isinstance(result_error_code, str)
                and result_error_code
            ):
                error_code = result_error_code
            call.future.set_exception(
                WalterRpcError(
                    error_code,
                    job_status.get("error")
                    or f"FEM background job {job_status['status']}",
                    data=job_status,
                )
            )
            if call.request_id is not None:
                dispatcher._journal_update(
                    call.request_id,
                    status="aborted",
                    error_code=error_code,
                )
        dispatcher._clear_active_request(call)
        if dispatcher.agent_status.snapshot()["active_job_id"] == job_id:
            dispatcher.agent_status.idle()
        completed += 1
    return completed


def complete_background_fem(
    dispatcher: Any,
    call: Any,
    result: dict[str, Any],
) -> dict[str, Any]:
    document = resolve_document(dispatcher.app, call.params.get("doc_name"))
    artifact_value = result.pop("solved_document_path", None)
    fem_object_names = result.pop("fem_object_names", None)
    if dispatcher.gui is None:
        if call.params.get("capture_heatmap") is True:
            result["heatmap"] = {
                "captured": False,
                "skipped": True,
                "reason": "heatmap capture requires a running FreeCAD GUI",
            }
        return {
            **result,
            "file_path": (
                sanitize_model_string(getattr(document, "FileName", "") or "")
                or None
            ),
            "state_revision": dispatcher.revisions.revision(document),
        }
    if is_edit_mode_active(dispatcher.app, document, dispatcher.gui):
        raise WalterRpcError(
            "BUSY_IN_EDIT_MODE",
            "FreeCAD has an active Task Panel or Sketch edit mode",
            data={"state_revision": dispatcher.revisions.revision(document)},
        )
    dispatcher.revisions.check(document, call.params.get("expected_revision"))
    if not isinstance(artifact_value, str):
        raise WalterRpcError(
            "SOLVER_FAILED",
            "FEM background job did not persist a solved document artifact",
        )
    artifact = Path(artifact_value).resolve(strict=True)
    visual_state = _snapshot_visual_state(dispatcher.gui, document)
    with dispatcher.revisions.managed_write(document):
        document.openTransaction("WALTER: Run native FEM analysis")
        try:
            merge_fem_artifact(
                document,
                artifact,
                fem_object_names=fem_object_names,
            )
            document.recompute()
            if dispatcher.gui is not None and call.params.get("capture_heatmap") is True:
                mesh_name = str((result.get("mesh") or {}).get("Name") or "")
                result_name = ""
                result_objects = result.get("result_objects") or []
                if result_objects:
                    result_name = str(result_objects[0].get("Name") or "")
                mesh = document.getObject(mesh_name)
                fem_result = document.getObject(result_name)
                if mesh is None or fem_result is None:
                    raise WalterRpcError(
                        "SOLVER_FAILED",
                        "Solved FEM artifact is missing its native mesh or result",
                        data={
                            "mesh_name": mesh_name,
                            "result_name": result_name,
                        },
                    )
                result["heatmap"] = _capture_heatmap(
                    dispatcher.gui,
                    document,
                    fem_result,
                    mesh,
                )
            document.commitTransaction()
        except BaseException:
            document.abortTransaction()
            raise
        finally:
            _restore_visual_state(dispatcher.gui, document, visual_state)
    if dispatcher.gui is not None:
        dispatcher.gui.updateGui()
    return {
        **result,
        "file_path": (
            sanitize_model_string(getattr(document, "FileName", "") or "")
            or None
        ),
        "state_revision": dispatcher.revisions.revision(document),
    }


def merge_fem_artifact(
    document: Any,
    artifact: Path,
    *,
    fem_object_names: Any = None,
) -> None:
    if (
        not isinstance(fem_object_names, list)
        or not fem_object_names
        or any(
            not isinstance(name, str) or not name.strip()
            for name in fem_object_names
        )
        or len(set(fem_object_names)) != len(fem_object_names)
    ):
        raise WalterRpcError(
            "SOLVER_FAILED",
            "FEM background job did not provide a valid analysis object manifest",
        )
    manifest = {name.strip() for name in fem_object_names}
    conflicts = [
        name
        for name in sorted(manifest)
        if document.getObject(name) is not None
        and not is_fem_artifact_object(document.getObject(name))
    ]
    if conflicts:
        raise WalterRpcError(
            "SOLVER_FAILED",
            "FEM object names collide with non-FEM document objects",
            data={"object_names": conflicts},
        )
    for name in sorted(manifest, reverse=True):
        existing = document.getObject(name)
        if existing is not None:
            document.removeObject(name)
    existing_objects = list(document.Objects)
    merge_project = getattr(document, "mergeProject", None)
    if not callable(merge_project):
        raise WalterRpcError(
            "SOLVER_FAILED",
            "FreeCAD document does not expose mergeProject for FEM result import",
        )
    merge_project(str(artifact))
    imported = [
        obj
        for obj in document.Objects
        if all(obj is not existing for existing in existing_objects)
    ]
    invalid_imports = sorted(
        obj.Name
        for obj in imported
        if obj.Name in manifest and not is_fem_artifact_object(obj)
    )
    if invalid_imports:
        raise WalterRpcError(
            "SOLVER_FAILED",
            "Solved FEM artifact contains non-FEM analysis objects",
            data={"object_names": invalid_imports},
        )
    replacements: dict[Any, Any] = {}
    for original in existing_objects:
        matches = [
            candidate
            for candidate in imported
            if candidate.TypeId == original.TypeId
            and candidate.Label == original.Label
            and candidate.Name.startswith(original.Name)
        ]
        if matches:
            replacements[matches[0]] = original

    for imported_object in imported:
        if imported_object.Name not in manifest:
            continue
        for property_name in imported_object.PropertiesList:
            try:
                property_type = imported_object.getTypeIdOfProperty(property_name)
                if "Link" not in property_type:
                    continue
                current = getattr(imported_object, property_name)
                if not contains_fem_replacement(
                    current,
                    replacements,
                ):
                    continue
                setattr(
                    imported_object,
                    property_name,
                    replace_fem_links(current, replacements),
                )
            except (AttributeError, RuntimeError, TypeError, ValueError) as exc:
                raise WalterRpcError(
                    "SOLVER_FAILED",
                    "Could not remap solved FEM artifact dependencies",
                    data={
                        "object_name": imported_object.Name,
                        "property_name": property_name,
                        "diagnostics": str(exc),
                    },
                ) from exc
    retained = [obj for obj in imported if obj.Name in manifest]
    missing = sorted(manifest - {obj.Name for obj in retained})
    if missing:
        raise WalterRpcError(
            "SOLVER_FAILED",
            "Solved FEM artifact did not contain its declared analysis objects",
            data={"object_names": missing},
        )
    for duplicate in reversed(imported):
        if (
            duplicate.Name not in manifest
            and document.getObject(duplicate.Name) is not None
        ):
            document.removeObject(duplicate.Name)


def replace_fem_links(value: Any, replacements: dict[Any, Any]) -> Any:
    try:
        replacement = replacements.get(value)
    except TypeError:
        replacement = None
    if replacement is not None:
        return replacement
    if isinstance(value, tuple):
        return tuple(
            replace_fem_links(item, replacements)
            for item in value
        )
    if isinstance(value, list):
        return [
            replace_fem_links(item, replacements)
            for item in value
        ]
    return value


def contains_fem_replacement(
    value: Any,
    replacements: dict[Any, Any],
) -> bool:
    try:
        if replacements.get(value) is not None:
            return True
    except TypeError:
        pass
    if isinstance(value, (tuple, list)):
        return any(
            contains_fem_replacement(item, replacements)
            for item in value
        )
    return False

