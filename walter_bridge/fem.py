"""Native FreeCAD FEM capability checks and bounded CalculiX analysis."""

from __future__ import annotations

import importlib
import json
import math
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from walter_bridge.analysis import audit_geometry, world_shape_copy
from walter_bridge.inspector import object_summary, sanitize_model_string
from walter_bridge.protocol import WalterRpcError
from walter_bridge.viewport import _restore_camera, _snapshot_camera, capture_viewport

DEFAULT_TIMEOUT_SECONDS = 45.0
DEFAULT_MESH_SIZE_MM = 5.0
PROTECTED_FEM_IMPORT_TYPE_IDS = frozenset(
    {
        "PartDesign::Body",
        "Sketcher::SketchObject",
        "App::VarSet",
    }
)
FEM_ARTIFACT_TYPE_IDS = frozenset({"App::MaterialObjectPython"})


def is_fem_artifact_object(obj: Any) -> bool:
    """Return whether an object is valid inside the solved FEM artifact graph."""
    type_id = str(getattr(obj, "TypeId", ""))
    if type_id.startswith("Fem::") or type_id in FEM_ARTIFACT_TYPE_IDS:
        return True
    derived_from = getattr(obj, "isDerivedFrom", None)
    return bool(
        callable(derived_from)
        and any(
            derived_from(candidate)
            for candidate in (
                "Fem::FemAnalysis",
                "Fem::FemMeshObject",
                "Fem::FemResultObject",
            )
        )
    )
DEFAULT_YOUNGS_MODULUS_MPA = 210_000.0
DEFAULT_POISSON_RATIO = 0.3
DEFAULT_DENSITY_KG_M3 = 7_850.0
_SUB_ELEMENT_PATTERN = re.compile(r"(Face|Edge)([1-9][0-9]*)")


def get_fem_capabilities() -> dict[str, Any]:
    modules = ("ObjectsFem", "femmesh.gmshtools", "femtools.ccxtools")
    found_modules: list[str] = []
    module_paths: dict[str, str | None] = {}
    for module in modules:
        try:
            imported = importlib.import_module(module)
        except (ImportError, AttributeError, RuntimeError):
            module_paths[module] = None
            continue
        found_modules.append(module)
        module_paths[module] = str(getattr(imported, "__file__", None))
    gmsh_path = shutil.which("gmsh")
    calculix_path = shutil.which("ccx")
    status = (
        "available"
        if len(found_modules) == len(modules) and gmsh_path and calculix_path
        else "unavailable"
    )
    return {
        "status": status,
        "modules": list(modules),
        "found_modules": found_modules,
        "module_paths": module_paths,
        "gmsh_path": gmsh_path,
        "calculix_path": calculix_path,
        "guidance": (
            "Use FreeCAD 1.0+ with the FEM workbench, Gmsh, and CalculiX installed."
        ),
    }


def _require_fem_capability() -> dict[str, Any]:
    capability = get_fem_capabilities()
    if "femmesh.gmshtools" not in capability["found_modules"] or (
        "femtools.ccxtools" not in capability["found_modules"]
    ):
        raise WalterRpcError(
            "WORKBENCH_UNAVAILABLE",
            "The native FreeCAD FEM modules are unavailable",
            data={"capability": capability},
        )
    if capability["gmsh_path"] is None or capability["calculix_path"] is None:
        raise WalterRpcError(
            "SOLVER_UNAVAILABLE",
            "Gmsh and CalculiX are both required for native FEM analysis",
            data={"capability": capability},
        )
    return capability


def _number(
    params: dict[str, Any],
    name: str,
    default: float,
    *,
    minimum: float = 0.0,
    exclusive_minimum: bool = False,
    maximum: float | None = None,
) -> float:
    value = params.get(name, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be a number")
    result = float(value)
    lower_invalid = result <= minimum if exclusive_minimum else result < minimum
    if not math.isfinite(result) or lower_invalid or (
        maximum is not None and result > maximum
    ):
        qualifier = "greater than" if exclusive_minimum else "at least"
        constraint = f"{qualifier} {minimum}"
        if maximum is not None:
            constraint += f" and at most {maximum}"
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{name} must be finite and {constraint}",
        )
    return result


def _name(params: dict[str, Any], key: str, default: str) -> str:
    value = params.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise WalterRpcError("INVALID_REQUEST", f"{key} must be a non-empty string")
    return value.strip()


