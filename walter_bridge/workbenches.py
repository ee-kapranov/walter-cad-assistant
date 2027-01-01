"""Optional FreeCAD workbench capability and native Assembly operations."""

from __future__ import annotations

import importlib
import importlib.util
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from walter_bridge.analysis import DEFAULT_INTERFERENCE_THRESHOLD
from walter_bridge.documents import is_partial_document
from walter_bridge.inspector import (
    object_summary,
    resolve_object_reference,
    sanitize_model_string,
    validate_cross_document_link,
)
from walter_bridge.modeling import _hide_consumed_sketch
from walter_bridge.protocol import WalterRpcError

_JOINT_TYPES = {
    "Fixed": 0,
    "Revolute": 1,
    "Cylindrical": 2,
    "Slider": 3,
}
_WORKBENCHS = {
    "assembly": {
        "display_name": "Assembly",
        "modules": ("JointObject",),
        "guidance": "Use a FreeCAD 1.0+ build with the Assembly workbench enabled.",
    },
    "sheetmetal": {
        "display_name": "SheetMetal",
        "modules": (
            "SheetMetalTools",
            "SheetMetalBaseCmd",
            "SheetMetalCmd",
            "SheetMetalUnfoldCmd",
        ),
        "guidance": "Install and enable the SheetMetal workbench, then restart FreeCAD once.",
    },
    "fasteners": {
        "display_name": "Fasteners",
        "modules": ("FastenerBase", "FastenersCmd"),
        "guidance": "Install and enable the Fasteners addon, then restart FreeCAD once.",
    },
}
_EDGE_NAME = re.compile(r"^Edge([1-9][0-9]*)$")
_FACE_NAME = re.compile(r"^Face([1-9][0-9]*)$")


@dataclass(frozen=True)
class _SheetMetalRuntime:
    base: Any
    bend: Any
    unfold: Any
    source_path: str | None


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, AttributeError, ValueError):
        return False


def _sheetmetal_paths() -> list[Path]:
    candidates: set[Path] = set()
    try:
        import FreeCAD as app

        candidates.add(Path(app.getUserAppDataDir()).resolve())
    except (AttributeError, ImportError, OSError):
        pass
    candidates.add((Path.home() / ".local" / "share" / "FreeCAD").resolve())
    candidates.add((Path.home() / ".local" / "share" / "freecad").resolve())
    paths: set[Path] = set()
    for root in candidates:
        paths.update(
            path
            for pattern in (
                "*/Mod/sheetmetal",
                "Mod/sheetmetal",
                "*/Mod/SheetMetal",
                "Mod/SheetMetal",
            )
            for path in root.glob(pattern)
            if path.is_dir()
        )
    return sorted(paths)


def _import_sheetmetal_modules() -> tuple[dict[str, Any], list[dict[str, str]], str | None]:
    modules: dict[str, Any] = {}
    errors: list[dict[str, str]] = []
    source_path: str | None = None
    names = _WORKBENCHS["sheetmetal"]["modules"]
    for path in _sheetmetal_paths():
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))
            source_path = str(path)
        elif source_path is None:
            source_path = str(path)
        importlib.invalidate_caches()
        loaded: dict[str, Any] = {}
        for name in names:
            try:
                loaded[name] = importlib.import_module(name)
            except (ImportError, AttributeError, OSError, RuntimeError) as exc:
                errors.append({"module": name, "message": str(exc), "path": str(path)})
        if all(name in loaded for name in names):
            modules = loaded
            break
        if loaded:
            modules = loaded
    if not modules:
        for name in names:
            try:
                modules[name] = importlib.import_module(name)
            except (ImportError, AttributeError, OSError, RuntimeError) as exc:
                errors.append({"module": name, "message": str(exc), "path": "sys.path"})
    return modules, errors, source_path


def _sheetmetal_runtime() -> tuple[_SheetMetalRuntime | None, dict[str, Any]]:
    modules, errors, source_path = _import_sheetmetal_modules()
    entry_points = {
        "base_wall": ("SheetMetalBaseCmd", "SMBaseBend"),
        "bend": ("SheetMetalCmd", "SMBendWall"),
        "unfold": ("SheetMetalUnfoldCmd", "SMUnfold"),
    }
    missing_entry_points = [
        f"{module_name}.{attribute}"
        for module_name, attribute in entry_points.values()
        if not hasattr(modules.get(module_name), attribute)
    ]
    found_modules = [name for name in _WORKBENCHS["sheetmetal"]["modules"] if name in modules]
    details = {
        "display_name": "SheetMetal",
        "modules": list(_WORKBENCHS["sheetmetal"]["modules"]),
        "found_modules": found_modules,
        "entry_points": {
            operation: f"{module_name}.{attribute}"
            for operation, (module_name, attribute) in entry_points.items()
        },
        "missing_entry_points": missing_entry_points,
        "source_path": source_path,
        "errors": errors,
        "guidance": _WORKBENCHS["sheetmetal"]["guidance"],
    }
    if not found_modules:
        details["status"] = "unavailable"
    elif len(found_modules) != len(_WORKBENCHS["sheetmetal"]["modules"]) or missing_entry_points:
        details["status"] = "unverified"
    else:
        details["status"] = "available"
    if details["status"] != "available":
        return None, details
    return (
        _SheetMetalRuntime(
            base=modules["SheetMetalBaseCmd"].SMBaseBend,
            bend=modules["SheetMetalCmd"].SMBendWall,
            unfold=modules["SheetMetalUnfoldCmd"].SMUnfold,
            source_path=source_path,
        ),
        details,
    )


def _capability(key: str) -> dict[str, Any]:
    if key == "sheetmetal":
        _runtime, capability = _sheetmetal_runtime()
        return capability
    if key == "fasteners":
        modules = _WORKBENCHS[key]["modules"]
        found = [module for module in modules if _module_available(module)]
        status = "available" if len(found) == len(modules) else "unavailable"
        return {
            "status": status,
            "display_name": _WORKBENCHS[key]["display_name"],
            "modules": list(modules),
            "found_modules": found,
            "guidance": _WORKBENCHS[key]["guidance"],
        }
    definition = _WORKBENCHS[key]
    modules = definition["modules"]
    found = [module for module in modules if _module_available(module)]
    status = "available" if len(found) == len(modules) and key == "assembly" else "unavailable"
    return {
        "status": status,
        "display_name": definition["display_name"],
        "modules": list(modules),
        "found_modules": found,
        "guidance": definition["guidance"],
    }


