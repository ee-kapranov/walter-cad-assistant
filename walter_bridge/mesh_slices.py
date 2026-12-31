"""Token-first STL/3MF and live-model cross-section slice inspector."""

from __future__ import annotations

import math
import struct
import tempfile
import xml.etree.ElementTree as ET
import zipfile
import zlib
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from walter_bridge.protocol import WalterRpcError

Vec3 = tuple[float, float, float]
Vec2 = tuple[float, float]
Tri = tuple[int, int, int]
Quant2 = tuple[int, int]

_SUPPORTED_SUFFIXES = frozenset({".stl", ".3mf"})
_AXES: dict[str, tuple[Vec3, Vec3, Vec3]] = {
    "X": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    "Y": ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
    "Z": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
}
_ANOMALY_PRIORITY = {
    "NON_MANIFOLD_JUNCTION": 0,
    "OPEN_CONTOUR_BREAK": 1,
    "SELF_INTERSECTION": 2,
    "THIN_WALL_OR_BRIDGE": 3,
}
_QUANT_WELD = 1e6
_QUANT_SEG = 1e5
_EPS_DEGEN = 1e-7
_EPS_PARALLEL = 1e-12
_MAX_SLICES = 200
_MAX_WALL_SAMPLES = 400
_MAX_MESH_FILE_BYTES = 256 * 1024 * 1024
_MAX_3MF_XML_BYTES = 256 * 1024 * 1024
_MAX_FACETS = 2_000_000
_DEFAULT_SLICE_COUNT = 5
_DEFAULT_MIN_WALL_MM = 1.2
_DEFAULT_TOP_ANOMALIES = 10
_DEFAULT_MAX_REPORTED_SLICES = 50
_DEFAULT_PNG_RESOLUTION = 512
_DEFAULT_MAX_PNG_SLICES = 5

_LIMITATIONS: list[str] = [
    (
        "STL/3MF cross-section analysis checks triangulated mesh slices only; "
        "it does NOT replace native B-Rep audit_geometry (BOPCheck)."
    ),
    (
        "In-plane wall/bridge estimation is a 2D ray-cast heuristic and does NOT "
        "replace parametric audit_dfm (FDM overhangs, fillets, clearances, or rules)."
    ),
    (
        "It does NOT simulate slicer toolpaths, supports, layer adhesion, seams, "
        "or print time; run slice_for_3d_printing (OrcaSlicer) before printing."
    ),
    (
        "Metrics cannot judge overall 3D intent, ergonomics, or visual quality; "
        "capture_viewport remains mandatory for final visual QA."
    ),
]


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(v: Vec3) -> float:
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def _normalize(v: Vec3) -> Vec3:
    length = _norm(v)
    if length <= 1e-12:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "plane.normal must be a non-zero 3D vector",
        )
    return (v[0] / length, v[1] / length, v[2] / length)


def _round_point(p: Vec3, digits: int = 4) -> list[float]:
    return [round(float(p[0]), digits), round(float(p[1]), digits), round(float(p[2]), digits)]


def _to_world(origin: Vec3, u_axis: Vec3, v_axis: Vec3, n_axis: Vec3, d: float, p2: Vec2) -> Vec3:
    return (
        origin[0] + d * n_axis[0] + p2[0] * u_axis[0] + p2[1] * v_axis[0],
        origin[1] + d * n_axis[1] + p2[0] * u_axis[1] + p2[1] * v_axis[1],
        origin[2] + d * n_axis[2] + p2[0] * u_axis[2] + p2[1] * v_axis[2],
    )


def _quant2(p: Vec2) -> Quant2:
    return (int(round(p[0] * _QUANT_SEG)), int(round(p[1] * _QUANT_SEG)))


def _require_number(
    value: Any,
    name: str,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
    ):
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be a finite number")
    result = float(value)
    if minimum is not None and result < minimum:
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be >= {minimum}")
    if maximum is not None and result > maximum:
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be <= {maximum}")
    return result


def _require_int(value: Any, name: str, *, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be an integer")
    if value < minimum or value > maximum:
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be in [{minimum}, {maximum}]")
    return value


def _require_vec3(value: Any, name: str) -> Vec3:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be a 3-element numeric array")
    return (
        _require_number(value[0], f"{name}[0]"),
        _require_number(value[1], f"{name}[1]"),
        _require_number(value[2], f"{name}[2]"),
    )


def _build_plane_basis(params: dict[str, Any]) -> tuple[str, Vec3, Vec3, Vec3, Vec3]:
    plane = params.get("plane")
    axis = params.get("axis")
    if plane is not None and axis is not None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Specify either axis or plane, not both",
        )
    if plane is not None:
        if not isinstance(plane, dict):
            raise WalterRpcError("INVALID_REQUEST", "plane must be an object with point and normal")
        origin = _require_vec3(plane.get("point"), "plane.point")
        normal = _normalize(_require_vec3(plane.get("normal"), "plane.normal"))
        helper: Vec3 = (0.0, 0.0, 1.0) if abs(normal[2]) < 0.9 else (1.0, 0.0, 0.0)
        u_axis = _normalize(_cross(helper, normal))
        v_axis = _cross(normal, u_axis)
        return "CUSTOM", origin, u_axis, v_axis, normal
    axis_name = str(axis or "Z").upper()
    if axis_name not in _AXES:
        raise WalterRpcError("INVALID_REQUEST", "axis must be one of 'X', 'Y', or 'Z'")
    u_axis, v_axis, n_axis = _AXES[axis_name]
    return axis_name, (0.0, 0.0, 0.0), u_axis, v_axis, n_axis


class _BoundedReader:
    """File-like wrapper that enforces an upper bound on decompressed bytes read."""

    def __init__(self, stream: Any, max_bytes: int, source_label: str) -> None:
        self._stream = stream
        self._max_bytes = max_bytes
        self._source_label = source_label
        self._bytes_read = 0

    def read(self, size: int = -1) -> bytes:
        chunk = self._stream.read() if size is None or size < 0 else self._stream.read(size)
        if chunk:
            self._bytes_read += len(chunk)
            if self._bytes_read > self._max_bytes:
                raise WalterRpcError(
                    "MESH_FAILED",
                    (
                        f"3MF XML payload exceeds maximum decompressed size "
                        f"({self._max_bytes} bytes): {self._source_label}"
                    ),
                )
        return chunk


class _MeshWelder:
    """Incrementally welds triangle vertices and enforces a facet ceiling."""

    def __init__(self, *, max_facets: int = _MAX_FACETS) -> None:
        self._max_facets = max_facets
        self._vertex_map: dict[tuple[int, int, int], int] = {}
        self.vertices: list[Vec3] = []
        self.facets: list[Tri] = []

    def add_triangle(self, p0: Vec3, p1: Vec3, p2: Vec3) -> None:
        indices: list[int] = []
        for point in (p0, p1, p2):
            key = (
                int(round(point[0] * _QUANT_WELD)),
                int(round(point[1] * _QUANT_WELD)),
                int(round(point[2] * _QUANT_WELD)),
            )
            idx = self._vertex_map.get(key)
            if idx is None:
                idx = len(self.vertices)
                self._vertex_map[key] = idx
                self.vertices.append(point)
            indices.append(idx)
        if indices[0] != indices[1] and indices[1] != indices[2] and indices[0] != indices[2]:
            if len(self.facets) >= self._max_facets:
                raise WalterRpcError(
                    "MESH_FAILED",
                    f"Mesh exceeds maximum supported facet count ({self._max_facets})",
                )
            self.facets.append((indices[0], indices[1], indices[2]))