def _sub_elements(
    value: Any,
    name: str,
    shape: Any,
    *,
    allowed: set[str],
    required: bool = True,
) -> list[str]:
    if value is None and not required:
        return []
    if not isinstance(value, list) or (required and not value):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{name} must be a non-empty array" if required else f"{name} must be an array",
        )
    result: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"{name}[{index}] must identify a FaceN or EdgeN sub-element",
            )
        item = item.strip()
        match = _SUB_ELEMENT_PATTERN.fullmatch(item)
        if match is None or match.group(1) not in allowed:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"{name}[{index}] must identify an allowed sub-element",
                data={"allowed_types": sorted(allowed)},
            )
        number = int(match.group(2))
        count = len(shape.Faces) if match.group(1) == "Face" else len(shape.Edges)
        if number > count:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"{item} is outside the selected object's topology",
                data={"sub_element": item, "topology_count": count},
            )
        result.append(item)
    if len(set(result)) != len(result):
        raise WalterRpcError("INVALID_REQUEST", f"{name} must not contain duplicates")
    return result


def _load_values(params: dict[str, Any], shape: Any) -> list[dict[str, Any]]:
    value = params.get("loads", [])
    if not isinstance(value, list):
        raise WalterRpcError("INVALID_REQUEST", "loads must be an array")
    loads: list[dict[str, Any]] = []
    for index, raw in enumerate(value):
        if not isinstance(raw, dict):
            raise WalterRpcError("INVALID_REQUEST", f"loads[{index}] must be an object")
        load_type = raw.get("type")
        if load_type == "force":
            references = _sub_elements(
                raw.get("references"),
                f"loads[{index}].references",
                shape,
                allowed={"Face"},
            )
            direction = raw.get("direction_sub_element")
            if not isinstance(direction, str):
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"loads[{index}].direction_sub_element must be an EdgeN value",
                )
            _sub_elements(
                [direction],
                f"loads[{index}].direction_sub_element",
                shape,
                allowed={"Edge"},
            )
            loads.append(
                {
                    "type": "force",
                    "references": references,
                    "value": _number(
                        raw,
                        "force_n",
                        0.0,
                        minimum=0.0,
                        exclusive_minimum=True,
                    ),
                    "direction_sub_element": direction.strip(),
                    "reversed": bool(raw.get("reversed", False)),
                }
            )
        elif load_type == "pressure":
            references = _sub_elements(
                raw.get("references"),
                f"loads[{index}].references",
                shape,
                allowed={"Face"},
            )
            loads.append(
                {
                    "type": "pressure",
                    "references": references,
                    "value": _number(
                        raw,
                        "pressure_mpa",
                        0.0,
                        minimum=0.0,
                        exclusive_minimum=True,
                    ),
                    "reversed": bool(raw.get("reversed", False)),
                }
            )
        else:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"loads[{index}].type must be force or pressure",
            )
        if not isinstance(raw.get("reversed", False), bool):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"loads[{index}].reversed must be a boolean",
            )
    return loads


def _disjoint_assembly_pairs(
    sources: list[Any],
    tie_tolerance: float,
) -> list[dict[str, Any]]:
    assembly_shapes = [world_shape_copy(item) for item in sources]
    disjoint_pairs: list[dict[str, Any]] = []
    for index, first in enumerate(assembly_shapes):
        for second_index in range(index + 1, len(assembly_shapes)):
            second = assembly_shapes[second_index]
            common_volume = float(first.common(second).Volume)
            distance = float(first.distToShape(second)[0])
            if common_volume <= 0.05 and distance > tie_tolerance:
                disjoint_pairs.append(
                    {
                        "first": sources[index].Name,
                        "second": sources[second_index].Name,
                        "common_volume": common_volume,
                        "distance": distance,
                        "tie_tolerance": tie_tolerance,
                    }
                )
    return disjoint_pairs


def _remaining_seconds(deadline: float, stage: str) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise WalterRpcError(
            "TIMEOUT_EXCEEDED",
            f"FEM analysis exceeded its deadline during {stage}",
            data={"stage": stage},
        )
    return remaining


def _owned_working_directory(value: Any) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise WalterRpcError(
            "MESH_FAILED",
            "Gmsh did not expose an owned temporary working directory",
            data={"stage": "meshing", "working_directory": value},
        )
    path = Path(value).expanduser().resolve()
    if (
        not path.is_absolute()
        or path == Path.cwd().resolve()
        or not path.name.startswith(("fem_", "fcfem_"))
    ):
        raise WalterRpcError(
            "MESH_FAILED",
            "Refusing to clean an unrecognized Gmsh working directory",
            data={"stage": "meshing", "working_directory": str(path)},
        )
    return path