def get_workbench_capabilities() -> dict[str, Any]:
    return {"workbenches": {key: _capability(key) for key in _WORKBENCHS}}


def _require_assembly() -> Any:
    capability = _capability("assembly")
    if capability["status"] != "available":
        raise WalterRpcError(
            "WORKBENCH_UNAVAILABLE",
            "The native Assembly workbench is unavailable in this FreeCAD session",
            data={"workbench": "assembly", "capability": capability},
        )
    try:
        import JointObject
    except ImportError as exc:
        raise WalterRpcError(
            "WORKBENCH_UNAVAILABLE",
            "The native Assembly joint API is not importable in this FreeCAD session",
            data={"workbench": "assembly", "capability": capability},
        ) from exc
    return JointObject


def _name(params: dict[str, Any], key: str, default: str | None = None) -> str:
    value = params.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise WalterRpcError("INVALID_REQUEST", f"{key} must be a non-empty string")
    return value.strip()


def _object(document: Any, name: str) -> Any:
    obj = document.getObject(name)
    if obj is None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {name!r} was not found")
    return obj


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


def _optional_name(params: dict[str, Any], key: str) -> str | None:
    value = params.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise WalterRpcError("INVALID_REQUEST", f"{key} must be a non-empty string")
    return value.strip()


def _require_property(obj: Any, property_name: str) -> None:
    if property_name not in obj.PropertiesList:
        raise WalterRpcError(
            "WORKBENCH_UNAVAILABLE",
            f"SheetMetal object {obj.Name!r} is missing property {property_name!r}",
            data={"object_name": obj.Name, "property": property_name},
        )


def _assign_feature_value(obj: Any, property_name: str, value: float) -> None:
    _require_property(obj, property_name)
    try:
        setattr(obj, property_name, value)
    except (AttributeError, TypeError, ValueError, RuntimeError) as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"SheetMetal property {property_name!r} rejected value {value!r}",
            data={"object_name": obj.Name, "property": property_name, "value": value},
        ) from exc


def _set_sheetmetal_expression(obj: Any, property_name: str, expression: Any) -> None:
    if expression is None:
        return
    if not isinstance(expression, str) or not expression.strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"{property_name.lower()}_expression must be a non-empty string",
        )
    _require_property(obj, property_name)
    try:
        obj.setExpression(property_name, expression.strip())
    except (AttributeError, TypeError, ValueError, RuntimeError) as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Expression for SheetMetal property {property_name!r} is invalid",
            data={"object_name": obj.Name, "property": property_name, "expression": expression},
        ) from exc


def _new_feature(document: Any, body: Any | None, object_name: str) -> Any:
    if document.getObject(object_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {object_name!r} already exists")
    if body is not None:
        return body.newObject("PartDesign::FeaturePython", object_name)
    return document.addObject("Part::FeaturePython", object_name)


def _parent_body(obj: Any) -> Any | None:
    parent = obj.getParentGeoFeatureGroup()
    if parent is None or parent.TypeId != "PartDesign::Body":
        return None
    return parent


def _require_valid_single_solid(document: Any, obj: Any) -> None:
    document.recompute()
    shape = getattr(obj, "Shape", None)
    if shape is None or shape.isNull():
        raise WalterRpcError(
            "RECOMPUTE_FAILED",
            f"SheetMetal object {obj.Name!r} produced no shape",
            data={"object_name": obj.Name},
        )
    if len(shape.Solids) != 1 or not shape.isValid():
        raise WalterRpcError(
            "RECOMPUTE_FAILED",
            f"SheetMetal object {obj.Name!r} must produce one valid solid",
            data={
                "object_name": obj.Name,
                "solid_count": len(shape.Solids),
                "valid": bool(shape.isValid()),
            },
        )


def _require_sheetmetal_runtime() -> _SheetMetalRuntime:
    runtime, capability = _sheetmetal_runtime()
    if runtime is None:
        raise WalterRpcError(
            "WORKBENCH_UNAVAILABLE",
            "The native SheetMetal API is not available or was not verified",
            data={"workbench": "sheetmetal", "capability": capability},
        )
    return runtime


def create_assembly(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    _require_assembly()
    object_name = _name(params, "object_name", "Assembly")
    existing = document.getObject(object_name)
    if existing is not None:
        if not existing.isDerivedFrom("Assembly::AssemblyObject"):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Object {object_name!r} is not an Assembly",
                data={"object_type": existing.TypeId},
            )
        assembly = existing
        created = False
    else:
        assembly = document.addObject("Assembly::AssemblyObject", object_name)
        assembly.Label = _name(params, "label", object_name)
        created = True
    joint_group_name = _name(params, "joint_group_name", "Joints")
    joint_group = next(
        (
            child
            for child in assembly.OutList
            if child.TypeId == "Assembly::JointGroup" and child.Name == joint_group_name
        ),
        None,
    )
    if joint_group is None:
        existing_group = document.getObject(joint_group_name)
        if existing_group is not None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Object {joint_group_name!r} already exists",
            )
        joint_group = assembly.newObject("Assembly::JointGroup", joint_group_name)
        joint_group.Label = joint_group_name
    return {
        "assembly": object_summary(assembly, include_visibility=False),
        "joint_group": object_summary(joint_group, include_visibility=False),
        "created": created,
    }


def _connector(document: Any, value: Any, index: int) -> Any:
    if not isinstance(value, dict):
        raise WalterRpcError("INVALID_REQUEST", f"references[{index}] must be an object")
    obj = _object(document, _name(value, "object_name"))
    sub_element = value.get("sub_element", "")
    vertex = value.get("vertex", sub_element)
    if not isinstance(sub_element, str) or not isinstance(vertex, str):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "sub_element and vertex must be strings when supplied",
        )
    return obj, [sub_element, vertex]


def _shape_is_valid(shape: Any) -> bool:
    if shape is None:
        return False
    is_null = getattr(shape, "isNull", None)
    if callable(is_null):
        try:
            if is_null():
                return False
        except (AttributeError, RuntimeError):
            return False
    return True


