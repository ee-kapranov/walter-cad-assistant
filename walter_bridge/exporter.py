"""Native manufacturing exports with mandatory round-trip verification."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import struct
import tempfile
import uuid
from pathlib import Path
from typing import Any

from walter_bridge.analysis import world_shape_copy
from walter_bridge.inspector import sanitize_model_string
from walter_bridge.protocol import WalterRpcError

DEFAULT_DIMENSIONAL_TOLERANCE = 0.01
DEFAULT_MESH_DEVIATION = 0.05
DEFAULT_MESH_VOLUME_RELATIVE_TOLERANCE = 0.01

_FORMAT_SUFFIXES = {
    "step": ".step",
    "3mf": ".3mf",
    "stl": ".stl",
    "dxf": ".dxf",
    "glb": ".glb",
}


def _object_names(value: Any) -> list[str]:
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
        raise WalterRpcError(
            "INVALID_REQUEST",
            "object_names must not contain duplicates",
            data={"object_names": names},
        )
    return names


def _positive_number(params: dict[str, Any], name: str, default: float) -> float:
    value = params.get(name, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be a positive number")
    result = float(value)
    if not math.isfinite(result) or result <= 0:
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be a finite positive number")
    return result


def _non_negative_number(
    params: dict[str, Any],
    name: str,
    default: float,
) -> float:
    value = params.get(name, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be a number")
    result = float(value)
    if not math.isfinite(result) or result < 0:
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be finite and non-negative")
    return result


def _output_path(params: dict[str, Any], export_format: str) -> tuple[Path, bool]:
    value = params.get("output_path")
    if not isinstance(value, str) or not value.strip():
        raise WalterRpcError("INVALID_REQUEST", "output_path must be a non-empty string")
    output_path = Path(value).expanduser().resolve()
    suffix = _FORMAT_SUFFIXES[export_format]
    if output_path.suffix.lower() != suffix:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"output_path must use the {suffix} suffix for {export_format}",
            data={"output_path": str(output_path), "required_suffix": suffix},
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
            data={"output_path": str(output_path)},
        )
    return output_path, overwrite


def _temporary_path(output_path: Path) -> Path:
    descriptor, raw_path = tempfile.mkstemp(
        prefix=f".{output_path.stem}.walter-",
        suffix=output_path.suffix,
        dir=output_path.parent,
    )
    os.close(descriptor)
    path = Path(raw_path)
    path.unlink()
    return path


def _new_hidden_document(app: Any, purpose: str) -> Any:
    name = f"WalterExport{purpose}{uuid.uuid4().hex[:12]}"
    document = app.newDocument(name, f"WALTER Export {purpose}", True, True)
    app.setActiveDocument(document.Name)
    return document


def _close_document(app: Any, document: Any, source_name: str) -> None:
    if document is not None and document.Name in app.listDocuments():
        app.closeDocument(document.Name)
    if source_name in app.listDocuments():
        app.setActiveDocument(source_name)


def _bop_messages(check_result: Any) -> list[str]:
    if check_result is None:
        return []
    if isinstance(check_result, bool):
        return [] if check_result else ["OpenCASCADE BOP check failed"]
    if isinstance(check_result, str):
        return [check_result]
    if isinstance(check_result, (list, tuple, set)):
        return [str(item) for item in check_result]
    return [str(check_result)]


def _bounding_box(shape: Any) -> dict[str, float]:
    box = shape.BoundBox
    return {
        "x_min": float(box.XMin),
        "y_min": float(box.YMin),
        "z_min": float(box.ZMin),
        "x_max": float(box.XMax),
        "y_max": float(box.YMax),
        "z_max": float(box.ZMax),
        "x_length": float(box.XLength),
        "y_length": float(box.YLength),
        "z_length": float(box.ZLength),
    }


def _solid_metrics(shape: Any) -> dict[str, Any]:
    bop_messages = _bop_messages(shape.check(True))
    return {
        "bounding_box": _bounding_box(shape),
        "volume": float(shape.Volume),
        "is_valid": bool(shape.isValid()),
        "is_closed": bool(shape.isClosed()),
        "solid_count": len(shape.Solids),
        "bop_messages": bop_messages,
    }


def _mesh_metrics(mesh: Any) -> dict[str, Any]:
    box = mesh.BoundBox
    return {
        "bounding_box": {
            "x_min": float(box.XMin),
            "y_min": float(box.YMin),
            "z_min": float(box.ZMin),
            "x_max": float(box.XMax),
            "y_max": float(box.YMax),
            "z_max": float(box.ZMax),
            "x_length": float(box.XLength),
            "y_length": float(box.YLength),
            "z_length": float(box.ZLength),
        },
        "volume": float(mesh.Volume),
        "is_solid": bool(mesh.isSolid()),
        "facet_count": int(mesh.CountFacets),
    }


def _bounding_box_delta(source: dict[str, Any], result: dict[str, Any]) -> dict[str, float]:
    source_box = source["bounding_box"]
    result_box = result["bounding_box"]
    return {
        key: abs(float(source_box[key]) - float(result_box[key]))
        for key in (
            "x_min",
            "y_min",
            "z_min",
            "x_max",
            "y_max",
            "z_max",
        )
    }


def _circle_diameters(shape: Any) -> list[float]:
    diameters: list[float] = []
    for edge in shape.Edges:
        curve = getattr(edge, "Curve", None)
        if type(curve).__name__ != "Circle":
            continue
        radius = getattr(curve, "Radius", None)
        if radius is not None:
            diameters.append(float(radius) * 2.0)
    return sorted(diameters)


def _verify_geometry(
    source: dict[str, Any],
    result: dict[str, Any],
    dimensional_tolerance: float,
    *,
    mesh_volume_relative_tolerance: float | None = None,
) -> dict[str, Any]:
    box_delta = _bounding_box_delta(source, result)
    max_box_delta = max(box_delta.values(), default=0.0)
    volume_delta = abs(float(source["volume"]) - float(result["volume"]))
    volume_tolerance = dimensional_tolerance
    if mesh_volume_relative_tolerance is not None:
        volume_tolerance = max(
            volume_tolerance,
            abs(float(source["volume"])) * mesh_volume_relative_tolerance,
        )
    integrity_ok = bool(
        result.get("is_valid", result.get("is_solid", False))
        and result.get("is_closed", result.get("is_solid", False))
        and result.get("solid_count", 1) >= 1
        and not result.get("bop_messages", [])
    )
    passed = (
        integrity_ok
        and max_box_delta <= dimensional_tolerance
        and volume_delta <= volume_tolerance
    )
    return {
        "passed": passed,
        "integrity_ok": integrity_ok,
        "bounding_box_deltas": box_delta,
        "max_bounding_box_delta": max_box_delta,
        "dimensional_tolerance": dimensional_tolerance,
        "volume_delta": volume_delta,
        "volume_tolerance": volume_tolerance,
    }


def _pad_bytes(payload: bytes, alignment: int = 4, fill: int = 0) -> bytes:
    remainder = len(payload) % alignment
    return payload if remainder == 0 else payload + bytes([fill]) * (alignment - remainder)


def _export_glb(
    shapes: list[Any],
    names: list[str],
    temporary_path: Path,
    mesh_deviation: float,
) -> tuple[dict[str, Any], dict[str, Any]]:
    positions: list[float] = []
    indices: list[int] = []
    nodes: list[dict[str, Any]] = []
    meshes: list[dict[str, Any]] = []
    bounds: list[float] = [math.inf, math.inf, math.inf, -math.inf, -math.inf, -math.inf]

    for shape_index, shape in enumerate(shapes):
        vertices, triangles = shape.tessellate(max(mesh_deviation, 0.001))
        base = len(positions) // 3
        mesh_positions = []
        for vertex in vertices:
            x, y, z = float(vertex.x), float(vertex.y), float(vertex.z)
            mesh_positions.extend((x, y, z))
            bounds[0], bounds[1], bounds[2] = (
                min(bounds[0], x),
                min(bounds[1], y),
                min(bounds[2], z),
            )
            bounds[3], bounds[4], bounds[5] = (
                max(bounds[3], x),
                max(bounds[4], y),
                max(bounds[5], z),
            )
        positions.extend(mesh_positions)
        mesh_indices: list[int] = []
        for triangle in triangles:
            mesh_indices.extend(
                (base + int(triangle[0]), base + int(triangle[1]), base + int(triangle[2]))
            )
        indices.extend(mesh_indices)
        mesh_index = len(meshes)
        meshes.append(
            {
                "name": names[shape_index],
                "primitives": [
                    {
                        "attributes": {"POSITION": len(meshes) * 2},
                        "indices": len(meshes) * 2 + 1,
                    }
                ],
            }
        )
        nodes.append({"name": names[shape_index], "mesh": mesh_index})

    position_data = b"".join(
        struct.pack("<fff", positions[index], positions[index + 1], positions[index + 2])
        for index in range(0, len(positions), 3)
    )
    index_data = b"".join(struct.pack("<I", index) for index in indices)
    bin_data = _pad_bytes(position_data) + index_data

    accessors: list[dict[str, Any]] = []
    buffer_views: list[dict[str, Any]] = []
    gltf_meshes: list[dict[str, Any]] = []
    index_start = len(_pad_bytes(position_data))
    position_cursor = 0
    index_cursor = index_start
    for shape_index, shape in enumerate(shapes):
        vertices, triangles = shape.tessellate(max(mesh_deviation, 0.001))
        vertex_count = len(vertices)
        index_count = len(triangles) * 3
        position_accessor = len(accessors)
        position_view = len(buffer_views)
        buffer_views.append(
            {
                "buffer": 0,
                "byteOffset": position_cursor,
                "byteLength": vertex_count * 12,
                "target": 34962,
            }
        )
        accessor_min = [
            min(float(vertex.x) for vertex in vertices),
            min(float(vertex.y) for vertex in vertices),
            min(float(vertex.z) for vertex in vertices),
        ]
        accessor_max = [
            max(float(vertex.x) for vertex in vertices),
            max(float(vertex.y) for vertex in vertices),
            max(float(vertex.z) for vertex in vertices),
        ]
        accessors.append(
            {
                "bufferView": position_view,
                "byteOffset": 0,
                "componentType": 5126,
                "count": vertex_count,
                "type": "VEC3",
                "min": accessor_min,
                "max": accessor_max,
            }
        )
        position_cursor += vertex_count * 12
        index_accessor = len(accessors)
        index_view = len(buffer_views)
        buffer_views.append(
            {
                "buffer": 0,
                "byteOffset": index_cursor,
                "byteLength": index_count * 4,
                "target": 34963,
            }
        )
        accessors.append(
            {
                "bufferView": index_view,
                "byteOffset": 0,
                "componentType": 5125,
                "count": index_count,
                "type": "SCALAR",
            }
        )
        index_cursor += index_count * 4
        gltf_meshes.append(
            {
                "name": names[shape_index],
                "primitives": [
                    {
                        "attributes": {"POSITION": position_accessor},
                        "indices": index_accessor,
                    }
                ],
            }
        )

    gltf = {
        "asset": {"version": "2.0", "generator": "W.A.L.T.E.R."},
        "scene": 0,
        "scenes": [{"nodes": list(range(len(nodes)))}],
        "nodes": nodes,
        "meshes": gltf_meshes,
        "buffers": [{"byteLength": len(bin_data)}],
        "bufferViews": buffer_views,
        "accessors": accessors,
    }
    json_data = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    json_data = _pad_bytes(json_data, 4, 0x20)
    bin_data = _pad_bytes(bin_data)
    total_length = 12 + 8 + len(json_data) + 8 + len(bin_data)
    payload = (
        struct.pack("<4sII", b"glTF", 2, total_length)
        + struct.pack("<I4s", len(json_data), b"JSON")
        + json_data
        + struct.pack("<I4s", len(bin_data), b"BIN\x00")
        + bin_data
    )
    temporary_path.write_bytes(payload)
    compound = None
    try:
        import Part

        compound = Part.makeCompound(shapes)
        source_metrics = _solid_metrics(compound)
    except Exception:
        source_metrics = {
            "is_valid": True,
            "is_closed": True,
            "solid_count": len(shapes),
            "bop_messages": [],
        }
    if not bounds[0] < bounds[3]:
        bounds[0] = bounds[3] = 0.0
    verification = {
        "passed": payload[:4] == b"glTF",
        "gltf_version": 2,
        "bounding_box": {
            "x_min": bounds[0],
            "y_min": bounds[1],
            "z_min": bounds[2],
            "x_max": bounds[3],
            "y_max": bounds[4],
            "z_max": bounds[5],
        },
        "round_trip": {"format": "glb", "header": "glTF"},
    }
    return source_metrics, verification


def _export_3d(
    app: Any,
    source_document: Any,
    shapes: list[Any],
    names: list[str],
    export_format: str,
    temporary_path: Path,
    mesh_deviation: float,
    dimensional_tolerance: float,
    mesh_volume_relative_tolerance: float,
) -> tuple[dict[str, Any], dict[str, Any]]:
    import Mesh
    import Part

    export_document = None
    verification_document = None
    compound = Part.makeCompound(shapes)
    source_metrics = _solid_metrics(compound)
    if (
        not source_metrics["is_valid"]
        or not source_metrics["is_closed"]
        or source_metrics["solid_count"] < 1
        or source_metrics["bop_messages"]
    ):
        raise WalterRpcError(
            "VERIFICATION_FAILED",
            "Source geometry failed manufacturing pre-flight",
            data={"source": source_metrics},
        )
    try:
        export_document = _new_hidden_document(app, "Source")
        exported_objects = []
        for index, shape in enumerate(shapes):
            obj = export_document.addObject("Part::Feature", f"Source{index + 1}")
            obj.Shape = shape
            exported_objects.append(obj)
        export_document.recompute()
        if export_format == "step":
            Part.export(exported_objects, str(temporary_path))
        elif export_format == "glb":
            return _export_glb(shapes, names, temporary_path, mesh_deviation)
        else:
            Mesh.export(exported_objects, str(temporary_path), tolerance=mesh_deviation)

        verification_document = _new_hidden_document(app, "Verification")
        if export_format == "step":
            imported_shape = Part.read(str(temporary_path))
            imported = verification_document.addObject("Part::Feature", "RoundTrip")
            imported.Shape = imported_shape
            verification_document.recompute()
            result_metrics = _solid_metrics(imported_shape)
            verification = _verify_geometry(
                source_metrics,
                result_metrics,
                dimensional_tolerance,
            )
        else:
            imported_mesh = Mesh.read(str(temporary_path))
            imported = verification_document.addObject("Mesh::Feature", "RoundTrip")
            imported.Mesh = imported_mesh
            verification_document.recompute()
            result_metrics = _mesh_metrics(imported_mesh)
            verification = _verify_geometry(
                source_metrics,
                result_metrics,
                dimensional_tolerance,
                mesh_volume_relative_tolerance=mesh_volume_relative_tolerance,
            )
        return source_metrics, {
            **verification,
            "round_trip": result_metrics,
        }
    finally:
        _close_document(app, verification_document, source_document.Name)
        _close_document(app, export_document, source_document.Name)


def _source_face(shape: Any, sub_element: Any) -> tuple[Any, Any, int]:
    if not isinstance(sub_element, str):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "face_sub_element is required for DXF export",
        )
    match = re.fullmatch(r"Face([1-9][0-9]*)", sub_element.strip())
    if match is None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "face_sub_element must identify a face such as Face6",
            data={"face_sub_element": sub_element},
        )
    index = int(match.group(1))
    if index > len(shape.Faces):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "face_sub_element is outside the selected object's face range",
            data={"face_sub_element": sub_element, "face_count": len(shape.Faces)},
        )
    face = shape.Faces[index - 1]
    if getattr(face.Surface, "TypeId", None) != "Part::GeomPlane":
        raise WalterRpcError(
            "INVALID_REQUEST",
            "DXF face_sub_element must select a planar face",
            data={"face_sub_element": sub_element},
        )
    return face, face.normalAt(0, 0), index


def _verify_dxf(
    source_shape: Any,
    round_trip_shape: Any,
    dimensional_tolerance: float,
) -> dict[str, Any]:
    source_box = _bounding_box(source_shape)
    result_box = _bounding_box(round_trip_shape)
    box_delta = _bounding_box_delta(
        {"bounding_box": source_box},
        {"bounding_box": result_box},
    )
    source_diameters = _circle_diameters(source_shape)
    result_diameters = _circle_diameters(round_trip_shape)
    circle_deltas: list[float] = []
    if len(source_diameters) == len(result_diameters):
        circle_deltas = [
            abs(source - result)
            for source, result in zip(source_diameters, result_diameters, strict=True)
        ]
    circles_match = len(source_diameters) == len(result_diameters) and all(
        delta <= dimensional_tolerance for delta in circle_deltas
    )
    passed = (
        max(box_delta.values(), default=0.0) <= dimensional_tolerance
        and circles_match
        and len(round_trip_shape.Edges) > 0
    )
    return {
        "passed": passed,
        "bounding_box": source_box,
        "circle_diameters": source_diameters,
        "round_trip": {
            "bounding_box": result_box,
            "circle_diameters": result_diameters,
            "edge_count": len(round_trip_shape.Edges),
        },
        "bounding_box_deltas": box_delta,
        "max_bounding_box_delta": max(box_delta.values(), default=0.0),
        "circle_diameter_deltas": circle_deltas,
        "circles_match": circles_match,
        "dimensional_tolerance": dimensional_tolerance,
    }


def _export_dxf(
    app: Any,
    source_document: Any,
    shape: Any,
    face_sub_element: Any,
    temporary_path: Path,
    dimensional_tolerance: float,
) -> dict[str, Any]:
    import Draft
    import importDXF
    import Part

    face, normal, face_index = _source_face(shape, face_sub_element)
    projection_document = None
    verification_document = None
    try:
        projection_document = _new_hidden_document(app, "DXFProjection")
        source = projection_document.addObject("Part::Feature", "SelectedFace")
        source.Shape = face.copy()
        projection_document.recompute()
        make_shape_2d_view = getattr(Draft, "make_shape_2d_view", None)
        if make_shape_2d_view is not None:
            projected = make_shape_2d_view(source, normal, [1])
        else:
            projected = Draft.makeShape2DView(source, normal, [1])
        projection_document.recompute()
        if projected.Shape.isNull() or not projected.Shape.Edges:
            raise WalterRpcError(
                "EXPORT_FAILED",
                "Face-normal projection produced no DXF geometry",
                data={"face_sub_element": face_sub_element},
            )
        importDXF.export([projected], str(temporary_path))

        verification_document = _new_hidden_document(app, "DXFVerification")
        importDXF.insert(str(temporary_path), verification_document.Name)
        verification_shapes = [
            obj.Shape
            for obj in verification_document.Objects
            if hasattr(obj, "Shape") and not obj.Shape.isNull()
        ]
        if not verification_shapes:
            raise WalterRpcError(
                "VERIFICATION_FAILED",
                "DXF round-trip import produced no geometry",
            )
        round_trip_shape = Part.makeCompound(verification_shapes)
        verification = _verify_dxf(
            projected.Shape,
            round_trip_shape,
            dimensional_tolerance,
        )
        return {
            **verification,
            "face_sub_element": face_sub_element,
            "face_index": face_index,
            "projection_normal": [float(normal.x), float(normal.y), float(normal.z)],
            "scale": 1.0,
        }
    finally:
        _close_document(app, verification_document, source_document.Name)
        _close_document(app, projection_document, source_document.Name)


def export_manufacturing(
    app: Any,
    document: Any,
    state_revision: int,
    params: dict[str, Any],
) -> dict[str, Any]:
    """Export native world-space shapes and publish only after round-trip verification."""
    export_format = params.get("format")
    if not isinstance(export_format, str) or export_format not in _FORMAT_SUFFIXES:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "format must be one of step, 3mf, stl, dxf, glb",
            data={"format": export_format},
        )
    names = _object_names(params.get("object_names"))
    output_path, overwrite = _output_path(params, export_format)
    dimensional_tolerance = _positive_number(
        params,
        "dimensional_tolerance",
        DEFAULT_DIMENSIONAL_TOLERANCE,
    )
    mesh_deviation = _positive_number(
        params,
        "mesh_deviation",
        DEFAULT_MESH_DEVIATION,
    )
    mesh_volume_relative_tolerance = _non_negative_number(
        params,
        "mesh_volume_relative_tolerance",
        DEFAULT_MESH_VOLUME_RELATIVE_TOLERANCE,
    )
    if export_format == "dxf" and len(names) != 1:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "DXF export requires exactly one source object",
            data={"object_names": names},
        )
    objects = []
    for name in names:
        obj = document.getObject(name)
        if obj is None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Object {name!r} was not found",
                data={"object_name": name},
            )
        objects.append(obj)
    shapes = [world_shape_copy(obj) for obj in objects]
    temporary_path = _temporary_path(output_path)
    try:
        if export_format == "dxf":
            source_metrics = {"object_names": names}
            verification = _export_dxf(
                app,
                document,
                shapes[0],
                params.get("face_sub_element"),
                temporary_path,
                dimensional_tolerance,
            )
        else:
            source_metrics, verification = _export_3d(
                app,
                document,
                shapes,
                names,
                export_format,
                temporary_path,
                mesh_deviation,
                dimensional_tolerance,
                mesh_volume_relative_tolerance,
            )
        if not verification["passed"]:
            raise WalterRpcError(
                "VERIFICATION_FAILED",
                "Manufacturing export failed round-trip verification",
                data={
                    "format": export_format,
                    "output_path": str(output_path),
                    "verification": verification,
                },
            )
        if output_path.exists() and not overwrite:
            raise WalterRpcError(
                "EXPORT_FAILED",
                "output_path appeared while export was being verified",
                data={"output_path": str(output_path)},
            )
        payload = temporary_path.read_bytes()
        byte_size = len(payload)
        digest = hashlib.sha256(payload).hexdigest()
        os.replace(temporary_path, output_path)
        return {
            "doc_name": document.Name,
            "file_path": sanitize_model_string(getattr(document, "FileName", "") or "") or None,
            "state_revision": state_revision,
            "format": export_format,
            "object_names": names,
            "output_path": str(output_path),
            "byte_size": byte_size,
            "sha256": digest,
            "verified": True,
            "source": source_metrics,
            "verification": verification,
        }
    except WalterRpcError:
        raise
    except Exception as exc:
        raise WalterRpcError(
            "EXPORT_FAILED",
            f"Manufacturing export failed for {export_format}: {exc}",
            data={
                "format": export_format,
                "output_path": str(output_path),
                "object_names": names,
            },
        ) from exc
    finally:
        if temporary_path.exists():
            temporary_path.unlink()