def _remove_working_directory(path: Path, stage: str) -> None:
    if not path.exists():
        return
    try:
        shutil.rmtree(path)
    except OSError as exc:
        raise WalterRpcError(
            "SOLVER_FAILED",
            f"Could not clean the FEM {stage} working directory",
            data={
                "stage": stage,
                "working_directory": str(path),
                "diagnostics": str(exc),
            },
        ) from exc


def _mesh_native(mesh: Any, deadline: float) -> dict[str, Any]:
    from femmesh import gmshtools

    tool = None
    working_directory: Path | None = None
    try:
        tool = gmshtools.GmshTools(mesh)
        tool.prepare()
        raw_working_directory = getattr(
            tool,
            "working_dir",
            getattr(tool.obj, "WorkingDirectory", ""),
        )
        working_directory = _owned_working_directory(raw_working_directory)
        tool.compute()
        remaining_ms = max(1, int(_remaining_seconds(deadline, "meshing") * 1000))
        if not tool.process.waitForFinished(remaining_ms):
            tool.process.kill()
            tool.process.waitForFinished(2000)
            raise WalterRpcError(
                "TIMEOUT_EXCEEDED",
                "Gmsh exceeded the FEM analysis deadline",
                data={"stage": "meshing"},
            )
        if tool.process.exitCode() != 0:
            raise WalterRpcError(
                "MESH_FAILED",
                "Gmsh failed to create a native FEM mesh",
                data={
                    "stage": "meshing",
                    "exit_code": int(tool.process.exitCode()),
                    "stderr": bytes(
                        tool.process.readAllStandardError()
                    ).decode("utf-8", errors="replace"),
                },
            )
        node_count = len(mesh.FemMesh.Nodes)
        volume_count = len(mesh.FemMesh.Volumes)
        if node_count == 0 or volume_count == 0:
            raise WalterRpcError(
                "MESH_FAILED",
                "Gmsh produced an empty FEM volume mesh",
                data={"stage": "meshing", "node_count": node_count},
            )
        return {
            "node_count": node_count,
            "volume_count": volume_count,
            "element_order": str(mesh.ElementOrder),
        }
    except WalterRpcError:
        raise
    except Exception as exc:
        raise WalterRpcError(
            "MESH_FAILED",
            f"Native Gmsh meshing failed: {exc}",
            data={"stage": "meshing"},
        ) from exc
    finally:
        if tool is not None and tool.process.state() != 0:
            tool.process.kill()
            tool.process.waitForFinished(2000)
        if working_directory is not None:
            _remove_working_directory(working_directory, "meshing")