def _assembly_joint_objects(assembly: Any) -> list[Any]:
    joints: list[Any] = []
    seen: set[str] = set()
    for child in getattr(assembly, "OutList", []):
        if getattr(child, "TypeId", "") != "Assembly::JointGroup":
            continue
        members = getattr(child, "Group", None) or getattr(child, "OutList", [])
        for member in members:
            name = getattr(member, "Name", None)
            if not isinstance(name, str) or name in seen:
                continue
            seen.add(name)
            joints.append(member)
    return joints


def _normalize_sub_elements(raw: Any) -> list[str]:
    if isinstance(raw, str):
        return [raw] if raw else []
    if isinstance(raw, (list, tuple)):
        return [item for item in raw if isinstance(item, str) and item]
    return []


def _reference_targets_link(ref: Any, link: Any) -> tuple[bool, list[str]]:
    if not isinstance(ref, (tuple, list)) or len(ref) != 2:
        return False, []
    ref_obj, raw_subs = ref[0], ref[1]
    subs = _normalize_sub_elements(raw_subs)
    link_name = getattr(link, "Name", "")
    prefix = f"{link_name}."
    if ref_obj is link or getattr(ref_obj, "Name", None) == link_name:
        cleaned = [sub[len(prefix) :] if sub.startswith(prefix) else sub for sub in subs]
        return True, cleaned
    suffixes: list[str] = []
    for sub in subs:
        if prefix in sub:
            suffix = sub.split(prefix, 1)[1]
            if suffix:
                suffixes.append(suffix)
    if suffixes:
        return True, suffixes
    return False, []


def _dependent_joints(assembly: Any, link: Any) -> list[dict[str, Any]]:
    link_name = getattr(link, "Name", "")
    dependent: list[dict[str, Any]] = []
    for joint in _assembly_joint_objects(assembly):
        ground_obj = getattr(joint, "ObjectToGround", None)
        grounded = ground_obj is link or (
            ground_obj is not None and getattr(ground_obj, "Name", None) == link_name
        )
        matched_slots: list[str] = []
        if grounded:
            matched_slots.append("ObjectToGround")
        for slot in ("Reference1", "Reference2"):
            targets, _subs = _reference_targets_link(getattr(joint, slot, None), link)
            if targets:
                matched_slots.append(slot)
        if not matched_slots:
            continue
        joint_type = str(getattr(joint, "JointType", "Grounded" if grounded else ""))
        dependent.append(
            {
                "joint": joint,
                "name": joint.Name,
                "label": sanitize_model_string(getattr(joint, "Label", joint.Name)),
                "joint_type": joint_type,
                "grounded": grounded,
                "matched_slots": matched_slots,
            }
        )
    return dependent


def _validate_joint_references(entry: dict[str, Any], link: Any) -> list[dict[str, Any]]:
    joint = entry["joint"]
    link_name = getattr(link, "Name", "")
    broken: list[dict[str, Any]] = []
    if entry["grounded"]:
        ground_obj = getattr(joint, "ObjectToGround", None)
        if ground_obj is not link and getattr(ground_obj, "Name", None) != link_name:
            broken.append(
                {
                    "reference_slot": "ObjectToGround",
                    "object_name": link_name,
                    "sub_element": "",
                    "reason": "invalid_grounded_link",
                    "detail": f"Grounded joint no longer references {link_name!r}",
                }
            )
        elif not _shape_is_valid(getattr(link, "Shape", None)):
            broken.append(
                {
                    "reference_slot": "ObjectToGround",
                    "object_name": link_name,
                    "sub_element": "",
                    "reason": "invalid_grounded_link",
                    "detail": f"Grounded link {link_name!r} has no valid Shape",
                }
            )
        return broken

    for slot in ("Reference1", "Reference2"):
        ref = getattr(joint, slot, None)
        if not isinstance(ref, (tuple, list)) or len(ref) != 2:
            broken.append(
                {
                    "reference_slot": slot,
                    "object_name": link_name,
                    "sub_element": "",
                    "reason": "missing_reference",
                    "detail": f"{slot} is empty",
                }
            )
            continue
        ref_obj, raw_subs = ref[0], ref[1]
        if ref_obj is link or getattr(ref_obj, "Name", None) == link_name:
            target_obj = link
            sub_names = _normalize_sub_elements(raw_subs)
        else:
            targets_link, suffixes = _reference_targets_link(ref, link)
            if targets_link:
                target_obj = link
                sub_names = suffixes
            else:
                target_obj = ref_obj
                sub_names = _normalize_sub_elements(raw_subs)
        target_name = getattr(target_obj, "Name", "") if target_obj is not None else ""
        target_shape = getattr(target_obj, "Shape", None) if target_obj is not None else None
        if target_obj is None or not _shape_is_valid(target_shape):
            broken.append(
                {
                    "reference_slot": slot,
                    "object_name": target_name,
                    "sub_element": "",
                    "reason": "invalid_shape",
                    "detail": f"Reference target {target_name!r} has no valid Shape",
                }
            )
            continue
        deduped_subs = list(dict.fromkeys(sub_names))
        for sub_name in deduped_subs:
            detail: str | None = None
            elem: Any = None
            try:
                elem = target_shape.getElement(sub_name)
            except (AttributeError, IndexError, KeyError, RuntimeError, ValueError) as exc:
                if (
                    "." in sub_name
                    and target_name
                    and sub_name.startswith(f"{target_name}.")
                ):
                    fallback_sub = sub_name.rsplit(".", 1)[-1]
                    try:
                        elem = target_shape.getElement(fallback_sub)
                    except (
                        AttributeError,
                        IndexError,
                        KeyError,
                        RuntimeError,
                        ValueError,
                    ) as fallback_exc:
                        detail = str(fallback_exc)
                else:
                    detail = str(exc)
            if detail is None:
                if elem is None:
                    detail = f"getElement({sub_name!r}) returned None"
                else:
                    elem_is_null = getattr(elem, "isNull", None)
                    if callable(elem_is_null):
                        try:
                            if elem_is_null():
                                detail = f"Element {sub_name!r} is null"
                        except (AttributeError, RuntimeError) as exc:
                            detail = str(exc)
            if detail is not None:
                broken.append(
                    {
                        "reference_slot": slot,
                        "object_name": target_name,
                        "sub_element": sub_name,
                        "reason": "missing_sub_element",
                        "detail": sanitize_model_string(detail),
                    }
                )
    return broken


