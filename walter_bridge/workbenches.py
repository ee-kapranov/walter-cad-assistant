"""Optional FreeCAD workbench capability and native Assembly operations."""

from __future__ import annotations

import importlib.util
from typing import Any, Literal

from walter_bridge.inspector import object_summary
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
        "modules": ("JointObject", "AssemblyGui"),
        "guidance": "Use a FreeCAD 1.0+ build with the Assembly workbench enabled.",
    },
    "sheetmetal": {
        "display_name": "SheetMetal",
        "modules": ("SheetMetalCmd", "SheetMetalTools"),
        "guidance": "Install and enable the SheetMetal workbench, then restart FreeCAD once.",
    },
}


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, AttributeError, ValueError):
        return False


def _capability(key: str) -> dict[str, Any]:
    definition = _WORKBENCHS[key]
    modules = definition["modules"]
    found = [module for module in modules if _module_available(module)]
    if len(found) == len(modules) and key == "assembly":
        status = "available"
    elif found and key == "sheetmetal":
        status = "unverified"
    else:
        status = "unavailable"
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
            if child.TypeId == "Assembly::JointGroup"
            and child.Name == joint_group_name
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


def add_assembly_component(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    _require_assembly()
    assembly = _object(document, _name(params, "assembly_name", "Assembly"))
    if not assembly.isDerivedFrom("Assembly::AssemblyObject"):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {assembly.Name!r} is not an Assembly",
            data={"object_type": assembly.TypeId},
        )
    component = _object(document, _name(params, "component_name"))
    object_name = _name(params, "object_name", f"{component.Name}Link")
    if document.getObject(object_name) is not None:
        raise WalterRpcError("INVALID_REQUEST", f"Object {object_name!r} already exists")
    link = assembly.newObject("App::Link", object_name)
    link.Label = _name(params, "label", component.Label)
    link.LinkedObject = component
    return {
        "assembly": object_summary(assembly, include_visibility=False),
        "component": object_summary(component, include_visibility=False),
        "link": object_summary(link, include_visibility=False),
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
    joint_groups = [
        child for child in assembly.OutList if child.TypeId == "Assembly::JointGroup"
    ]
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
    joint = joint_groups[0].newObject("App::FeaturePython", object_name)
    joint.Label = _name(params, "label", object_name)
    joint_object.Joint(joint, _JOINT_TYPES[joint_type])
    joint.Detach1 = True
    joint.Detach2 = True
    joint.Reference1 = connectors[0]
    joint.Reference2 = connectors[1]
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
        "solver_invoked": False,
    }


def _sheetmetal_unavailable(operation: str) -> None:
    capability = _capability("sheetmetal")
    raise WalterRpcError(
        "WORKBENCH_UNAVAILABLE",
        f"SheetMetal operation {operation!r} is not available in this FreeCAD session",
        data={
            "workbench": "sheetmetal",
            "operation": operation,
            "capability": capability,
        },
    )


def add_sheetmetal_base_wall(
    document: Any, params: dict[str, Any]
) -> dict[str, Any]:
    del document, params
    _sheetmetal_unavailable("base_wall")


def add_sheetmetal_bend(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    del document, params
    _sheetmetal_unavailable("bend")


def unfold_sheetmetal(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    del document, params
    _sheetmetal_unavailable("unfold")


WORKBENCH_WRITE_METHODS: dict[str, Any] = {
    "create_assembly": create_assembly,
    "add_assembly_component": add_assembly_component,
    "add_assembly_joint": add_assembly_joint,
    "add_sheetmetal_base_wall": add_sheetmetal_base_wall,
    "add_sheetmetal_bend": add_sheetmetal_bend,
    "unfold_sheetmetal": unfold_sheetmetal,
}


WorkbenchStatus = Literal["available", "unavailable", "unverified"]


def execute_workbench(
    method: str, params: dict[str, Any], document: Any
) -> dict[str, Any]:
    try:
        handler = WORKBENCH_WRITE_METHODS[method]
    except KeyError as exc:
        raise AssertionError(f"Unhandled workbench method {method}") from exc
    return handler(document, params)