def _run_calculix(
    analysis: Any,
    solver: Any,
    working_directory: Path,
    deadline: float,
) -> tuple[Any, dict[str, Any]]:
    from femtools import ccxtools

    tools = ccxtools.FemToolsCcx(analysis, solver)
    tools.update_objects()
    tools.setup_working_dir(str(working_directory))
    prerequisite_message = tools.check_prerequisites()
    if prerequisite_message:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Native FEM analysis is missing required prerequisites",
            data={"stage": "preflight", "diagnostics": prerequisite_message.strip()},
        )
    try:
        tools.write_inp_file()
        tools.setup_ccx()
        if not tools.ccx_binary_present or not tools.ccx_binary:
            raise WalterRpcError(
                "SOLVER_UNAVAILABLE",
                "FreeCAD could not validate the CalculiX binary",
                data={"stage": "solver", "calculix_path": tools.ccx_binary},
            )
        input_file = Path(tools.inp_file_name)
        completed = subprocess.run(
            [
                tools.ccx_binary,
                "-i",
                input_file.stem,
            ],
            cwd=input_file.parent,
            capture_output=True,
            text=True,
            timeout=_remaining_seconds(deadline, "solver"),
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise WalterRpcError(
            "TIMEOUT_EXCEEDED",
            "CalculiX exceeded the FEM analysis deadline",
            data={
                "stage": "solver",
                "stdout": str(exc.stdout or "")[-4000:],
                "stderr": str(exc.stderr or "")[-4000:],
            },
        ) from exc
    except WalterRpcError:
        raise
    except Exception as exc:
        raise WalterRpcError(
            "SOLVER_FAILED",
            f"CalculiX could not be executed: {exc}",
            data={"stage": "solver"},
        ) from exc
    if completed.returncode != 0:
        raise WalterRpcError(
            "SOLVER_FAILED",
            f"CalculiX exited with status {completed.returncode}",
            data={
                "stage": "solver",
                "exit_code": completed.returncode,
                "stdout": completed.stdout[-4000:],
                "stderr": completed.stderr[-4000:],
            },
        )
    tools.ccx_stdout = completed.stdout
    tools.ccx_stderr = completed.stderr
    try:
        tools.load_results()
    except Exception as exc:
        raise WalterRpcError(
            "SOLVER_FAILED",
            f"FreeCAD could not import CalculiX results: {exc}",
            data={"stage": "results"},
        ) from exc
    if not tools.results_present:
        raise WalterRpcError(
            "SOLVER_FAILED",
            "CalculiX completed without importable FEM results",
            data={
                "stage": "results",
                "stdout": completed.stdout[-4000:],
                "stderr": completed.stderr[-4000:],
            },
        )
    result_objects = [
        obj
        for obj in analysis.Group
        if obj.isDerivedFrom("Fem::FemResultObject")
    ]
    if not result_objects:
        raise WalterRpcError(
            "SOLVER_FAILED",
            "CalculiX completed without native result objects",
            data={"stage": "results"},
        )
    return tools, result_objects


def _result_metrics(
    analysis_type: str,
    result_objects: list[Any],
    yield_strength_mpa: float | None,
) -> dict[str, Any]:
    if analysis_type == "frequency":
        modes = sorted(
            (
                {
                    "result_name": result.Name,
                    "eigenmode": int(result.Eigenmode),
                    "frequency_hz": float(result.EigenmodeFrequency),
                }
                for result in result_objects
                if int(getattr(result, "Eigenmode", 0)) > 0
            ),
            key=lambda item: item["eigenmode"],
        )
        if not modes or any(mode["frequency_hz"] <= 0 for mode in modes):
            raise WalterRpcError(
                "SOLVER_FAILED",
                "CalculiX did not return valid positive modal frequencies",
                data={"stage": "results"},
            )
        return {"modes": modes, "frequencies_hz": [mode["frequency_hz"] for mode in modes]}
    result = result_objects[0]
    displacement_values = [float(value) for value in result.DisplacementLengths]
    stress_values = [float(value) for value in result.vonMises]
    if not displacement_values or not stress_values:
        raise WalterRpcError(
            "SOLVER_FAILED",
            "CalculiX did not return displacement and von Mises result arrays",
            data={"stage": "results", "result_name": result.Name},
        )
    maximum_displacement = max(displacement_values)
    maximum_stress = max(stress_values)
    return {
        "result_name": result.Name,
        "max_displacement_mm": maximum_displacement,
        "max_von_mises_mpa": maximum_stress,
        "safety_factor": (
            yield_strength_mpa / maximum_stress
            if yield_strength_mpa is not None and maximum_stress > 0
            else None
        ),
    }


def _relative_delta_percent(coarse: float, fine: float) -> float:
    denominator = max(abs(coarse), 1.0e-12)
    return abs(fine - coarse) / denominator * 100.0


def _convergence_metrics(
    coarse: dict[str, Any],
    fine: dict[str, Any],
) -> dict[str, Any]:
    displacement_delta = _relative_delta_percent(
        float(coarse["max_displacement_mm"]),
        float(fine["max_displacement_mm"]),
    )
    stress_delta = _relative_delta_percent(
        float(coarse["max_von_mises_mpa"]),
        float(fine["max_von_mises_mpa"]),
    )
    return {
        "displacement_delta_percent": displacement_delta,
        "peak_von_mises_delta_percent": stress_delta,
        "peak_von_mises_stress_delta_percent": stress_delta,
        "converged": displacement_delta < 5.0 and stress_delta < 5.0,
        "singularity_warning": displacement_delta < 5.0 and stress_delta > 20.0,
    }


def _capture_heatmap(gui: Any, document: Any, result: Any, mesh: Any) -> dict[str, Any]:
    if gui is None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "heatmap capture requires a running FreeCAD GUI",
        )
    view_object = getattr(mesh, "ViewObject", None)
    if view_object is None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "The native FEM mesh has no GUI view provider",
        )
    original_visibility = {
        obj.Name: bool(obj.ViewObject.Visibility)
        for obj in document.Objects
        if getattr(obj, "ViewObject", None) is not None
    }
    try:
        for obj in document.Objects:
            object_view = getattr(obj, "ViewObject", None)
            if object_view is not None:
                object_view.Visibility = False
        view_object.setNodeColorByScalars(
            result.NodeNumbers,
            result.vonMises,
        )
        view_object.Visibility = True
        captured = capture_viewport(
            gui,
            doc_name=document.Name,
            views=["iso"],
            display_mode="rendered",
            resolution=[1024, 768],
        )
        return {
            **captured["images"][0],
            "result_type": "von_mises",
            "unit": "MPa",
        }
    finally:
        view_object.resetNodeColor()
        for obj in document.Objects:
            object_view = getattr(obj, "ViewObject", None)
            if obj.Name in original_visibility and object_view is not None:
                object_view.Visibility = original_visibility[obj.Name]