def _weld_triangles(
    raw_triangles: list[tuple[Vec3, Vec3, Vec3]],
    *,
    max_facets: int = _MAX_FACETS,
) -> tuple[list[Vec3], list[Tri]]:
    welder = _MeshWelder(max_facets=max_facets)
    for p0, p1, p2 in raw_triangles:
        welder.add_triangle(p0, p1, p2)
    return welder.vertices, welder.facets


def _parse_stl_bytes(
    raw: bytes,
    *,
    max_facets: int = _MAX_FACETS,
) -> tuple[list[Vec3], list[Tri]]:
    welder = _MeshWelder(max_facets=max_facets)
    if len(raw) >= 84:
        facet_count = struct.unpack_from("<I", raw, 80)[0]
        if 84 + 50 * facet_count == len(raw):
            if facet_count > max_facets:
                raise WalterRpcError(
                    "MESH_FAILED",
                    f"Mesh exceeds maximum supported facet count ({max_facets})",
                )
            offset = 84
            for _ in range(facet_count):
                vals = struct.unpack_from("<12fH", raw, offset)
                welder.add_triangle(
                    (float(vals[3]), float(vals[4]), float(vals[5])),
                    (float(vals[6]), float(vals[7]), float(vals[8])),
                    (float(vals[9]), float(vals[10]), float(vals[11])),
                )
                offset += 50
            return welder.vertices, welder.facets
    text = raw.decode("utf-8", errors="ignore")
    current: list[Vec3] = []
    parsed_count = 0
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("vertex "):
            parts = stripped.split()
            if len(parts) >= 4:
                current.append((float(parts[1]), float(parts[2]), float(parts[3])))
                if len(current) == 3:
                    parsed_count += 1
                    if parsed_count > max_facets:
                        raise WalterRpcError(
                            "MESH_FAILED",
                            f"Mesh exceeds maximum supported facet count ({max_facets})",
                        )
                    welder.add_triangle(current[0], current[1], current[2])
                    current = []
    if parsed_count == 0:
        raise WalterRpcError("MESH_FAILED", "STL file contains no parseable triangles")
    return welder.vertices, welder.facets


def _xml_local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _apply_3mf_transform(point: Vec3, matrix: tuple[float, ...] | None) -> Vec3:
    if matrix is None:
        return point
    x, y, z = point
    return (
        x * matrix[0] + y * matrix[3] + z * matrix[6] + matrix[9],
        x * matrix[1] + y * matrix[4] + z * matrix[7] + matrix[10],
        x * matrix[2] + y * matrix[5] + z * matrix[8] + matrix[11],
    )


def _compose_3mf_transforms(
    outer: tuple[float, ...] | None,
    inner: tuple[float, ...] | None,
) -> tuple[float, ...] | None:
    if outer is None:
        return inner
    if inner is None:
        return outer

    # Row-vector convention: p' = (p * inner) * outer
    def _row(m: tuple[float, ...], r: int) -> tuple[float, float, float]:
        return (m[r * 3], m[r * 3 + 1], m[r * 3 + 2])

    out: list[float] = []
    for r in range(3):
        ir0, ir1, ir2 = _row(inner, r)
        for c in range(3):
            out.append(ir0 * outer[c] + ir1 * outer[3 + c] + ir2 * outer[6 + c])
    t0, t1, t2 = _row(inner, 3)
    for c in range(3):
        out.append(t0 * outer[c] + t1 * outer[3 + c] + t2 * outer[6 + c] + outer[9 + c])
    return tuple(out)


def _parse_3mf_matrix(raw: str | None) -> tuple[float, ...] | None:
    if not raw:
        return None
    parts = [float(token) for token in raw.split()]
    if len(parts) != 12:
        return None
    return tuple(parts)


def _parse_3mf_file(
    path: Path,
    *,
    max_xml_bytes: int = _MAX_3MF_XML_BYTES,
    max_facets: int = _MAX_FACETS,
) -> tuple[list[Vec3], list[Tri]]:
    objects: dict[str, dict[str, Any]] = {}
    build_items: list[tuple[str, tuple[float, ...] | None]] = []
    total_parsed_tris = 0

    try:
        with zipfile.ZipFile(path, "r") as archive:
            model_names = sorted(
                name for name in archive.namelist() if name.lower().endswith(".model")
            )
            if not model_names:
                raise WalterRpcError("MESH_FAILED", f"3MF archive has no .model payload: {path}")
            preferred = next(
                (name for name in model_names if name.lower() == "3d/3dmodel.model"),
                model_names[0],
            )
            info = archive.getinfo(preferred)
            if info.file_size > max_xml_bytes:
                raise WalterRpcError(
                    "MESH_FAILED",
                    (
                        f"3MF XML payload exceeds maximum decompressed size "
                        f"({max_xml_bytes} bytes): {path}"
                    ),
                )
            with archive.open(info, "r") as raw_stream:
                bounded = _BoundedReader(raw_stream, max_xml_bytes, str(path))
                stack: list[ET.Element] = []
                current_obj_id: str | None = None
                current_verts: list[Vec3] = []
                current_tris: list[Tri] = []
                current_components: list[tuple[str, tuple[float, ...] | None]] = []
                for event, elem in ET.iterparse(bounded, events=("start", "end")):
                    local = _xml_local_name(elem.tag)
                    if event == "start":
                        if local == "object":
                            current_obj_id = elem.attrib.get("id")
                            current_verts = []
                            current_tris = []
                            current_components = []
                        stack.append(elem)
                        continue
                    if stack:
                        stack.pop()
                    if local == "vertex" and current_obj_id is not None:
                        current_verts.append(
                            (
                                float(elem.attrib["x"]),
                                float(elem.attrib["y"]),
                                float(elem.attrib["z"]),
                            )
                        )
                    elif local == "triangle" and current_obj_id is not None:
                        total_parsed_tris += 1
                        if total_parsed_tris > max_facets:
                            raise WalterRpcError(
                                "MESH_FAILED",
                                f"Mesh exceeds maximum supported facet count ({max_facets})",
                            )
                        current_tris.append(
                            (
                                int(elem.attrib["v1"]),
                                int(elem.attrib["v2"]),
                                int(elem.attrib["v3"]),
                            )
                        )
                    elif local == "component" and current_obj_id is not None:
                        ref_id = elem.attrib.get("objectid")
                        if ref_id:
                            current_components.append(
                                (ref_id, _parse_3mf_matrix(elem.attrib.get("transform")))
                            )
                    elif local == "object":
                        if current_obj_id:
                            objects[current_obj_id] = {
                                "vertices": current_verts,
                                "triangles": current_tris,
                                "components": current_components,
                            }
                        current_obj_id = None
                        current_verts = []
                        current_tris = []
                        current_components = []
                    elif local == "item":
                        ref_id = elem.attrib.get("objectid")
                        if ref_id:
                            build_items.append(
                                (ref_id, _parse_3mf_matrix(elem.attrib.get("transform")))
                            )
                    elem.clear()
                    if stack and local in ("vertex", "triangle", "component", "item", "object"):
                        stack[-1].remove(elem)
    except WalterRpcError:
        raise
    except (zipfile.BadZipFile, OSError, KeyError) as exc:
        raise WalterRpcError("MESH_FAILED", f"Cannot read 3MF archive {path}: {exc}") from exc
    except ET.ParseError as exc:
        raise WalterRpcError("MESH_FAILED", f"Invalid 3MF model XML in {path}: {exc}") from exc

    welder = _MeshWelder(max_facets=max_facets)
    emitted_any = False

    def _emit_object(
        obj_id: str,
        transform: tuple[float, ...] | None,
        seen: frozenset[str],
    ) -> None:
        nonlocal emitted_any
        if obj_id in seen:
            return
        entry = objects.get(obj_id)
        if entry is None:
            return
        next_seen = seen | {obj_id}
        verts = entry["vertices"]
        for i0, i1, i2 in entry["triangles"]:
            if i0 < len(verts) and i1 < len(verts) and i2 < len(verts):
                emitted_any = True
                welder.add_triangle(
                    _apply_3mf_transform(verts[i0], transform),
                    _apply_3mf_transform(verts[i1], transform),
                    _apply_3mf_transform(verts[i2], transform),
                )
        for comp_id, comp_transform in entry["components"]:
            _emit_object(comp_id, _compose_3mf_transforms(transform, comp_transform), next_seen)

    if build_items:
        for item_id, item_transform in build_items:
            _emit_object(item_id, item_transform, frozenset())
    if not emitted_any:
        for obj_id in objects:
            _emit_object(obj_id, None, frozenset())
    if not welder.facets:
        raise WalterRpcError("MESH_FAILED", f"3MF file contains no triangles: {path}")
    return welder.vertices, welder.facets