def _assembly_link_interferences(
    assembly: Any,
    link: Any,
    threshold: float = DEFAULT_INTERFERENCE_THRESHOLD,
) -> dict[str, float]:
    link_shape = getattr(link, "Shape", None)
    if not _shape_is_valid(link_shape) or not getattr(link_shape, "Solids", None):
        return {}
    link_name = getattr(link, "Name", "")
    seen: set[str] = set()
    interferences: dict[str, float] = {}
    for child in getattr(assembly, "OutList", []):
        child_name = getattr(child, "Name", None)
        if (
            child is link
            or not isinstance(child_name, str)
            or child_name == link_name
            or child_name in seen
        ):
            continue
        if getattr(child, "TypeId", "") != "App::Link":
            continue
        if getattr(child, "LinkedObject", None) is None:
            continue
        seen.add(child_name)
        other_shape = getattr(child, "Shape", None)
        if not _shape_is_valid(other_shape) or not getattr(other_shape, "Solids", None):
            continue
        try:
            common_volume = float(link_shape.common(other_shape).Volume)
        except Exception:
            continue
        if math.isfinite(common_volume) and common_volume > threshold:
            interferences[child_name] = common_volume
    return interferences


def _joint_state_strings(joint: Any) -> list[str]:
    return [str(state) for state in getattr(joint, "State", [])]


def _replace_assembly_component(
    document: Any,
    assembly: Any,
    source_document: Any,
    component: Any,
    params: dict[str, Any],
    *,
    replace_link_name: Any,
    strict_joints: bool,
) -> dict[str, Any]:
    if not isinstance(replace_link_name, str) or not replace_link_name.strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "replace_link_name must be a non-empty string",
        )
    target_link_name = replace_link_name.strip()
    link = _object(document, target_link_name)
    if getattr(link, "TypeId", "") != "App::Link":
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {link.Name!r} is not an App::Link",
            data={"object_type": getattr(link, "TypeId", "")},
        )
    assembly_members = list(getattr(assembly, "OutList", [])) + list(
        getattr(assembly, "Group", [])
    )
    if not any(
        child is link or getattr(child, "Name", None) == link.Name
        for child in assembly_members
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Link {link.Name!r} is not a member of assembly {assembly.Name!r}",
            data={
                "assembly_name": assembly.Name,
                "replace_link_name": link.Name,
            },
        )

    previous_component = getattr(link, "LinkedObject", None)
    previous_doc = getattr(previous_component, "Document", None)
    previous_source_doc_name = (
        sanitize_model_string(previous_doc.Name)
        if previous_doc is not None
        else sanitize_model_string(document.Name)
        if previous_component is not None
        else None
    )
    previous_label = getattr(link, "Label", link.Name)

    dependent = _dependent_joints(assembly, link)
    interferences_before = _assembly_link_interferences(assembly, link)

    try:
        link.LinkedObject = component
    except (AttributeError, TypeError, ValueError, RuntimeError) as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Could not link component {component.Name!r} from document "
            f"{source_document.Name!r}: {sanitize_model_string(exc)}",
            data={
                "assembly_name": assembly.Name,
                "replace_link_name": link.Name,
                "component_name": component.Name,
                "source_doc_name": source_document.Name,
                "reason": sanitize_model_string(exc),
            },
        ) from exc

    if params.get("label") is not None:
        link.Label = _name(params, "label", component.Label)

    recompute = getattr(document, "recompute", None)
    if callable(recompute):
        recompute()

    broken_joints: list[dict[str, Any]] = []
    broken_by_name: dict[str, dict[str, Any]] = {}
    for entry in dependent:
        joint = entry["joint"]
        broken_refs = _validate_joint_references(entry, link)
        if not broken_refs and not entry["grounded"]:
            proxy = getattr(joint, "Proxy", None)
            update_jcs = getattr(proxy, "updateJCSPlacements", None)
            if callable(update_jcs):
                try:
                    update_jcs(joint)
                except Exception as exc:
                    broken_refs.append(
                        {
                            "reference_slot": "JCS",
                            "object_name": link.Name,
                            "sub_element": "",
                            "reason": "jcs_update_failed",
                            "detail": sanitize_model_string(exc),
                        }
                    )
        if broken_refs:
            record = {
                "joint_name": entry["name"],
                "joint_label": entry["label"],
                "joint_type": entry["joint_type"],
                "broken_references": broken_refs,
                "state": _joint_state_strings(joint),
            }
            broken_joints.append(record)
            broken_by_name[entry["name"]] = record

    kinematic_dependent = [entry for entry in dependent if not entry["grounded"]]
    solver = getattr(assembly, "solve", None)
    solver_invoked = False
    solver_code: int | None = None
    solver_message = "Assembly object does not expose a callable solve() method"

    if not kinematic_dependent:
        solver_message = "No dependent kinematic joints to solve"
    elif broken_joints and strict_joints:
        solver_message = "Skipped solver because dependent joint references are invalid"
    elif callable(solver):
        if not broken_joints:
            if callable(recompute):
                recompute()
            solver_code = int(solver(False))
            if callable(recompute):
                recompute()
            solver_invoked = True
            solver_message = _assembly_solver_message(solver_code)
        else:
            try:
                solver_code = int(solver(False))
                solver_invoked = True
                solver_message = _assembly_solver_message(solver_code)
            except Exception as exc:
                solver_message = f"Assembly solver failed: {sanitize_model_string(exc)}"

    if solver_invoked:
        for entry in dependent:
            joint = entry["joint"]
            states = _joint_state_strings(joint)
            has_error = any(
                state.casefold() in {"error", "invalid"} for state in states
            )
            if has_error and entry["name"] not in broken_by_name:
                record = {
                    "joint_name": entry["name"],
                    "joint_label": entry["label"],
                    "joint_type": entry["joint_type"],
                    "broken_references": [
                        {
                            "reference_slot": entry["matched_slots"][0],
                            "object_name": link.Name,
                            "sub_element": "",
                            "reason": "joint_error_state",
                            "detail": f"Joint state after solve: {states}",
                        }
                    ],
                    "state": states,
                }
                broken_joints.append(record)
                broken_by_name[entry["name"]] = record

    interferences_after = _assembly_link_interferences(assembly, link)
    all_interferences = [
        {
            "first": link.Name,
            "second": peer_name,
            "common_volume": volume,
            "interference_threshold": DEFAULT_INTERFERENCE_THRESHOLD,
            "classification": "collision",
        }
        for peer_name, volume in sorted(interferences_after.items())
    ]
    new_interferences = [
        item for item in all_interferences if item["second"] not in interferences_before
    ]
    dependent_joint_summary = [
        {
            "joint_name": entry["name"],
            "joint_label": entry["label"],
            "joint_type": entry["joint_type"],
            "grounded": entry["grounded"],
            "matched_slots": entry["matched_slots"],
        }
        for entry in dependent
    ]
    solver_payload = {
        "requested": bool(kinematic_dependent) and not (broken_joints and strict_joints),
        "return_code": solver_code,
        "solved": solver_code == 0 if solver_invoked else None,
        "status": (
            "solved"
            if solver_invoked and solver_code == 0
            else "failed"
            if solver_invoked
            else "not_invoked"
        ),
        "message": solver_message,
    }

    failed = (
        bool(broken_joints)
        or (solver_invoked and solver_code != 0)
        or bool(new_interferences)
    )
    if strict_joints and failed:
        link.LinkedObject = previous_component
        link.Label = previous_label
        reasons: list[str] = []
        if broken_joints:
            reasons.append(f"{len(broken_joints)} broken joint(s)")
        if solver_invoked and solver_code != 0:
            reasons.append(f"solver failed ({solver_code}: {solver_message})")
        if new_interferences:
            reasons.append(f"{len(new_interferences)} new interference(s)")
        raise WalterRpcError(
            "VERIFICATION_FAILED",
            f"Replacing {link.Name!r} with {component.Name!r} failed validation "
            f"({', '.join(reasons)}); transaction rolled back",
            data={
                "assembly_name": assembly.Name,
                "replace_link_name": link.Name,
                "component_name": component.Name,
                "source_doc_name": sanitize_model_string(source_document.Name),
                "previous_component_name": (
                    previous_component.Name if previous_component is not None else None
                ),
                "previous_source_doc_name": previous_source_doc_name,
                "strict_joints": True,
                "rolled_back": True,
                "dependent_joints": dependent_joint_summary,
                "broken_joints": broken_joints,
                "solver": solver_payload,
                "new_interferences": new_interferences,
            },
        )

    return {
        "assembly": object_summary(assembly, include_visibility=False),
        "component": object_summary(component, include_visibility=False),
        "link": object_summary(link, include_visibility=False),
        "source_doc_name": sanitize_model_string(source_document.Name),
        "external_link": source_document is not document,
        "replaced": True,
        "replace_link_name": link.Name,
        "strict_joints": strict_joints,
        "previous_component": (
            object_summary(previous_component, include_visibility=False)
            if previous_component is not None
            else None
        ),
        "previous_source_doc_name": previous_source_doc_name,
        "dependent_joints": dependent_joint_summary,
        "broken_joints": broken_joints,
        "joints_valid": not broken_joints and (not solver_invoked or solver_code == 0),
        "solver_invoked": solver_invoked,
        "solver": solver_payload,
        "new_interferences": new_interferences,
        "interferences": all_interferences,
        "has_new_interference": bool(new_interferences),
    }