def _snapshot_visual_state(gui: Any | None, document: Any) -> dict[str, Any] | None:
    if gui is None:
        return None
    get_document = getattr(gui, "getDocument", None)
    if not callable(get_document):
        return None
    gui_document = get_document(document.Name)
    if gui_document is None or gui_document.ActiveView is None:
        return None
    return {
        "view": gui_document.ActiveView,
        "camera": _snapshot_camera(gui_document.ActiveView),
        "visibility": {
            obj.Name: bool(obj.ViewObject.Visibility)
            for obj in document.Objects
            if getattr(obj, "ViewObject", None) is not None
        },
    }


def _restore_visual_state(
    gui: Any | None,
    document: Any,
    state: dict[str, Any] | None,
) -> None:
    if gui is None or state is None:
        return
    for obj in document.Objects:
        object_view = getattr(obj, "ViewObject", None)
        if obj.Name in state["visibility"] and object_view is not None:
            object_view.Visibility = state["visibility"][obj.Name]
    gui.updateGui()
    from PySide import QtCore

    application = QtCore.QCoreApplication.instance()
    if application is not None:
        application.processEvents()
    _restore_camera(state["view"], state["camera"])
    if application is not None:
        application.processEvents()
    _restore_camera(state["view"], state["camera"])


def _run_fem_analysis_once(
    app: Any,
    document: Any,
    state_revision: int,
    params: dict[str, Any],
    *,
    gui: Any | None = None,
    deadline: float | None = None,
) -> dict[str, Any]:
    """Create and run one native, undoable Gmsh/CalculiX analysis."""
    _require_fem_capability()
    analysis_type = params.get("analysis_type", "static")
    if analysis_type not in {"static", "frequency"}:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "analysis_type must be static or frequency",
        )
    object_name = params.get("object_name")
    object_names = params.get("object_names")
    if object_names is None:
        if not isinstance(object_name, str) or not object_name.strip():
            raise WalterRpcError(
                "INVALID_REQUEST",
                "object_name or object_names is required",
            )
        names = [object_name.strip()]
    elif not isinstance(object_names, list) or not object_names:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "object_names must be a non-empty array",
        )
    else:
        names = []
        for name in object_names:
            if not isinstance(name, str) or not name.strip():
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    "object_names entries must be non-empty strings",
                )
            names.append(name.strip())
        if len(set(names)) != len(names):
            raise WalterRpcError(
                "INVALID_REQUEST",
                "object_names must not contain duplicates",
            )
        if object_name is not None and object_name not in names:
            names.insert(0, object_name.strip())

    sources = []
    for name in names:
        source = document.getObject(name)
        if source is None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Object {name!r} was not found",
            )
        sources.append(source)
    source = sources[0]
    object_name = source.Name
    shape = getattr(source, "Shape", None)
    if shape is None or shape.isNull():
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {object_name!r} has no FEM-compatible shape",
        )
    fixed_elements = _sub_elements(
        params.get("fixed_sub_elements"),
        "fixed_sub_elements",
        shape,
        allowed={"Face", "Edge"},
    )
    loads = _load_values(params, shape)
    if analysis_type == "static" and not loads:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Static FEM analysis requires at least one force or pressure load",
        )
    if analysis_type == "frequency" and loads:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Frequency FEM analysis does not accept static force or pressure loads",
        )
    capture_heatmap = params.get("capture_heatmap", False)
    if not isinstance(capture_heatmap, bool):
        raise WalterRpcError("INVALID_REQUEST", "capture_heatmap must be a boolean")
    if capture_heatmap and analysis_type != "static":
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Heatmap capture is supported for static analysis only",
        )
    timeout_seconds = _number(
        params,
        "timeout_seconds",
        DEFAULT_TIMEOUT_SECONDS,
        minimum=1.0,
        maximum=55.0,
    )
    mesh_size_mm = _number(
        params,
        "mesh_size_mm",
        DEFAULT_MESH_SIZE_MM,
        minimum=0.0,
        exclusive_minimum=True,
    )
    youngs_modulus_mpa = _number(
        params,
        "youngs_modulus_mpa",
        DEFAULT_YOUNGS_MODULUS_MPA,
        minimum=0.0,
        exclusive_minimum=True,
    )
    poisson_ratio = _number(
        params,
        "poisson_ratio",
        DEFAULT_POISSON_RATIO,
        minimum=0.0,
        maximum=0.499999,
    )
    density_kg_m3 = _number(
        params,
        "density_kg_m3",
        DEFAULT_DENSITY_KG_M3,
        minimum=0.0,
        exclusive_minimum=True,
    )
    yield_strength = params.get("yield_strength_mpa")
    yield_strength_mpa = (
        None
        if yield_strength is None
        else _number(
            params,
            "yield_strength_mpa",
            0.0,
            minimum=0.0,
            exclusive_minimum=True,
        )
    )
    eigenmodes_count = params.get("eigenmodes_count", 3)
    if (
        isinstance(eigenmodes_count, bool)
        or not isinstance(eigenmodes_count, int)
        or not 1 <= eigenmodes_count <= 100
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "eigenmodes_count must be an integer from 1 to 100",
        )
    low_frequency = _number(
        params,
        "eigenmode_low_hz",
        0.01,
        minimum=0.0,
    )
    high_frequency = _number(
        params,
        "eigenmode_high_hz",
        1_000_000.0,
        minimum=0.0,
        exclusive_minimum=True,
    )
    if high_frequency <= low_frequency:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "eigenmode_high_hz must be greater than eigenmode_low_hz",
        )
    tie_tolerance = _number(
        params,
        "tie_tolerance",
        0.05,
        minimum=0.0,
        exclusive_minimum=True,
    )
    preflight = audit_geometry(
        document,
        state_revision,
        {"object_names": names, "interference_threshold": 0.05},
    )
    if not preflight["valid_geometry"]:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "FEM source geometry failed native BOP and manifold preflight",
            data={"preflight": preflight},
        )
    if len(sources) > 1:
        disjoint_pairs = _disjoint_assembly_pairs(sources, tie_tolerance)
        if disjoint_pairs:
            raise WalterRpcError(
                "DISJOINT_ASSEMBLY_FEM",
                "Assembly components are not bonded within the tie tolerance",
                data={"disjoint_pairs": disjoint_pairs},
            )
    analysis_name = _name(params, "analysis_name", "FEMAnalysis")
    material_name = _name(params, "material_name", "WALTER Steel")
    if document.getObject(analysis_name) is not None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {analysis_name!r} already exists",
        )

    import ObjectsFem

    deadline = deadline or (time.monotonic() + timeout_seconds)
    calculix_directory = Path(tempfile.mkdtemp(prefix="walter-fem-ccx-"))
    visual_state = _snapshot_visual_state(gui, document)
    try:
        analysis = ObjectsFem.makeAnalysis(document, analysis_name)
        analysis.Label = f"WALTER {analysis_type.title()} FEM Analysis"
        solver = ObjectsFem.makeSolverCalculiXCcxTools(
            document,
            f"{analysis_name}Solver",
        )
        solver.WorkingDir = ""
        solver.AnalysisType = analysis_type
        solver.GeometricalNonlinearity = False
        solver.ThermoMechSteadyState = False
        solver.MatrixSolverType = "default"
        solver.IterationsControlParameterTimeUse = False
        if analysis_type == "frequency":
            solver.EigenmodesCount = eigenmodes_count
            solver.EigenmodeLowLimit = f"{low_frequency} Hz"
            solver.EigenmodeHighLimit = f"{high_frequency} Hz"
        analysis.addObject(solver)

        material = ObjectsFem.makeMaterialSolid(
            document,
            f"{analysis_name}Material",
        )
        material_values = material.Material
        material_values["Name"] = material_name
        material_values["YoungsModulus"] = f"{youngs_modulus_mpa} MPa"
        material_values["PoissonRatio"] = str(poisson_ratio)
        material_values["Density"] = f"{density_kg_m3} kg/m^3"
        material.Material = material_values
        analysis.addObject(material)

        fixed = ObjectsFem.makeConstraintFixed(
            document,
            f"{analysis_name}Fixed",
        )
        fixed.References = [
            (assembly_source, sub_element)
            for assembly_source in sources
            for sub_element in fixed_elements
        ]
        analysis.addObject(fixed)

        for index, load in enumerate(loads, 1):
            if load["type"] == "force":
                constraint = ObjectsFem.makeConstraintForce(
                    document,
                    f"{analysis_name}Force{index}",
                )
                constraint.References = [
                    (source, sub_element) for sub_element in load["references"]
                ]
                constraint.Force = f"{load['value']} N"
                constraint.Direction = (source, [load["direction_sub_element"]])
                constraint.Reversed = load["reversed"]
            else:
                constraint = ObjectsFem.makeConstraintPressure(
                    document,
                    f"{analysis_name}Pressure{index}",
                )
                constraint.References = [
                    (source, sub_element) for sub_element in load["references"]
                ]
                constraint.Pressure = f"{load['value']} MPa"
                constraint.Reversed = load["reversed"]
            analysis.addObject(constraint)

        mesh = analysis.addObject(
            ObjectsFem.makeMeshGmsh(document, f"{analysis_name}Mesh")
        )[0]
        if len(sources) > 1:
            import Part

            mesh.Shape = Part.makeCompound(
                [world_shape_copy(assembly_source) for assembly_source in sources]
            )
        else:
            mesh.Shape = source
        mesh.CharacteristicLengthMax = f"{mesh_size_mm} mm"
        mesh.CharacteristicLengthMin = (
            f"{max(mesh_size_mm / 5.0, 0.1)} mm"
        )
        mesh.ElementOrder = "2nd" if analysis_type == "static" else "1st"
        mesh.SecondOrderLinear = False
        document.recompute()
        mesh_metrics = _mesh_native(mesh, deadline)

        _remaining_seconds(deadline, "solver")
        _tools, result_objects = _run_calculix(
            analysis,
            solver,
            calculix_directory,
            deadline,
        )
        metrics = _result_metrics(
            analysis_type,
            result_objects,
            yield_strength_mpa,
        )
        heatmap = None
        if capture_heatmap:
            if gui is None:
                heatmap = {
                    "captured": False,
                    "skipped": True,
                    "reason": "heatmap capture requires a running FreeCAD GUI",
                }
            else:
                static_result = result_objects[0]
                heatmap = _capture_heatmap(gui, document, static_result, mesh)
        return {
            "doc_name": document.Name,
            "file_path": sanitize_model_string(getattr(document, "FileName", "") or "") or None,
            "state_revision": state_revision,
            "analysis_type": analysis_type,
            "analysis": object_summary(analysis, include_visibility=False),
            "source": object_summary(source, include_visibility=False),
            "sources": [
                object_summary(assembly_source, include_visibility=False)
                for assembly_source in sources
            ],
            "assembly": len(sources) > 1,
            "tie_tolerance": tie_tolerance,
            "per_part_results": (
                [
                    {
                        "object_name": assembly_source.Name,
                        "peak_von_mises_mpa": (
                            metrics.get("max_von_mises_mpa")
                            if isinstance(metrics, dict)
                            else None
                        ),
                        "safety_factor": (
                            metrics.get("safety_factor")
                            if isinstance(metrics, dict)
                            else None
                        ),
                        "max_displacement_mm": (
                            metrics.get("max_displacement_mm")
                            if isinstance(metrics, dict)
                            else None
                        ),
                    }
                    for assembly_source in sources
                ]
                if analysis_type == "static"
                else []
            ),
            "solver": object_summary(solver, include_visibility=False),
            "mesh": {
                **object_summary(mesh, include_visibility=False),
                **mesh_metrics,
            },
            "material": {
                "youngs_modulus_mpa": youngs_modulus_mpa,
                "poisson_ratio": poisson_ratio,
                "density_kg_m3": density_kg_m3,
                "yield_strength_mpa": yield_strength_mpa,
            },
            "fixed_sub_elements": fixed_elements,
            "loads": loads,
            "preflight": preflight,
            "results": metrics,
            "result_objects": [
                object_summary(result, include_visibility=False)
                for result in result_objects
            ],
            "heatmap": heatmap,
            "solved": True,
            "timeout_seconds": timeout_seconds,
        }
    finally:
        _remove_working_directory(calculix_directory, "solver")
        _restore_visual_state(gui, document, visual_state)