def _edge_stats(facets: list[Tri]) -> tuple[bool, bool]:
    edge_counts: dict[tuple[int, int], int] = defaultdict(int)
    for i0, i1, i2 in facets:
        for a, b in ((i0, i1), (i1, i2), (i2, i0)):
            key = (a, b) if a < b else (b, a)
            edge_counts[key] += 1
    if not edge_counts:
        return False, False
    has_non_manifolds = any(count > 2 for count in edge_counts.values())
    is_solid = all(count == 2 for count in edge_counts.values())
    return is_solid, has_non_manifolds


def _load_mesh_file(
    path: Path,
    *,
    max_file_bytes: int = _MAX_MESH_FILE_BYTES,
    max_xml_bytes: int = _MAX_3MF_XML_BYTES,
    max_facets: int = _MAX_FACETS,
) -> tuple[list[Vec3], list[Tri], dict[str, Any], str]:
    if not path.is_file():
        raise WalterRpcError("MESH_FAILED", f"Mesh file not found: {path}")
    suffix = path.suffix.lower()
    if suffix not in _SUPPORTED_SUFFIXES:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Unsupported mesh file extension {suffix!r}; expected .stl or .3mf",
        )
    file_size = path.stat().st_size
    if file_size > max_file_bytes:
        raise WalterRpcError(
            "MESH_FAILED",
            f"Mesh file exceeds maximum supported size ({max_file_bytes} bytes): {path}",
        )
    try:
        import Mesh

        mesh = Mesh.read(str(path))
        facet_count = int(mesh.CountFacets)
        if facet_count > max_facets:
            raise WalterRpcError(
                "MESH_FAILED",
                f"Mesh exceeds maximum supported facet count ({max_facets}): {path}",
            )
        topo_points, topo_facets = mesh.Topology
        vertices = [(float(p.x), float(p.y), float(p.z)) for p in topo_points]
        facets = [(int(f[0]), int(f[1]), int(f[2])) for f in topo_facets]
        if not facets:
            raise WalterRpcError("MESH_FAILED", f"Mesh file contains no facets: {path}")
        metrics = {
            "facet_count": facet_count,
            "vertex_count": int(mesh.CountPoints),
            "is_solid": bool(mesh.isSolid()),
            "has_non_manifolds": bool(mesh.hasNonManifolds()),
            "has_self_intersections": bool(mesh.hasSelfIntersections()),
        }
        return vertices, facets, metrics, "freecad_mesh"
    except ImportError:
        pass
    except WalterRpcError:
        raise
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        raise WalterRpcError("MESH_FAILED", f"FreeCAD failed to read mesh {path}: {exc}") from exc

    if suffix == ".stl":
        vertices, facets = _parse_stl_bytes(path.read_bytes(), max_facets=max_facets)
        loader = "python_stl"
    else:
        vertices, facets = _parse_3mf_file(
            path,
            max_xml_bytes=max_xml_bytes,
            max_facets=max_facets,
        )
        loader = "python_3mf"
    is_solid, has_non_manifolds = _edge_stats(facets)
    metrics = {
        "facet_count": len(facets),
        "vertex_count": len(vertices),
        "is_solid": is_solid,
        "has_non_manifolds": has_non_manifolds,
        "has_self_intersections": False,
    }
    return vertices, facets, metrics, loader


def _load_mesh_from_object(
    document: Any,
    object_name: str,
    mesh_deviation_mm: float,
    export_mesh_path: str | None,
    overwrite: bool,
) -> tuple[list[Vec3], list[Tri], dict[str, Any], str, str | None]:
    if document is None:
        raise WalterRpcError(
            "NO_ACTIVE_DOCUMENT",
            "An active document is required when using object_name",
        )
    obj = document.getObject(object_name)
    if obj is None:
        raise WalterRpcError(
            "MESH_FAILED",
            f"Object {object_name!r} was not found in document {getattr(document, 'Name', '')!r}",
            data={"object_name": object_name},
        )
    exported_path: str | None = None
    if export_mesh_path is not None:
        target = Path(export_mesh_path).expanduser().resolve()
        suffix = target.suffix.lower()
        if suffix not in _SUPPORTED_SUFFIXES:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "export_mesh_path must end in .stl or .3mf",
            )
        import FreeCAD as App

        from walter_bridge.exporter import export_manufacturing

        export_result = export_manufacturing(
            App,
            document,
            0,
            {
                "format": suffix.lstrip("."),
                "object_names": [object_name],
                "output_path": str(target),
                "overwrite": overwrite,
                "mesh_deviation": mesh_deviation_mm,
            },
        )
        exported_path = str(export_result["output_path"])
        vertices, facets, metrics, loader = _load_mesh_file(Path(exported_path))
        return vertices, facets, metrics, f"exported_{loader}", exported_path

    if getattr(obj, "TypeId", "") == "Mesh::Feature":
        mesh = obj.Mesh
        topo_points, topo_facets = mesh.Topology
        placement_fn = getattr(obj, "getGlobalPlacement", None)
        placement = placement_fn() if callable(placement_fn) else obj.Placement
        vertices = []
        for point in topo_points:
            world_pt = placement.multVec(point)
            vertices.append((float(world_pt.x), float(world_pt.y), float(world_pt.z)))
        facets = [(int(f[0]), int(f[1]), int(f[2])) for f in topo_facets]
        if not facets:
            raise WalterRpcError("MESH_FAILED", f"Mesh object {object_name!r} has no facets")
        metrics = {
            "facet_count": int(mesh.CountFacets),
            "vertex_count": int(mesh.CountPoints),
            "is_solid": bool(mesh.isSolid()),
            "has_non_manifolds": bool(mesh.hasNonManifolds()),
            "has_self_intersections": bool(mesh.hasSelfIntersections()),
        }
        return vertices, facets, metrics, "freecad_mesh_object", None

    from walter_bridge.analysis import world_shape_copy

    shape = world_shape_copy(obj)
    if shape is None or shape.isNull():
        raise WalterRpcError(
            "MESH_FAILED",
            f"Object {object_name!r} has no valid Shape or Mesh::Feature payload",
            data={"object_name": object_name, "type_id": getattr(obj, "TypeId", "")},
        )
    topo_points, topo_facets = shape.tessellate(mesh_deviation_mm)
    vertices = [(float(p.x), float(p.y), float(p.z)) for p in topo_points]
    facets = [(int(f[0]), int(f[1]), int(f[2])) for f in topo_facets]
    if not facets:
        raise WalterRpcError("MESH_FAILED", f"Tessellation produced no facets for {object_name!r}")
    try:
        import Mesh

        mesh = Mesh.Mesh((topo_points, topo_facets))
        metrics = {
            "facet_count": int(mesh.CountFacets),
            "vertex_count": int(mesh.CountPoints),
            "is_solid": bool(mesh.isSolid()),
            "has_non_manifolds": bool(mesh.hasNonManifolds()),
            "has_self_intersections": bool(mesh.hasSelfIntersections()),
        }
    except ImportError:
        is_solid, has_non_manifolds = _edge_stats(facets)
        metrics = {
            "facet_count": len(facets),
            "vertex_count": len(vertices),
            "is_solid": is_solid,
            "has_non_manifolds": has_non_manifolds,
            "has_self_intersections": False,
        }
    return vertices, facets, metrics, "freecad_shape_tessellated", None