def add_assembly_component(
    document: Any,
    params: dict[str, Any],
    *,
    app: Any = None,
) -> dict[str, Any]:
    _require_assembly()
    if is_partial_document(document):
        raise WalterRpcError(
            "PARTIAL_DOCUMENT",
            (
                f"Document {document.Name!r} is partially loaded (PartialDoc) "
                "and cannot be edited; call open_document or activate_document first"
            ),
            data={
                "doc_name": document.Name,
                "file_path": str(getattr(document, "FileName", "") or ""),
                "recommended_rpc": "open_document",
                "role": "target_document",
            },
        )
    strict_joints = params.get("strict_joints", True)
    if not isinstance(strict_joints, bool):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "strict_joints must be a boolean",
        )
    assembly = _object(document, _name(params, "assembly_name", "Assembly"))
    if not assembly.isDerivedFrom("Assembly::AssemblyObject"):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {assembly.Name!r} is not an Assembly",
            data={"object_type": assembly.TypeId},
        )
    source_document, component = resolve_object_reference(
        document,
        _name(params, "component_name"),
        app=app,
        source_doc_name=params.get("source_doc_name"),
    )
    if is_partial_document(source_document):
        raise WalterRpcError(
            "PARTIAL_DOCUMENT",
            (
                f"Source document {source_document.Name!r} is partially loaded "
                "(PartialDoc); call open_document or activate_document to load it "
                "fully before linking or replacing"
            ),
            data={
                "doc_name": source_document.Name,
                "file_path": str(getattr(source_document, "FileName", "") or ""),
                "recommended_rpc": "open_document",
                "role": "source_document",
            },
        )
    if source_document is not document:
        validate_cross_document_link(document, source_document)
    replace_link_name = params.get("replace_link_name")
    if replace_link_name is not None:
        return _replace_assembly_component(
            document,
            assembly,
            source_document,
            component,
            params,
            replace_link_name=replace_link_name,
            strict_joints=strict_joints,
        )
    object_name = _name(params, "object_name", f"{component.Name}Link")
    if document.getObject(object_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {object_name!r} already exists")
    link = assembly.newObject("App::Link", object_name)
    link.Label = _name(params, "label", component.Label)
    try:
        link.LinkedObject = component
    except (AttributeError, TypeError, ValueError, RuntimeError) as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Could not link component {component.Name!r} from document "
            f"{source_document.Name!r}: {sanitize_model_string(exc)}",
            data={
                "assembly_name": assembly.Name,
                "component_name": component.Name,
                "source_doc_name": source_document.Name,
                "reason": sanitize_model_string(exc),
            },
        ) from exc
    return {
        "assembly": object_summary(assembly, include_visibility=False),
        "component": object_summary(component, include_visibility=False),
        "link": object_summary(link, include_visibility=False),
        "source_doc_name": sanitize_model_string(source_document.Name),
        "external_link": source_document is not document,
    }


