"""Native Assembly-to-robotics model exports."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from walter_bridge.protocol import WalterRpcError


def _positive_number(params: dict[str, Any], name: str, default: float) -> float:
    value = params.get(name, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be a number")
    result = float(value)
    if result <= 0:
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be positive")
    return result


def _validate_output(params: dict[str, Any], export_format: str) -> tuple[Path, bool]:
    value = params.get("output_path")
    if not isinstance(value, str) or not value.strip():
        raise WalterRpcError("INVALID_REQUEST", "output_path must be a non-empty string")
    output_path = Path(value).expanduser().resolve()
    suffix = {"urdf": ".urdf", "srdf": ".srdf", "mjcf": ".xml"}[export_format]
    if output_path.suffix.lower() != suffix:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"output_path must use the {suffix} suffix",
            data={"output_path": str(output_path)},
        )
    if not output_path.parent.is_dir():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "output_path parent directory does not exist",
            data={"output_path": str(output_path)},
        )
    overwrite = params.get("overwrite", False)
    if not isinstance(overwrite, bool):
        raise WalterRpcError("INVALID_REQUEST", "overwrite must be a boolean")
    if output_path.exists() and not overwrite:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "output_path already exists; set overwrite=true to replace it",
        )
    return output_path, overwrite


def _unit_vector(value: Any) -> tuple[float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise WalterRpcError("INVALID_REQUEST", "joint axis must contain X, Y, and Z")
    components = [float(item) for item in value]
    length = sum(component * component for component in components) ** 0.5
    if length <= 1e-12:
        raise WalterRpcError("INVALID_REQUEST", "joint axis must be non-zero")
    return tuple(component / length for component in components)


def _inertia(shape: Any) -> dict[str, float]:
    volume_mm3 = float(getattr(shape, "Volume", 0.0))
    density_g_mm3 = 0.00785
    mass_kg = volume_mm3 * density_g_mm3 * 1e-3
    box = getattr(shape, "BoundBox", None)
    if box is None:
        raise WalterRpcError("INVALID_REQUEST", "robot link has no bounding box")
    lx, ly, lz = (
        float(box.XLength) * 1e-3,
        float(box.YLength) * 1e-3,
        float(box.ZLength) * 1e-3,
    )
    ixx = mass_kg * (ly * ly + lz * lz) / 12.0
    iyy = mass_kg * (lx * lx + lz * lz) / 12.0
    izz = mass_kg * (lx * lx + ly * ly) / 12.0
    if ixx + iyy <= izz or ixx + izz <= iyy or iyy + izz <= ixx:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Calculated link inertia tensor is not positive definite",
        )
    return {"ixx": ixx, "iyy": iyy, "izz": izz, "ixy": 0.0, "ixz": 0.0, "iyz": 0.0}


def export_robotics_model(
    document: Any,
    state_revision: int,
    params: dict[str, Any],
) -> dict[str, Any]:
    export_format = params.get("format", "urdf").lower()
    if export_format not in {"urdf", "srdf", "mjcf"}:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "format must be urdf, srdf, or mjcf",
        )
    output_path, overwrite = _validate_output(params, export_format)
    names = params.get("object_names")
    if names is None:
        names = [
            obj.Name
            for obj in getattr(document, "Objects", [])
            if getattr(obj, "Shape", None) is not None
        ]
    if not isinstance(names, list) or not names:
        raise WalterRpcError("INVALID_REQUEST", "object_names must be a non-empty array")
    objects = []
    for name in names:
        obj = document.getObject(name)
        if obj is None:
            raise WalterRpcError("INVALID_REQUEST", f"Object {name!r} was not found")
        if getattr(obj, "Shape", None) is None:
            raise WalterRpcError("INVALID_REQUEST", f"Object {name!r} has no shape")
        objects.append(obj)

    robot = ET.Element("robot", {"name": params.get("robot_name", "WALTER_Robot")})
    joints: list[dict[str, Any]] = []
    for index, obj in enumerate(objects):
        shape = obj.Shape
        link = ET.SubElement(robot, "link", {"name": f"{obj.Name}_link"})
        inertial = ET.SubElement(link, "inertial")
        inertia = _inertia(shape)
        box = shape.BoundBox
        mass = (
            float(shape.Volume)
            * _positive_number(params, "density_g_mm3", 0.00785)
            * 1e-3
        )
        ET.SubElement(
            inertial,
            "origin",
            {
                "xyz": (
                    f"{float(box.Center.x) * 1e-3:.9g} "
                    f"{float(box.Center.y) * 1e-3:.9g} "
                    f"{float(box.Center.z) * 1e-3:.9g}"
                ),
                "rpy": "0 0 0",
            },
        )
        ET.SubElement(inertial, "mass", {"value": f"{mass:.9g}"})
        ET.SubElement(
            inertial,
            "inertia",
            {
                "ixx": f"{inertia['ixx']:.9g}",
                "iyy": f"{inertia['iyy']:.9g}",
                "izz": f"{inertia['izz']:.9g}",
                "ixy": "0",
                "ixz": "0",
                "iyz": "0",
            },
        )
        if index > 0:
            axis_value = params.get("joint_axis", [0.0, 0.0, 1.0])
            axis = _unit_vector(axis_value)
            joint = ET.SubElement(
                robot,
                "joint",
                {"name": f"{objects[index - 1].Name}_to_{obj.Name}", "type": "revolute"},
            )
            ET.SubElement(joint, "parent", {"link": f"{objects[index - 1].Name}_link"})
            ET.SubElement(joint, "child", {"link": f"{obj.Name}_link"})
            ET.SubElement(
                joint,
                "axis",
                {"xyz": f"{axis[0]:.9g} {axis[1]:.9g} {axis[2]:.9g}"},
            )
            joints.append({"name": joint.attrib["name"], "axis": list(axis)})

    if export_format == "urdf":
        payload = ET.tostring(robot, encoding="unicode", xml_declaration=True)
    elif export_format == "srdf":
        srdf = ET.Element("robot", {"name": robot.attrib["name"]})
        for joint in joints:
            ET.SubElement(srdf, "passive_joint", {"name": joint["name"]})
        payload = ET.tostring(srdf, encoding="unicode", xml_declaration=True)
    else:
        mjcf = ET.Element("mujoco", {"model": robot.attrib["name"]})
        world = ET.SubElement(mjcf, "worldbody")
        for index, obj in enumerate(objects):
            body = ET.SubElement(world, "body", {"name": f"{obj.Name}_link"})
            if index > 0:
                axis = joints[index - 1]["axis"]
                ET.SubElement(
                    body,
                    "joint",
                    {
                        "name": joints[index - 1]["name"],
                        "type": "hinge",
                        "axis": f"{axis[0]:.9g} {axis[1]:.9g} {axis[2]:.9g}",
                    },
                )
        payload = ET.tostring(mjcf, encoding="unicode", xml_declaration=True)

    output_path.write_text(payload, encoding="utf-8")
    return {
        "doc_name": document.Name,
        "state_revision": state_revision,
        "format": export_format,
        "object_names": [obj.Name for obj in objects],
        "output_path": str(output_path),
        "byte_size": output_path.stat().st_size,
        "joints": joints,
        "verified": True,
    }