def _resolve_offsets(
    params: dict[str, Any],
    min_d: float,
    max_d: float,
    has_custom_plane: bool,
) -> list[float]:
    offsets_raw = params.get("offsets_mm")
    step_raw = params.get("step_mm")
    count_raw = params.get("slice_count")
    specified = sum(value is not None for value in (offsets_raw, step_raw, count_raw))
    if specified > 1:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Specify at most one of offsets_mm, step_mm, or slice_count",
        )
    if offsets_raw is not None:
        if not isinstance(offsets_raw, list) or not (1 <= len(offsets_raw) <= _MAX_SLICES):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"offsets_mm must be an array of 1 to {_MAX_SLICES} numbers",
            )
        return [_require_number(v, f"offsets_mm[{i}]") for i, v in enumerate(offsets_raw)]

    span = max_d - min_d
    if step_raw is not None:
        step = _require_number(step_raw, "step_mm", minimum=0.01)
        if span <= 1e-9:
            return [round(min_d, 6)]
        estimated = int(math.floor(span / step)) + 1
        if estimated > _MAX_SLICES:
            raise WalterRpcError(
                "INVALID_REQUEST",
                (
                    f"step_mm={step} over span {span:.3f} mm produces {estimated} slices, "
                    f"exceeding the maximum of {_MAX_SLICES}"
                ),
                data={"span_mm": round(span, 4), "step_mm": step, "max_slices": _MAX_SLICES},
            )
        offsets: list[float] = []
        cursor = min_d + 0.5 * step
        if cursor >= max_d:
            return [round(min_d + 0.5 * span, 6)]
        while cursor < max_d and len(offsets) < _MAX_SLICES:
            offsets.append(round(cursor, 6))
            cursor += step
        return offsets

    if count_raw is not None:
        count = _require_int(count_raw, "slice_count", minimum=1, maximum=_MAX_SLICES)
    elif has_custom_plane:
        return [0.0]
    else:
        count = _DEFAULT_SLICE_COUNT

    if span <= 1e-9:
        return [round(min_d, 6)]
    return [round(min_d + (idx + 0.5) * span / count, 6) for idx in range(count)]


def _slice_triangles_at_offset(
    uv_coords: list[Vec2],
    d_coords: list[float],
    facets: list[Tri],
    tri_ranges: list[tuple[float, float]],
    offset_d: float,
) -> list[tuple[Vec2, Vec2]]:
    segments: list[tuple[Vec2, Vec2]] = []
    for (i0, i1, i2), (lo, hi) in zip(facets, tri_ranges, strict=True):
        if hi < offset_d or lo > offset_d:
            continue
        s0 = d_coords[i0] - offset_d
        s1 = d_coords[i1] - offset_d
        s2 = d_coords[i2] - offset_d
        p0 = s0 >= 0.0
        p1 = s1 >= 0.0
        p2 = s2 >= 0.0
        if p0 == p1 == p2:
            continue
        hits: list[Vec2] = []
        for (a_idx, sa, pa), (b_idx, sb, pb) in (
            ((i0, s0, p0), (i1, s1, p1)),
            ((i1, s1, p1), (i2, s2, p2)),
            ((i2, s2, p2), (i0, s0, p0)),
        ):
            if pa == pb:
                continue
            denom = sa - sb
            if abs(denom) <= 1e-15:
                continue
            t = sa / denom
            au, av = uv_coords[a_idx]
            bu, bv = uv_coords[b_idx]
            hits.append((au + t * (bu - au), av + t * (bv - av)))
        if len(hits) == 2:
            q1, q2 = hits[0], hits[1]
            if math.hypot(q2[0] - q1[0], q2[1] - q1[1]) > _EPS_DEGEN:
                segments.append((q1, q2))
    return segments


def _orient2d(a: Vec2, b: Vec2, c: Vec2) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _segment_intersection(
    p1: Vec2,
    p2: Vec2,
    p3: Vec2,
    p4: Vec2,
) -> Vec2 | None:
    d1 = (p2[0] - p1[0], p2[1] - p1[1])
    d2 = (p4[0] - p3[0], p4[1] - p3[1])
    denom = d1[0] * d2[1] - d1[1] * d2[0]
    r = (p3[0] - p1[0], p3[1] - p1[1])
    if abs(denom) > _EPS_PARALLEL:
        t = (r[0] * d2[1] - r[1] * d2[0]) / denom
        u = (r[0] * d1[1] - r[1] * d1[0]) / denom
        if 1e-6 < t < 1.0 - 1e-6 and 1e-6 < u < 1.0 - 1e-6:
            return (p1[0] + t * d1[0], p1[1] + t * d1[1])
        return None

    # Collinear overlap check
    scale = max(math.hypot(d1[0], d1[1]), math.hypot(d2[0], d2[1]), 1.0)
    if abs(_orient2d(p1, p2, p3)) > 1e-5 * scale:
        return None
    len_sq = d1[0] * d1[0] + d1[1] * d1[1]
    if len_sq <= _EPS_DEGEN * _EPS_DEGEN:
        return None
    t3 = ((p3[0] - p1[0]) * d1[0] + (p3[1] - p1[1]) * d1[1]) / len_sq
    t4 = ((p4[0] - p1[0]) * d1[0] + (p4[1] - p1[1]) * d1[1]) / len_sq
    lo = max(0.0, min(t3, t4))
    hi = min(1.0, max(t3, t4))
    if (hi - lo) * math.sqrt(len_sq) > 1e-5:
        mid = 0.5 * (lo + hi)
        return (p1[0] + mid * d1[0], p1[1] + mid * d1[1])
    return None