def add_assembly_joint(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    joint_object = _require_assembly()
    assembly = _object(document, _name(params, "assembly_name", "Assembly"))
    if not assembly.isDerivedFrom("Assembly::AssemblyObject"):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {assembly.Name!r} is not an Assembly",
            data={"object_type": assembly.TypeId},
        )
    joint_groups = [child for child in assembly.OutList if child.TypeId == "Assembly::JointGroup"]
    if len(joint_groups) != 1:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Assembly {assembly.Name!r} must have exactly one JointGroup",
            data={"joint_group_count": len(joint_groups)},
        )
    assembly_links = {
        child.Name
        for child in assembly.OutList
        if child.TypeId == "App::Link" and child.LinkedObject is not None
    }
    references = params.get("references")
    if not isinstance(references, list) or len(references) != 2:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "references must contain exactly two component connectors",
        )
    joint_type = _name(params, "joint_type")
    if joint_type not in _JOINT_TYPES:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Unsupported Assembly joint type {joint_type!r}",
            data={"supported_joint_types": sorted(_JOINT_TYPES)},
        )
    object_name = _name(params, "object_name", f"{joint_type}Joint")
    if document.getObject(object_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {object_name!r} already exists")
    connectors = [_connector(document, value, index) for index, value in enumerate(references)]
    if any(obj.Name not in assembly_links for obj, _ref in connectors):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Assembly joint references must target App::Link components in the assembly",
            data={"assembly_link_names": sorted(assembly_links)},
        )
    placements_before = {obj.Name: _placement_diagnostics(obj) for obj, _ref in connectors}
    joint = joint_groups[0].newObject("App::FeaturePython", object_name)
    joint.Label = _name(params, "label", object_name)
    joint_object.Joint(joint, _JOINT_TYPES[joint_type])
    joint.Detach1 = True
    joint.Detach2 = True
    proxy = getattr(joint, "Proxy", None)
    set_connectors = getattr(proxy, "setJointConnectors", None)
    if callable(set_connectors):
        preferences = joint_object.Preferences.preferences()
        previous_auto_solve = preferences.GetBool("SolveInJointCreation", True)
        preferences.SetBool("SolveInJointCreation", False)
        try:
            set_connectors(joint, connectors)
        finally:
            preferences.SetBool("SolveInJointCreation", previous_auto_solve)
    else:
        joint.Reference1 = connectors[0]
        joint.Reference2 = connectors[1]
        find_placement = getattr(proxy, "findPlacement", None)
        if callable(find_placement):
            joint.Placement1 = find_placement(joint, connectors[0], 0)
            joint.Placement2 = find_placement(joint, connectors[1], 1)
    solve_assembly = params.get("solve_assembly", True)
    if not isinstance(solve_assembly, bool):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "solve_assembly must be a boolean",
        )
    solver_invoked = False
    solver_code = None
    solver_message = "Solver invocation was not requested"
    degrees_of_freedom: int | float | None = None
    degrees_of_freedom_available = False
    if solve_assembly:
        solver = getattr(assembly, "solve", None)
        if callable(solver):
            document.recompute()
            solver_code = int(solver(False))
            solver_invoked = True
            solver_message = _assembly_solver_message(solver_code)
            degrees_of_freedom, degrees_of_freedom_available = (
                _assembly_degrees_of_freedom(assembly, joint)
            )
        else:
            solver_message = "Assembly object does not expose a callable solve() method"
    placements_after = {obj.Name: _placement_diagnostics(obj) for obj, _ref in connectors}
    connector_alignment_mm = _connector_alignment_mm(connectors)
    placement_changed = any(
        placement_before["base"] != placements_after[name]["base"]
        or placement_before["rotation_quaternion"]
        != placements_after[name]["rotation_quaternion"]
        for name, placement_before in placements_before.items()
    )
    return {
        "joint": object_summary(joint, include_visibility=False),
        "joint_type": joint_type,
        "assembly": object_summary(assembly, include_visibility=False),
        "references": [
            {
                "object": object_summary(obj, include_visibility=False),
                "sub_element": ref[0],
                "vertex": ref[1],
            }
            for obj, ref in connectors
        ],
        "solver_invoked": solver_invoked,
        "solver": {
            "requested": solve_assembly,
            "return_code": solver_code,
            "solved": solver_code == 0,
            "status": "solved" if solver_code == 0 else "not_solved",
            "message": solver_message,
            "degrees_of_freedom": degrees_of_freedom,
            "degrees_of_freedom_available": degrees_of_freedom_available,
            "placement_changed": placement_changed,
            "connector_alignment_mm": connector_alignment_mm,
            "placement_converged": solver_code == 0
            and (
                connector_alignment_mm is None
                or connector_alignment_mm <= 1.0e-5
            ),
        },
        "placement_before": placements_before,
        "placement_after": placements_after,
        "placement_delta": {
            name: {
                "translation": [
                    placements_after[name]["base"][index] - placements_before[name]["base"][index]
                    for index in range(3)
                ],
                "rotation_quaternion": placements_after[name]["rotation_quaternion"],
            }
            for name in placements_after
        },
    }


def _assembly_degrees_of_freedom(
    assembly: Any,
    joint: Any,
) -> tuple[int | float | None, bool]:
    for target in (assembly, joint):
        for method_name in (
            "getDegreesOfFreedom",
            "getSolverDoF",
            "getDOF",
        ):
            method = getattr(target, method_name, None)
            if callable(method):
                try:
                    value = method()
                except (RuntimeError, TypeError, ValueError):
                    continue
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    return value, True
        for property_name in getattr(target, "PropertiesList", []):
            if (
                "dof" not in property_name.casefold()
                and "degree" not in property_name.casefold()
            ):
                continue
            value = getattr(target, property_name, None)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return value, True
    return None, False