def run_fem_analysis(
    app: Any,
    document: Any,
    state_revision: int,
    params: dict[str, Any],
    *,
    gui: Any | None = None,
) -> dict[str, Any]:
    """Run one solve or a bounded two-mesh convergence check."""
    check_convergence = params.get("check_convergence", False)
    if not isinstance(check_convergence, bool):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "check_convergence must be a boolean",
        )
    if not check_convergence:
        return _run_fem_analysis_once(
            app,
            document,
            state_revision,
            params,
            gui=gui,
        )
    if params.get("analysis_type", "static") != "static":
        raise WalterRpcError(
            "INVALID_REQUEST",
            "check_convergence is supported for static analysis only",
        )

    timeout_seconds = _number(
        params,
        "timeout_seconds",
        DEFAULT_TIMEOUT_SECONDS,
        minimum=1.0,
        maximum=55.0,
    )
    mesh_size_mm = _number(
        params,
        "mesh_size_mm",
        DEFAULT_MESH_SIZE_MM,
        minimum=0.0,
        exclusive_minimum=True,
    )
    analysis_name = _name(params, "analysis_name", "FEMAnalysis")
    deadline = time.monotonic() + timeout_seconds
    existing_names = {obj.Name for obj in document.Objects}
    coarse_params = {
        **params,
        "check_convergence": False,
        "capture_heatmap": False,
        "analysis_name": f"{analysis_name}Coarse",
    }
    coarse = _run_fem_analysis_once(
        app,
        document,
        state_revision,
        coarse_params,
        gui=gui,
        deadline=deadline,
    )
    coarse_names = {obj.Name for obj in document.Objects} - existing_names
    for object_name in sorted(coarse_names, reverse=True):
        if document.getObject(object_name) is not None:
            document.removeObject(object_name)
    document.recompute()

    fine_params = {
        **params,
        "check_convergence": False,
        "mesh_size_mm": mesh_size_mm / 1.5,
    }
    fine = _run_fem_analysis_once(
        app,
        document,
        state_revision,
        fine_params,
        gui=gui,
        deadline=deadline,
    )
    convergence = _convergence_metrics(
        coarse["results"],
        fine["results"],
    )
    return {
        **fine,
        "coarse_mesh": coarse["mesh"],
        "coarse_results": coarse["results"],
        "convergence": {
            **convergence,
            "coarse_mesh_size_mm": mesh_size_mm,
            "fine_mesh_size_mm": mesh_size_mm / 1.5,
        },
    }