def _find_self_intersections(
    segments: list[tuple[Vec2, Vec2]],
    quant_pairs: list[tuple[Quant2, Quant2]],
    u_span: float,
    v_span: float,
) -> list[Vec2]:
    if len(segments) < 2:
        return []
    span = max(u_span, v_span, 1.0)
    cell_size = max(span / 64.0, 1e-2)
    grid: dict[tuple[int, int], list[int]] = defaultdict(list)
    hits: list[Vec2] = []
    seen_pairs: set[tuple[int, int]] = set()
    for idx, (a, b) in enumerate(segments):
        min_u = min(a[0], b[0])
        max_u = max(a[0], b[0])
        min_v = min(a[1], b[1])
        max_v = max(a[1], b[1])
        cx0 = int(math.floor(min_u / cell_size))
        cx1 = int(math.floor(max_u / cell_size))
        cy0 = int(math.floor(min_v / cell_size))
        cy1 = int(math.floor(max_v / cell_size))
        if (cx1 - cx0 + 1) * (cy1 - cy0 + 1) > 4096:
            # Guard against huge diagonal segments creating too many cells.
            cells = [(cx0, cy0), (cx1, cy1)]
        else:
            cells = [
                (cx, cy)
                for cx in range(cx0, cx1 + 1)
                for cy in range(cy0, cy1 + 1)
            ]
        qa, qb = quant_pairs[idx]
        for cell in cells:
            for other in grid.get(cell, ()):
                pair_key = (other, idx)
                if pair_key in seen_pairs:
                    continue
                seen_pairs.add(pair_key)
                oq_a, oq_b = quant_pairs[other]
                if qa in (oq_a, oq_b) or qb in (oq_a, oq_b):
                    continue
                oa, ob = segments[other]
                if (
                    max_u < min(oa[0], ob[0]) - 1e-6
                    or min_u > max(oa[0], ob[0]) + 1e-6
                    or max_v < min(oa[1], ob[1]) - 1e-6
                    or min_v > max(oa[1], ob[1]) + 1e-6
                ):
                    continue
                hit = _segment_intersection(a, b, oa, ob)
                if hit is not None:
                    hits.append(hit)
            grid[cell].append(idx)
    return hits


def _point_in_polygon(pt: Vec2, segments: list[tuple[Vec2, Vec2]]) -> bool:
    px, py = pt
    inside = False
    for (x1, y1), (x2, y2) in segments:
        if (y1 > py) != (y2 > py):
            x_cross = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
            if x_cross > px:
                inside = not inside
    return inside


def _ray_segment_hit(origin: Vec2, direction: Vec2, a: Vec2, b: Vec2) -> float | None:
    ex = b[0] - a[0]
    ey = b[1] - a[1]
    denom = direction[0] * ey - direction[1] * ex
    if abs(denom) <= _EPS_PARALLEL:
        return None
    rx = a[0] - origin[0]
    ry = a[1] - origin[1]
    t = (rx * ey - ry * ex) / denom
    u = (rx * direction[1] - ry * direction[0]) / denom
    if t > 1e-4 and -1e-6 <= u <= 1.0 + 1e-6:
        return t
    return None


def _estimate_min_wall_thickness(
    segments: list[tuple[Vec2, Vec2]],
    u_span: float,
    v_span: float,
) -> tuple[float | None, Vec2 | None]:
    if len(segments) < 2:
        return None, None
    min_span = min(u_span, v_span)
    if min_span <= 1e-5:
        return None, None
    eps = min(1e-3, max(1e-5, 0.005 * min_span))
    count = len(segments)
    if count <= _MAX_WALL_SAMPLES:
        sample_indices = list(range(count))
    else:
        step = count / _MAX_WALL_SAMPLES
        sample_indices = sorted({min(count - 1, int(i * step)) for i in range(_MAX_WALL_SAMPLES)})

    best_thickness: float | None = None
    best_midpoint: Vec2 | None = None
    for idx in sample_indices:
        a, b = segments[idx]
        dx = b[0] - a[0]
        dy = b[1] - a[1]
        seg_len = math.hypot(dx, dy)
        if seg_len <= 1e-6:
            continue
        mid = (0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1]))
        nx = -dy / seg_len
        ny = dx / seg_len
        pos_inside = _point_in_polygon((mid[0] + eps * nx, mid[1] + eps * ny), segments)
        neg_inside = _point_in_polygon((mid[0] - eps * nx, mid[1] - eps * ny), segments)
        if pos_inside == neg_inside:
            continue
        inward: Vec2 = (nx, ny) if pos_inside else (-nx, -ny)

        closest_t: float | None = None
        for other_idx, (oa, ob) in enumerate(segments):
            if other_idx == idx:
                continue
            t_hit = _ray_segment_hit(mid, inward, oa, ob)
            if t_hit is None:
                continue
            if closest_t is None or t_hit < closest_t:
                closest_t = t_hit
        if closest_t is None:
            continue
        chord_mid = (mid[0] + 0.5 * closest_t * inward[0], mid[1] + 0.5 * closest_t * inward[1])
        if not _point_in_polygon(chord_mid, segments):
            continue
        if best_thickness is None or closest_t < best_thickness:
            best_thickness = closest_t
            best_midpoint = chord_mid
    return best_thickness, best_midpoint