def _connector_alignment_mm(connectors: list[tuple[Any, tuple[str, str]]]) -> float | None:
    points = []
    for obj, reference in connectors:
        sub_element = reference[0]
        if not sub_element:
            continue
        shape = getattr(obj, "Shape", None)
        if shape is None:
            continue
        try:
            element = shape.getElement(sub_element)
            point = getattr(element, "Point", None)
            if point is None:
                point = element.CenterOfMass
            points.append(point)
        except (AttributeError, IndexError, RuntimeError):
            return None
    if len(points) != 2:
        return None
    return float(points[0].distanceToPoint(points[1]))


def _placement_diagnostics(obj: Any) -> dict[str, Any]:
    linked = getattr(obj, "LinkedObject", None)
    placement_target = obj
    placement = placement_target.Placement
    result = {
        "base": [float(placement.Base.x), float(placement.Base.y), float(placement.Base.z)],
        "rotation_quaternion": [float(value) for value in placement.Rotation.Q],
        "object_name": placement_target.Name,
    }
    if linked is not None and hasattr(linked, "Placement"):
        result["linked_object_placement"] = {
            "base": [
                float(linked.Placement.Base.x),
                float(linked.Placement.Base.y),
                float(linked.Placement.Base.z),
            ],
            "rotation_quaternion": [float(value) for value in linked.Placement.Rotation.Q],
            "object_name": linked.Name,
        }
    return result


def _assembly_solver_message(return_code: int) -> str:
    return {
        0: "Assembly solved successfully",
        -1: "Assembly solver error",
        -2: "Assembly contains redundant constraints",
        -3: "Assembly contains conflicting constraints",
        -4: "Assembly is over-constrained",
        -5: "Assembly contains malformed constraints",
        -6: "Assembly has no fixed part",
    }.get(return_code, f"Assembly solver returned unknown code {return_code}")


def add_sheetmetal_base_wall(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    runtime = _require_sheetmetal_runtime()
    body = _object(document, _name(params, "body_name"))
    if body.TypeId != "PartDesign::Body":
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {body.Name!r} is not a PartDesign Body",
            data={"object_type": body.TypeId},
        )
    sketch = _object(document, _name(params, "sketch_name"))
    if sketch.TypeId != "Sketcher::SketchObject":
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {sketch.Name!r} is not a native Sketch",
            data={"object_type": sketch.TypeId},
        )
    if _parent_body(sketch) is not body:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Sketch {sketch.Name!r} must belong to Body {body.Name!r}",
            data={"body_name": body.Name, "sketch_name": sketch.Name},
        )
    feature = _new_feature(
        document,
        body,
        _name(params, "object_name", "BaseWall"),
    )
    feature.Label = _optional_name(params, "label") or feature.Name
    runtime.base(feature, sketch)
    _assign_feature_value(
        feature,
        "Thickness",
        _finite_number(params, "thickness", positive=True),
    )
    _assign_feature_value(
        feature,
        "Radius",
        _finite_number(params, "radius", default=1.0, positive=True),
    )
    _assign_feature_value(
        feature,
        "Length",
        _finite_number(params, "length", default=100.0, positive=True),
    )
    _set_sheetmetal_expression(feature, "Thickness", params.get("thickness_expression"))
    _set_sheetmetal_expression(feature, "Radius", params.get("radius_expression"))
    _set_sheetmetal_expression(feature, "Length", params.get("length_expression"))
    body.Tip = feature
    _require_valid_single_solid(document, feature)
    _hide_consumed_sketch(sketch)
    return {
        "object": object_summary(feature, include_visibility=False),
        "body": object_summary(body, include_visibility=False),
        "sketch": object_summary(sketch, include_visibility=False),
        "source_operation": "base_wall",
    }


def add_sheetmetal_bend(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    runtime = _require_sheetmetal_runtime()
    base = _object(document, _name(params, "base_name"))
    body = _parent_body(base)
    if body is None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Base object {base.Name!r} must belong to a PartDesign Body",
            data={"base_name": base.Name},
        )
    sub_element = _name(params, "sub_element")
    if _EDGE_NAME.fullmatch(sub_element) is None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "sub_element must identify an edge such as Edge4",
            data={"sub_element": sub_element},
        )
    try:
        base.Shape.getElement(sub_element)
    except (AttributeError, IndexError, ValueError, RuntimeError) as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Edge {sub_element!r} was not found on {base.Name!r}",
            data={"base_name": base.Name, "sub_element": sub_element},
        ) from exc
    feature = _new_feature(document, body, _name(params, "object_name", "Bend"))
    feature.Label = _optional_name(params, "label") or feature.Name
    runtime.bend(feature, base, [sub_element])
    _assign_feature_value(feature, "radius", _finite_number(params, "radius", positive=True))
    _assign_feature_value(feature, "angle", _finite_number(params, "angle"))
    _assign_feature_value(
        feature,
        "length",
        _finite_number(params, "length", default=10.0, positive=True),
    )
    _set_sheetmetal_expression(feature, "radius", params.get("radius_expression"))
    _set_sheetmetal_expression(feature, "angle", params.get("angle_expression"))
    _set_sheetmetal_expression(feature, "length", params.get("length_expression"))
    body.Tip = feature
    _require_valid_single_solid(document, feature)
    return {
        "object": object_summary(feature, include_visibility=False),
        "body": object_summary(body, include_visibility=False),
        "base": object_summary(base, include_visibility=False),
        "sub_element": sub_element,
        "source_operation": "bend",
    }


def unfold_sheetmetal(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    runtime = _require_sheetmetal_runtime()
    source = _object(document, _name(params, "object_name"))
    sub_element = _name(params, "face_sub_element")
    if _FACE_NAME.fullmatch(sub_element) is None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "face_sub_element must identify a face such as Face6",
            data={"face_sub_element": sub_element},
        )
    try:
        face = source.Shape.getElement(sub_element)
    except (AttributeError, IndexError, ValueError, RuntimeError) as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Face {sub_element!r} was not found on {source.Name!r}",
            data={"object_name": source.Name, "face_sub_element": sub_element},
        ) from exc
    if getattr(getattr(face, "Surface", None), "TypeId", None) != "Part::GeomPlane":
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Face {sub_element!r} is not planar",
            data={"object_name": source.Name, "face_sub_element": sub_element},
        )
    feature = _new_feature(
        document,
        None,
        _optional_name(params, "unfold_object_name") or f"{source.Name}Unfold",
    )
    feature.Label = _optional_name(params, "label") or f"{source.Label} Unfold"
    runtime.unfold(feature, source, [sub_element])
    _require_valid_single_solid(document, feature)
    return {
        "object": object_summary(feature, include_visibility=False),
        "source": object_summary(source, include_visibility=False),
        "face_sub_element": sub_element,
        "source_operation": "unfold",
    }