def child_main(request_path: str, result_path: str) -> None:
    """Run one FEM request in an isolated ``freecadcmd`` process."""
    import FreeCAD as child_app

    request_file = Path(request_path)
    output_file = Path(result_path)
    document = None
    try:
        request = json.loads(request_file.read_text(encoding="utf-8"))
        if not isinstance(request, dict):
            raise ValueError("FEM worker request must be a JSON object")
        document_path = request.get("document_path")
        params = request.get("params")
        state_revision = request.get("state_revision")
        if not isinstance(document_path, str) or not isinstance(params, dict):
            raise ValueError("FEM worker request is missing document_path or params")
        snapshot = Path(document_path).resolve(strict=True)
        workspace = request_file.resolve(strict=True).parent
        if snapshot.parent != workspace or snapshot.suffix.lower() != ".fcstd":
            raise ValueError("FEM worker document must be an FCStd snapshot in its workspace")
        document = child_app.openDocument(str(snapshot))
        original_object_names = {
            obj.Name for obj in getattr(document, "Objects", [])
        }
        result = run_fem_analysis(
            child_app,
            document,
            state_revision if isinstance(state_revision, int) else 0,
            params,
        )
        document.recompute()
        added_objects = [
            obj
            for obj in getattr(document, "Objects", [])
            if obj.Name not in original_object_names
        ]
        protected_objects = sorted(
            obj.Name
            for obj in added_objects
            if obj.TypeId in PROTECTED_FEM_IMPORT_TYPE_IDS
        )
        if protected_objects:
            raise WalterRpcError(
                "SOLVER_FAILED",
                "FEM solve created protected source-DAG objects",
                data={"object_names": protected_objects},
            )
        fem_object_names = sorted(
            obj.Name for obj in added_objects if is_fem_artifact_object(obj)
        )
        solved_document_path = output_file.with_name("solved.FCStd")
        document.saveCopy(str(solved_document_path))
        source_file_path = request.get("source_file_path")
        output_payload = {
            **result,
            "solved_document_path": str(solved_document_path),
            "fem_object_names": fem_object_names,
        }
        if isinstance(source_file_path, str) and source_file_path.strip():
            output_payload["file_path"] = source_file_path.strip()
        output_file.write_text(
            json.dumps(
                output_payload,
                ensure_ascii=False,
                allow_nan=False,
            ),
            encoding="utf-8",
        )
    except BaseException as exc:
        error_code = getattr(exc, "error_code", "SOLVER_FAILED")
        data = getattr(exc, "data", {}) if isinstance(getattr(exc, "data", {}), dict) else {}
        output_file.write_text(
            json.dumps(
                {
                    "worker_error": {
                        "error_code": error_code,
                        "message": str(exc) or type(exc).__name__,
                        "data": data,
                    }
                },
                ensure_ascii=False,
                allow_nan=False,
            ),
            encoding="utf-8",
        )
    finally:
        if document is not None:
            child_app.closeDocument(document.Name)