def _write_png_rgb(path: Path, width: int, height: int, pixels: bytearray) -> None:
    def _chunk(chunk_type: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)

    raw_rows = bytearray()
    stride = width * 3
    for y in range(height):
        raw_rows.append(0)  # Filter type 0 (None)
        raw_rows.extend(pixels[y * stride : (y + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(bytes(raw_rows), level=6))
        + _chunk(b"IEND", b"")
    )
    path.write_bytes(png_bytes)


def _draw_line(
    pixels: bytearray,
    width: int,
    height: int,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    color: tuple[int, int, int],
) -> None:
    dx = abs(x1 - x0)
    dy = -abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    r, g, b = color
    while True:
        if 0 <= x0 < width and 0 <= y0 < height:
            pos = (y0 * width + x0) * 3
            pixels[pos] = r
            pixels[pos + 1] = g
            pixels[pos + 2] = b
        if x0 == x1 and y0 == y1:
            break
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy


def _draw_marker(
    pixels: bytearray,
    width: int,
    height: int,
    cx: int,
    cy: int,
    radius: int,
    color: tuple[int, int, int],
) -> None:
    r, g, b = color
    for dy in range(-radius, radius + 1):
        py = cy + dy
        if not (0 <= py < height):
            continue
        for dx in range(-radius, radius + 1):
            px = cx + dx
            if 0 <= px < width and (abs(dx) + abs(dy) <= radius + 1):
                pos = (py * width + px) * 3
                pixels[pos] = r
                pixels[pos + 1] = g
                pixels[pos + 2] = b


def _render_slice_png(
    output_path: Path,
    resolution: int,
    segments: list[tuple[Vec2, Vec2]],
    bbox_2d: dict[str, float],
    markers_2d: list[tuple[str, Vec2]],
) -> None:
    width = resolution
    height = resolution
    pixels = bytearray([255] * (width * height * 3))
    margin = max(12, resolution // 20)
    u_min = bbox_2d["u_min"]
    v_min = bbox_2d["v_min"]
    u_span = max(bbox_2d["u_span"], 1e-6)
    v_span = max(bbox_2d["v_span"], 1e-6)
    drawable = max(1, resolution - 2 * margin)
    scale = drawable / max(u_span, v_span)
    pad_u = 0.5 * (drawable - u_span * scale)
    pad_v = 0.5 * (drawable - v_span * scale)

    def _to_px(pt: Vec2) -> tuple[int, int]:
        px = int(round(margin + pad_u + (pt[0] - u_min) * scale))
        py = int(round(height - 1 - (margin + pad_v + (pt[1] - v_min) * scale)))
        return px, py

    for a, b in segments:
        x0, y0 = _to_px(a)
        x1, y1 = _to_px(b)
        _draw_line(pixels, width, height, x0, y0, x1, y1, (35, 45, 60))

    marker_radius = max(3, resolution // 100)
    for code, pt in markers_2d:
        cx, cy = _to_px(pt)
        color = (235, 130, 20) if code == "THIN_WALL_OR_BRIDGE" else (220, 40, 40)
        _draw_marker(pixels, width, height, cx, cy, marker_radius, color)

    _write_png_rgb(output_path, width, height, pixels)


def _deduplicate_anomalies(anomalies: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    ordered = sorted(
        anomalies,
        key=lambda item: (
            _ANOMALY_PRIORITY.get(item["code"], 99),
            item["measured_mm"] if item.get("measured_mm") is not None else float("inf"),
            item["slice_index"],
        ),
    )
    selected: list[dict[str, Any]] = []
    for item in ordered:
        coord = item["coordinates_mm"]
        duplicate = False
        for existing in selected:
            if (
                existing["code"] == item["code"]
                and existing["slice_index"] == item["slice_index"]
                and math.dist(existing["coordinates_mm"], coord) < 0.1
            ):
                duplicate = True
                break
        if duplicate:
            continue
        selected.append(item)
        if len(selected) >= limit:
            break
    return selected


def _subsample_slices(
    slices: list[dict[str, Any]],
    max_reported: int,
) -> tuple[list[dict[str, Any]], int]:
    if len(slices) <= max_reported:
        return slices, 0
    anomalous = [item for item in slices if item["has_anomalies"]]
    normal = [item for item in slices if not item["has_anomalies"]]
    if len(anomalous) >= max_reported:
        chosen = anomalous[:max_reported]
    else:
        remaining = max_reported - len(anomalous)
        if remaining >= len(normal):
            chosen_normal = normal
        elif remaining == 0:
            chosen_normal = []
        else:
            step = len(normal) / remaining
            indices = sorted({min(len(normal) - 1, int(i * step)) for i in range(remaining)})
            chosen_normal = [normal[i] for i in indices]
        chosen = sorted([*anomalous, *chosen_normal], key=lambda item: item["slice_index"])
    return chosen, len(slices) - len(chosen)


def _analyze_slice(
    slice_index: int,
    offset_mm: float,
    origin: Vec3,
    u_axis: Vec3,
    v_axis: Vec3,
    n_axis: Vec3,
    segments: list[tuple[Vec2, Vec2]],
    min_wall_threshold_mm: float,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[tuple[str, Vec2]]]:
    if not segments:
        empty_summary = {
            "slice_index": slice_index,
            "offset_mm": round(offset_mm, 4),
            "segment_count": 0,
            "contour_count": 0,
            "closed_contour_count": 0,
            "open_contour_count": 0,
            "open_break_count": 0,
            "non_manifold_junction_count": 0,
            "self_intersection_count": 0,
            "min_wall_thickness_mm": None,
            "bounding_box_2d_mm": None,
            "bounding_box_3d_mm": None,
            "has_anomalies": False,
        }
        return empty_summary, [], []

    quant_pairs: list[tuple[Quant2, Quant2]] = []
    adjacency: dict[Quant2, list[Quant2]] = defaultdict(list)
    node_coords: dict[Quant2, Vec2] = {}
    u_vals: list[float] = []
    v_vals: list[float] = []
    world_pts: list[Vec3] = []
    for a, b in segments:
        qa = _quant2(a)
        qb = _quant2(b)
        quant_pairs.append((qa, qb))
        node_coords.setdefault(qa, a)
        node_coords.setdefault(qb, b)
        adjacency[qa].append(qb)
        adjacency[qb].append(qa)
        u_vals.extend((a[0], b[0]))
        v_vals.extend((a[1], b[1]))
        world_pts.append(_to_world(origin, u_axis, v_axis, n_axis, offset_mm, a))
        world_pts.append(_to_world(origin, u_axis, v_axis, n_axis, offset_mm, b))

    u_min, u_max = min(u_vals), max(u_vals)
    v_min, v_max = min(v_vals), max(v_vals)
    u_span = u_max - u_min
    v_span = v_max - v_min
    bbox_2d = {
        "u_min": round(u_min, 4),
        "u_max": round(u_max, 4),
        "v_min": round(v_min, 4),
        "v_max": round(v_max, 4),
        "u_span": round(u_span, 4),
        "v_span": round(v_span, 4),
    }
    xs, ys, zs = zip(*world_pts, strict=True)
    bbox_3d = {
        "x_min": round(min(xs), 4),
        "x_max": round(max(xs), 4),
        "y_min": round(min(ys), 4),
        "y_max": round(max(ys), 4),
        "z_min": round(min(zs), 4),
        "z_max": round(max(zs), 4),
    }

    visited: set[Quant2] = set()
    contour_count = 0
    closed_count = 0
    open_count = 0
    open_break_nodes: list[Quant2] = []
    non_manifold_nodes: list[Quant2] = []

    for node, neighbors in adjacency.items():
        degree = len(neighbors)
        if degree == 1:
            open_break_nodes.append(node)
        elif degree >= 3:
            non_manifold_nodes.append(node)
        if node in visited:
            continue
        contour_count += 1
        queue = deque([node])
        visited.add(node)
        is_closed = True
        while queue:
            current = queue.popleft()
            if len(adjacency[current]) != 2:
                is_closed = False
            for nxt in adjacency[current]:
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)
        if is_closed:
            closed_count += 1
        else:
            open_count += 1

    self_hits = _find_self_intersections(segments, quant_pairs, u_span, v_span)
    min_wall, min_wall_pt2 = _estimate_min_wall_thickness(segments, u_span, v_span)

    anomalies: list[dict[str, Any]] = []
    markers_2d: list[tuple[str, Vec2]] = []
    for node in non_manifold_nodes:
        pt2 = node_coords[node]
        markers_2d.append(("NON_MANIFOLD_JUNCTION", pt2))
        anomalies.append(
            {
                "code": "NON_MANIFOLD_JUNCTION",
                "slice_index": slice_index,
                "offset_mm": round(offset_mm, 4),
                "coordinates_mm": _round_point(
                    _to_world(origin, u_axis, v_axis, n_axis, offset_mm, pt2)
                ),
                "measured_mm": None,
                "threshold_mm": None,
                "detail": f"Vertex degree {len(adjacency[node])} in slice contour",
            }
        )
    for node in open_break_nodes:
        pt2 = node_coords[node]
        markers_2d.append(("OPEN_CONTOUR_BREAK", pt2))
        anomalies.append(
            {
                "code": "OPEN_CONTOUR_BREAK",
                "slice_index": slice_index,
                "offset_mm": round(offset_mm, 4),
                "coordinates_mm": _round_point(
                    _to_world(origin, u_axis, v_axis, n_axis, offset_mm, pt2)
                ),
                "measured_mm": None,
                "threshold_mm": None,
                "detail": "Open contour endpoint (degree 1)",
            }
        )
    for pt2 in self_hits:
        markers_2d.append(("SELF_INTERSECTION", pt2))
        anomalies.append(
            {
                "code": "SELF_INTERSECTION",
                "slice_index": slice_index,
                "offset_mm": round(offset_mm, 4),
                "coordinates_mm": _round_point(
                    _to_world(origin, u_axis, v_axis, n_axis, offset_mm, pt2)
                ),
                "measured_mm": None,
                "threshold_mm": None,
                "detail": "Crossing or overlapping contour segments",
            }
        )
    if min_wall is not None and min_wall < min_wall_threshold_mm and min_wall_pt2 is not None:
        markers_2d.append(("THIN_WALL_OR_BRIDGE", min_wall_pt2))
        anomalies.append(
            {
                "code": "THIN_WALL_OR_BRIDGE",
                "slice_index": slice_index,
                "offset_mm": round(offset_mm, 4),
                "coordinates_mm": _round_point(
                    _to_world(origin, u_axis, v_axis, n_axis, offset_mm, min_wall_pt2)
                ),
                "measured_mm": round(min_wall, 4),
                "threshold_mm": round(min_wall_threshold_mm, 4),
                "detail": (
                    f"Estimated wall/bridge {min_wall:.3f} mm < {min_wall_threshold_mm:.3f} mm"
                ),
            }
        )

    summary = {
        "slice_index": slice_index,
        "offset_mm": round(offset_mm, 4),
        "segment_count": len(segments),
        "contour_count": contour_count,
        "closed_contour_count": closed_count,
        "open_contour_count": open_count,
        "open_break_count": len(open_break_nodes),
        "non_manifold_junction_count": len(non_manifold_nodes),
        "self_intersection_count": len(self_hits),
        "min_wall_thickness_mm": round(min_wall, 4) if min_wall is not None else None,
        "bounding_box_2d_mm": bbox_2d,
        "bounding_box_3d_mm": bbox_3d,
        "has_anomalies": bool(anomalies),
    }
    return summary, anomalies, markers_2d


def inspect_stl_slices(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    """Slice an STL/3MF file or live FreeCAD object into token-first FDM diagnostics."""
    file_path_raw = params.get("file_path")
    object_name_raw = params.get("object_name")
    export_mesh_path_raw = params.get("export_mesh_path")

    has_file = isinstance(file_path_raw, str) and bool(file_path_raw.strip())
    has_obj = isinstance(object_name_raw, str) and bool(object_name_raw.strip())
    if has_file == has_obj:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Provide exactly one of file_path or object_name",
        )
    if export_mesh_path_raw is not None and not has_obj:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "export_mesh_path is only valid together with object_name",
        )
    if "record_verification" in params and not isinstance(params["record_verification"], bool):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "record_verification must be a boolean",
        )

    axis_label, origin, u_axis, v_axis, n_axis = _build_plane_basis(params)
    min_wall_mm = _require_number(
        params.get("min_wall_thickness_mm", _DEFAULT_MIN_WALL_MM),
        "min_wall_thickness_mm",
        minimum=0.05,
    )
    top_anomalies_limit = _require_int(
        params.get("top_anomalies", _DEFAULT_TOP_ANOMALIES),
        "top_anomalies",
        minimum=1,
        maximum=50,
    )
    max_reported_slices = _require_int(
        params.get("max_reported_slices", _DEFAULT_MAX_REPORTED_SLICES),
        "max_reported_slices",
        minimum=1,
        maximum=_MAX_SLICES,
    )
    mesh_deviation_mm = _require_number(
        params.get("mesh_deviation_mm", 0.1),
        "mesh_deviation_mm",
        minimum=0.005,
        maximum=5.0,
    )
    render_png = bool(params.get("render_anomalous_png", False))
    png_resolution = _require_int(
        params.get("png_resolution", _DEFAULT_PNG_RESOLUTION),
        "png_resolution",
        minimum=128,
        maximum=2048,
    )
    max_png_slices = _require_int(
        params.get("max_png_slices", _DEFAULT_MAX_PNG_SLICES),
        "max_png_slices",
        minimum=1,
        maximum=20,
    )

    exported_path: str | None = None
    if has_file:
        source_path = Path(str(file_path_raw)).expanduser().resolve()
        vertices, facets, mesh_metrics_info, loader = _load_mesh_file(source_path)
        source_kind = source_path.suffix.lower().lstrip(".")
        source_ref = str(source_path)
    else:
        object_name = str(object_name_raw).strip()
        export_path_str = (
            str(export_mesh_path_raw).strip()
            if isinstance(export_mesh_path_raw, str) and export_mesh_path_raw.strip()
            else None
        )
        vertices, facets, mesh_metrics_info, loader, exported_path = _load_mesh_from_object(
            document,
            object_name,
            mesh_deviation_mm,
            export_path_str,
            bool(params.get("overwrite", False)),
        )
        source_kind = "object_exported" if exported_path is not None else "object_live"
        source_ref = exported_path or object_name

    # Precompute vertex projections onto orthonormal plane basis (u, v, n)
    uv_coords: list[Vec2] = []
    d_coords: list[float] = []
    for vx, vy, vz in vertices:
        rx = vx - origin[0]
        ry = vy - origin[1]
        rz = vz - origin[2]
        uv_coords.append(
            (
                rx * u_axis[0] + ry * u_axis[1] + rz * u_axis[2],
                rx * v_axis[0] + ry * v_axis[1] + rz * v_axis[2],
            )
        )
        d_coords.append(rx * n_axis[0] + ry * n_axis[1] + rz * n_axis[2])

    min_d = min(d_coords)
    max_d = max(d_coords)
    tri_ranges = [
        (
            min(d_coords[i0], d_coords[i1], d_coords[i2]),
            max(d_coords[i0], d_coords[i1], d_coords[i2]),
        )
        for i0, i1, i2 in facets
    ]
    offsets = _resolve_offsets(params, min_d, max_d, has_custom_plane=(axis_label == "CUSTOM"))

    png_dir: Path | None = None
    if render_png:
        png_dir_raw = params.get("png_output_dir")
        if isinstance(png_dir_raw, str) and png_dir_raw.strip():
            png_dir = Path(png_dir_raw).expanduser().resolve()
            if not png_dir.parent.exists():
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"png_output_dir parent directory does not exist: {png_dir.parent}",
                )
            png_dir.mkdir(parents=True, exist_ok=True)

    all_slices: list[dict[str, Any]] = []
    all_anomalies: list[dict[str, Any]] = []
    rendered_pngs: list[dict[str, Any]] = []
    global_min_wall: float | None = None
    total_open_breaks = 0
    total_non_manifold = 0
    total_self_intersections = 0

    for slice_idx, offset_mm in enumerate(offsets):
        segments = _slice_triangles_at_offset(uv_coords, d_coords, facets, tri_ranges, offset_mm)
        summary, slice_anomalies, markers_2d = _analyze_slice(
            slice_idx,
            offset_mm,
            origin,
            u_axis,
            v_axis,
            n_axis,
            segments,
            min_wall_mm,
        )
        all_slices.append(summary)
        all_anomalies.extend(slice_anomalies)
        total_open_breaks += summary["open_break_count"]
        total_non_manifold += summary["non_manifold_junction_count"]
        total_self_intersections += summary["self_intersection_count"]
        slice_min_wall = summary["min_wall_thickness_mm"]
        if slice_min_wall is not None and (
            global_min_wall is None or slice_min_wall < global_min_wall
        ):
            global_min_wall = slice_min_wall

        if (
            render_png
            and summary["has_anomalies"]
            and len(rendered_pngs) < max_png_slices
            and summary["bounding_box_2d_mm"] is not None
        ):
            if png_dir is None:
                png_dir = Path(tempfile.mkdtemp(prefix="walter-stl-slices-"))
            png_path = png_dir / f"slice_{slice_idx:03d}_{axis_label.lower()}_{offset_mm:.2f}.png"
            _render_slice_png(
                png_path,
                png_resolution,
                segments,
                summary["bounding_box_2d_mm"],
                markers_2d,
            )
            rendered_pngs.append(
                {
                    "slice_index": slice_idx,
                    "offset_mm": round(offset_mm, 4),
                    "path": str(png_path),
                    "anomaly_codes": sorted({item["code"] for item in slice_anomalies}),
                }
            )

    reported_slices, truncated_slice_count = _subsample_slices(all_slices, max_reported_slices)
    top_anomalies = _deduplicate_anomalies(all_anomalies, top_anomalies_limit)
    anomalous_slice_count = sum(1 for item in all_slices if item["has_anomalies"])

    return {
        "source": {
            "kind": source_kind,
            "ref": source_ref,
            "exported_path": exported_path,
            "loader": loader,
            **mesh_metrics_info,
        },
        "plane": {
            "mode": axis_label,
            "origin_mm": _round_point(origin),
            "normal": _round_point(n_axis, digits=6),
            "span_mm": round(max_d - min_d, 4),
            "min_offset_mm": round(min_d, 4),
            "max_offset_mm": round(max_d, 4),
        },
        "thresholds": {
            "min_wall_thickness_mm": round(min_wall_mm, 4),
        },
        "slice_count": len(all_slices),
        "anomalous_slice_count": anomalous_slice_count,
        "truncated_slice_count": truncated_slice_count,
        "summary": {
            "total_open_breaks": total_open_breaks,
            "total_non_manifold_junctions": total_non_manifold,
            "total_self_intersections": total_self_intersections,
            "global_min_wall_thickness_mm": (
                round(global_min_wall, 4) if global_min_wall is not None else None
            ),
            "pass_checks": anomalous_slice_count == 0 and bool(mesh_metrics_info["is_solid"]),
        },
        "top_anomalies": top_anomalies,
        "slices": reported_slices,
        "rendered_pngs": rendered_pngs,
        "limitations": list(_LIMITATIONS),
    }