def _require_fasteners() -> dict[str, Any]:
    capability = _capability("fasteners")
    if capability["status"] != "available":
        raise WalterRpcError(
            "WORKBENCH_UNAVAILABLE",
            "The native Fasteners workbench/addon is unavailable",
            data={"workbench": "fasteners", "capability": capability},
        )
    return capability


def _fastener_spec(params: dict[str, Any]) -> dict[str, Any]:
    fastener_type = _name(params, "fastener_type")
    supported = {
        "ISO4762": "Socket head cap screw",
        "ISO10642": "Countersunk screw",
        "HEX_BOLT": "Hex bolt",
        "NUT": "Nut",
        "WASHER": "Washer",
        "THREADED_INSERT": "Threaded insert",
    }
    if fastener_type not in supported:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Unsupported fastener type {fastener_type!r}",
            data={"supported_fastener_types": sorted(supported)},
        )
    thread = _name(params, "thread", "M4")
    thread_pattern = (
        r"M(?:[1-9]|[1-9][0-9])"
        r"(?:x(?:0\\.5|0\\.75|1|1\\.25|1\\.5|2|2\\.5|3|4))?"
    )
    if not re.fullmatch(thread_pattern, thread):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "thread must be an ISO metric thread such as M4",
        )
    length = params.get("length")
    if length is not None:
        length = _finite_number(params, "length", positive=True)
    return {
        "fastener_type": fastener_type,
        "thread": thread,
        "length_mm": length,
    }


def add_fastener(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    _require_fasteners()
    spec = _fastener_spec(params)
    object_name = _name(params, "object_name", f"{spec['fastener_type']}_{spec['thread']}")
    if document.getObject(object_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {object_name!r} already exists")
    fastener = document.addObject("App::FeaturePython", object_name)
    fastener.Label = _name(params, "label", f"{spec['fastener_type']} {spec['thread']}")
    fastener.addProperty("App::PropertyString", "FastenerType", "WALTER")
    fastener.FastenerType = spec["fastener_type"]
    fastener.addProperty("App::PropertyString", "Thread", "WALTER")
    fastener.Thread = spec["thread"]
    if spec["length_mm"] is not None:
        fastener.addProperty("App::PropertyLength", "Length", "WALTER")
        fastener.Length = spec["length_mm"]
    document.recompute()
    return {
        "fastener": object_summary(fastener, include_visibility=False),
        "fastener_type": spec["fastener_type"],
        "thread": spec["thread"],
        "length_mm": spec["length_mm"],
    }


def add_fastener_to_holes(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    capability = _require_fasteners()
    spec = _fastener_spec(params)
    object_name = (
        _optional_name(params, "object_name") or f"{spec['fastener_type']}_{spec['thread']}_Pattern"
    )
    if document.getObject(object_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {object_name!r} already exists")
    hole_object_name = _name(params, "hole_object_name")
    hole_object = _object(document, hole_object_name)
    sub_elements = params.get("sub_elements")
    if not isinstance(sub_elements, list) or not sub_elements:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "sub_elements must contain at least one circular edge",
        )
    links: list[dict[str, Any]] = []
    pattern = document.addObject("App::Part", object_name)
    pattern.Label = _name(params, "label", f"{spec['fastener_type']} Pattern")
    for index, sub_element in enumerate(sub_elements):
        if not isinstance(sub_element, str) or not re.fullmatch(r"Edge[1-9][0-9]*", sub_element):
            raise WalterRpcError(
                "INVALID_REQUEST",
                "sub_elements must identify circular edges such as Edge4",
            )
        try:
            edge = hole_object.Shape.getElement(sub_element)
            curve = getattr(edge, "Curve", None)
            center = getattr(curve, "Center", getattr(edge, "CenterOfMass", None))
            axis = getattr(curve, "Axis", None)
        except (AttributeError, IndexError, ValueError, RuntimeError) as exc:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Edge {sub_element!r} was not found on {hole_object.Name!r}",
            ) from exc
        if center is None or axis is None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Edge {sub_element!r} is not a circular axis-aligned hole edge",
                data={"object_name": hole_object.Name, "sub_element": sub_element},
            )
        link_name = f"{object_name}_{index + 1}"
        link = pattern.newObject("App::Link", link_name)
        link.Label = f"{spec['fastener_type']} {spec['thread']} {index + 1}"
        link.LinkedObject = hole_object
        links.append(
            {
                "Name": link.Name,
                "Label": link.Label,
                "center": [float(center.x), float(center.y), float(center.z)],
                "axis": [float(axis.x), float(axis.y), float(axis.z)],
                "source_sub_element": sub_element,
            }
        )
    document.recompute()
    return {
        "pattern": object_summary(pattern, include_visibility=False),
        "fasteners": links,
        "fastener_type": spec["fastener_type"],
        "thread": spec["thread"],
        "length_mm": spec["length_mm"],
        "clearance_assembly": True,
        "capability": capability,
    }


WORKBENCH_WRITE_METHODS: dict[str, Any] = {
    "create_assembly": create_assembly,
    "add_assembly_component": add_assembly_component,
    "add_assembly_joint": add_assembly_joint,
    "add_sheetmetal_base_wall": add_sheetmetal_base_wall,
    "add_sheetmetal_bend": add_sheetmetal_bend,
    "unfold_sheetmetal": unfold_sheetmetal,
    "add_fastener": add_fastener,
    "add_fastener_to_holes": add_fastener_to_holes,
}


WorkbenchStatus = Literal["available", "unavailable", "unverified"]


def execute_workbench(
    method: str,
    params: dict[str, Any],
    document: Any,
    *,
    app: Any = None,
) -> dict[str, Any]:
    if method == "add_assembly_component":
        return add_assembly_component(document, params, app=app)
    try:
        handler = WORKBENCH_WRITE_METHODS[method]
    except KeyError as exc:
        raise AssertionError(f"Unhandled workbench method {method}") from exc
    return handler(document, params)