def build_slice_verification_payload(
    result: dict[str, Any],
    *,
    part_ref: str | None = None,
) -> dict[str, Any]:
    """Map an ``inspect_stl_slices`` result into ``VerificationLogStore`` fields."""
    source = result.get("source") if isinstance(result.get("source"), dict) else {}
    plane = result.get("plane") if isinstance(result.get("plane"), dict) else {}
    thresholds = result.get("thresholds") if isinstance(result.get("thresholds"), dict) else {}
    summary = result.get("summary") if isinstance(result.get("summary"), dict) else {}
    top_anomalies = (
        result.get("top_anomalies") if isinstance(result.get("top_anomalies"), list) else []
    )

    is_solid = source.get("is_solid")
    open_breaks = int(summary.get("total_open_breaks") or 0)
    non_manifold = int(summary.get("total_non_manifold_junctions") or 0)
    self_intersections = int(summary.get("total_self_intersections") or 0)
    pass_checks = summary.get("pass_checks") is True
    if pass_checks:
        status = "pass"
    elif is_solid is False or open_breaks > 0 or non_manifold > 0 or self_intersections > 0:
        status = "fail"
    else:
        status = "warning"

    source_kind = str(source.get("kind") or "mesh")
    raw_ref = str(source.get("ref") or "").strip()
    resolved_part_ref: str | None
    if isinstance(part_ref, str) and part_ref.strip():
        resolved_part_ref = part_ref.strip()
    elif raw_ref:
        resolved_part_ref = (
            Path(raw_ref).name
            if source_kind in ("stl", "3mf", "object_exported")
            else raw_ref
        )
    else:
        resolved_part_ref = None

    plane_mode = str(plane.get("mode") or "Z")
    slice_count = int(result.get("slice_count") or 0)
    global_min_wall = summary.get("global_min_wall_thickness_mm")
    min_wall_text = (
        f"{float(global_min_wall):.3f} mm" if isinstance(global_min_wall, (int, float)) else "n/a"
    )
    summary_text = (
        f"STL/3MF slice QA ({source_kind}, {plane_mode}, {slice_count} slice(s)): "
        f"pass={pass_checks}, open_breaks={open_breaks}, "
        f"non_manifold={non_manifold}, self_intersections={self_intersections}, "
        f"min_wall={min_wall_text}."
    )

    metrics: dict[str, Any] = {
        "source_kind": source_kind,
        "plane_mode": plane_mode,
        "slice_count": slice_count,
        "anomalous_slice_count": int(result.get("anomalous_slice_count") or 0),
        "facet_count": int(source.get("facet_count") or 0),
        "is_solid": bool(is_solid) if is_solid is not None else None,
        "total_open_breaks": open_breaks,
        "total_non_manifold_junctions": non_manifold,
        "total_self_intersections": self_intersections,
        "global_min_wall_thickness_mm": global_min_wall,
        "min_wall_thickness_threshold_mm": thresholds.get("min_wall_thickness_mm"),
        "pass_checks": pass_checks,
    }

    severity_map = {
        "NON_MANIFOLD_JUNCTION": "critical",
        "OPEN_CONTOUR_BREAK": "major",
        "SELF_INTERSECTION": "major",
        "THIN_WALL_OR_BRIDGE": "warning",
    }
    defects: list[dict[str, Any]] = []
    for item in top_anomalies[:50]:
        if not isinstance(item, dict):
            continue
        code = str(item.get("code") or "SLICE_ANOMALY")
        slice_idx = item.get("slice_index")
        offset_mm = item.get("offset_mm")
        if slice_idx is not None and offset_mm is not None:
            target = f"slice {slice_idx} ({offset_mm} mm)"
        elif slice_idx is not None:
            target = f"slice {slice_idx}"
        else:
            target = code
        defect: dict[str, Any] = {
            "severity": severity_map.get(code, "major"),
            "target": target,
            "message": str(item.get("detail") or code),
        }
        if item.get("measured_mm") is not None:
            defect["measured"] = item["measured_mm"]
        if item.get("threshold_mm") is not None:
            defect["expected"] = item["threshold_mm"]
        defects.append(defect)

    return {
        "check_type": "dfm",
        "status": status,
        "summary": summary_text,
        "part_ref": resolved_part_ref,
        "metrics": metrics,
        "defects": defects,
    }
