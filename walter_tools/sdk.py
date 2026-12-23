"""Safety, schema, and version helpers for reusable W.A.L.T.E.R. tools."""

from __future__ import annotations

import ast
import importlib
import re
from typing import Any

from walter_bridge.protocol import WalterRpcError

_ALLOWED_IMPORT_ROOTS = {
    "__future__",
    "Assembly",
    "CAM",
    "Fasteners",
    "Draft",
    "Fem",
    "FreeCAD",
    "Mesh",
    "Part",
    "Sketcher",
    "TechDraw",
    "collections",
    "dataclasses",
    "enum",
    "functools",
    "itertools",
    "math",
    "statistics",
    "typing",
}
_ALLOWED_LOCAL_MODULES = {
    "walter_bridge.analysis",
    "walter_bridge.dfm",
    "walter_bridge.exporter",
    "walter_bridge.modeling",
    "walter_bridge.protocol",
    "walter_tools.sdk",
}
_FORBIDDEN_CALLS = {
    "__import__",
    "compile",
    "delattr",
    "eval",
    "exec",
    "getattr",
    "globals",
    "locals",
    "open",
    "setattr",
    "vars",
}
_FORBIDDEN_ATTRIBUTES = {
    "abortTransaction",
    "ActiveDocument",
    "ActiveView",
    "addDocumentObserver",
    "GuiDocument",
    "Gui",
    "SceneGraph",
    "ViewObject",
    "close",
    "commitTransaction",
    "closeDocument",
    "doCommand",
    "execute",
    "execCommand",
    "export",
    "exportBrep",
    "exportStep",
    "exportStl",
    "getDocument",
    "listDocuments",
    "load",
    "newDocument",
    "openDocument",
    "openTransaction",
    "popen",
    "quit",
    "remove",
    "removeAll",
    "removeDocumentObserver",
    "removeObject",
    "replaceObject",
    "rmtree",
    "run",
    "runCommand",
    "save",
    "saveAs",
    "saveCopy",
    "send",
    "setActiveDocument",
    "show",
    "system",
    "unlink",
}
_REQUIRED_ENTRY_KEYS = {
    "id",
    "version",
    "category",
    "description",
    "tags",
    "min_freecad_version",
    "parameters",
    "returns",
    "native_objects_created",
    "usage_count",
    "test_status",
    "module",
    "entrypoint",
}
_SOURCE_HASH = re.compile(r"^[0-9a-f]{64}$")
_CATEGORIES = {"modeling", "analysis", "dfm", "export", "inspection"}
_SCHEMA_TYPES = {
    "object",
    "array",
    "string",
    "number",
    "integer",
    "boolean",
    "null",
}
_SCHEMA_KEYS = {
    "additionalProperties",
    "enum",
    "exclusiveMaximum",
    "exclusiveMinimum",
    "items",
    "maxItems",
    "maximum",
    "minItems",
    "minLength",
    "minimum",
    "pattern",
    "properties",
    "required",
    "type",
}


class _ToolPolicyVisitor(ast.NodeVisitor):
    """Reject side effects and unbounded blocking constructs in tool source."""

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self._validate_import(alias.name)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module is not None:
            self._validate_import(node.module)

    @staticmethod
    def _validate_import(name: str) -> None:
        root = name.split(".", 1)[0]
        if root not in _ALLOWED_IMPORT_ROOTS and name not in _ALLOWED_LOCAL_MODULES:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Reusable tool import {name!r} is not allow-listed by policy",
                data={"policy": "forbidden_import", "module": name},
            )

    def visit_While(self, node: ast.While) -> None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Reusable tools reject while loops because they can block FreeCAD's GUI",
            data={"policy": "blocking_loop", "node_type": type(node).__name__},
        )

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Reusable tools must expose synchronous functional entrypoints",
            data={"policy": "async_entrypoint", "node_type": type(node).__name__},
        )

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Reusable tools must expose stateless functional entrypoints",
            data={"policy": "stateful_tool", "node_type": type(node).__name__},
        )

    def visit_Global(self, node: ast.Global) -> None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Reusable tools cannot mutate module-global state",
            data={"policy": "stateful_tool", "node_type": type(node).__name__},
        )

    def visit_Call(self, node: ast.Call) -> None:
        if isinstance(node.func, ast.Name) and node.func.id in _FORBIDDEN_CALLS:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Reusable tool call {node.func.id!r} is blocked by policy",
                data={"policy": "forbidden_call", "call": node.func.id},
            )
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if node.id.startswith("__") and node.id != "__name__":
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Reusable tool name {node.id!r} is blocked by policy",
                data={"policy": "forbidden_name", "name": node.id},
            )
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr.startswith("_") or node.attr in _FORBIDDEN_ATTRIBUTES:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Reusable tool attribute {node.attr!r} is blocked by policy",
                data={"policy": "forbidden_attribute", "attribute": node.attr},
            )
        self.generic_visit(node)


def resolve_compat_module(module_names: tuple[str, ...] | list[str] | str):
    """Import the first available module name from a FreeCAD-version alias list."""
    names = (module_names,) if isinstance(module_names, str) else tuple(module_names)
    for name in names:
        try:
            return importlib.import_module(name)
        except (ImportError, ModuleNotFoundError):
            continue
    raise WalterRpcError(
        "NO_COMPATIBLE_WORKBENCH",
        f"No compatible FreeCAD module found for aliases {list(names)!r}",
        data={"module_aliases": list(names)},
    )


def resolve_cam_module():
    """Resolve CAM in FreeCAD 1.0+ and legacy Path in older releases."""
    return resolve_compat_module(("CAM", "Path"))


def resolve_pyside_module():
    """Resolve PySide6 or the PySide compatibility package."""
    return resolve_compat_module(("PySide6", "PySide"))


def validate_tool_source(source: str, *, filename: str = "<walter-tool>") -> ast.Module:
    """Parse and statically validate a reusable tool module."""
    try:
        tree = ast.parse(source, filename=filename, mode="exec")
    except SyntaxError as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Reusable tool syntax error: {exc.msg}",
            data={"policy": "syntax", "line": exc.lineno, "offset": exc.offset},
        ) from exc
    _ToolPolicyVisitor().visit(tree)
    return tree


def validate_registry_entry(entry: Any) -> None:
    """Validate the stable registry contract for one tool."""
    if not isinstance(entry, dict):
        raise WalterRpcError("INVALID_REQUEST", "Tool registry entries must be objects")
    missing = sorted(_REQUIRED_ENTRY_KEYS - entry.keys())
    if missing:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Tool registry entry is missing required fields",
            data={"missing": missing},
        )
    identifier = entry["id"]
    if not isinstance(identifier, str) or not re.fullmatch(r"[a-z][a-z0-9_-]*", identifier):
        raise WalterRpcError("INVALID_REQUEST", "Tool id must be a lowercase identifier")
    if entry["category"] not in _CATEGORIES:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Tool {identifier!r} has an unsupported category",
            data={"category": entry["category"], "supported": sorted(_CATEGORIES)},
        )
    string_fields = (
        "version",
        "description",
        "min_freecad_version",
        "test_status",
        "module",
        "entrypoint",
    )
    if any(not isinstance(entry[field], str) or not entry[field] for field in string_fields):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Tool {identifier!r} has invalid string metadata",
        )
    if not isinstance(entry["tags"], list) or any(
        not isinstance(tag, str) or not tag for tag in entry["tags"]
    ):
        raise WalterRpcError("INVALID_REQUEST", f"Tool {identifier!r} has invalid tags")
    if not isinstance(entry["native_objects_created"], list) or any(
        not isinstance(value, str) or not value for value in entry["native_objects_created"]
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Tool {identifier!r} has invalid native object metadata",
        )
    if (
        isinstance(entry["usage_count"], bool)
        or not isinstance(entry["usage_count"], int)
        or entry["usage_count"] < 0
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Tool {identifier!r} has invalid usage_count",
        )
    if entry["test_status"] not in {"passing", "failing", "untested"}:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Tool {identifier!r} has invalid test_status",
        )
    if entry["test_status"] == "passing":
        if not isinstance(entry.get("source_sha256"), str) or not _SOURCE_HASH.fullmatch(
            entry["source_sha256"]
        ):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Passing tool {identifier!r} requires a valid source_sha256",
            )
        for field in ("verified_at", "verified_freecad_version"):
            if not isinstance(entry.get(field), str) or not entry[field]:
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"Passing tool {identifier!r} requires {field}",
                )
    for field in ("parameters", "returns"):
        schema = entry[field]
        _validate_json_schema(schema, f"{identifier}.{field}")
        if schema.get("type") != "object":
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Tool {identifier!r} field {field!r} must be an object JSON Schema",
            )
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", entry["module"]):
        raise WalterRpcError("INVALID_REQUEST", f"Tool {identifier!r} has invalid module name")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", entry["entrypoint"]):
        raise WalterRpcError("INVALID_REQUEST", f"Tool {identifier!r} has invalid entrypoint")


def _validate_json_schema(schema: Any, path: str) -> None:
    if not isinstance(schema, dict):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"JSON Schema at {path} must be an object",
            data={"policy": "registry_schema", "path": path},
        )
    unknown = sorted(schema.keys() - _SCHEMA_KEYS)
    if unknown:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"JSON Schema at {path} uses unsupported keywords {unknown!r}",
            data={"policy": "registry_schema", "path": path, "unknown": unknown},
        )
    schema_type = schema.get("type")
    if isinstance(schema_type, list):
        valid_union = bool(schema_type) and all(
            isinstance(item, str) and item in _SCHEMA_TYPES
            for item in schema_type
        )
        if not valid_union:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"JSON Schema at {path} has unsupported type {schema_type!r}",
                data={"policy": "registry_schema", "path": path},
            )
    elif schema_type not in _SCHEMA_TYPES:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"JSON Schema at {path} has unsupported type {schema_type!r}",
            data={"policy": "registry_schema", "path": path},
        )
    if schema_type == "object":
        properties = schema.get("properties", {})
        required = schema.get("required", [])
        if not isinstance(properties, dict) or not isinstance(required, list):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Object JSON Schema at {path} has invalid properties/required fields",
            )
        if any(not isinstance(name, str) for name in required) or not set(required) <= set(
            properties
        ):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Object JSON Schema at {path} requires unknown properties",
            )
        additional = schema.get("additionalProperties", True)
        if not isinstance(additional, bool):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Object JSON Schema at {path} has non-boolean additionalProperties",
            )
        for name, child in properties.items():
            if not isinstance(name, str) or not name:
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"Object JSON Schema at {path} has an invalid property name",
                )
            _validate_json_schema(child, f"{path}.{name}")
    if schema_type == "array":
        if "items" not in schema:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Array JSON Schema at {path} must define items",
            )
        _validate_json_schema(schema["items"], f"{path}[]")


def validate_params(params: Any, schema: dict[str, Any], *, tool_id: str) -> dict[str, Any]:
    """Validate the JSON types and common constraints used by tool schemas."""
    value = _validate_schema_value(params, schema, f"{tool_id}.params")
    assert isinstance(value, dict)
    return value


def _validate_schema_value(value: Any, schema: dict[str, Any], path: str) -> Any:
    if "enum" in schema and value not in schema["enum"]:
        raise _schema_error(path, f"must be one of {schema['enum']!r}")
    expected = schema.get("type")
    if expected == "object":
        if not isinstance(value, dict):
            raise _schema_error(path, "must be an object")
        required = schema.get("required", [])
        missing = [key for key in required if key not in value]
        if missing:
            raise _schema_error(path, f"is missing required fields {missing!r}")
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            extra = sorted(value.keys() - properties.keys())
            if extra:
                raise _schema_error(path, f"contains unexpected fields {extra!r}")
        return {
            key: _validate_schema_value(item, properties.get(key, {}), f"{path}.{key}")
            for key, item in value.items()
        }
    if expected == "array":
        if not isinstance(value, list):
            raise _schema_error(path, "must be an array")
        if "minItems" in schema and len(value) < schema["minItems"]:
            raise _schema_error(path, f"must contain at least {schema['minItems']} items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            raise _schema_error(path, f"must contain at most {schema['maxItems']} items")
        item_schema = schema.get("items", {})
        return [
            _validate_schema_value(item, item_schema, f"{path}[{index}]")
            for index, item in enumerate(value)
        ]
    if expected == "string":
        if not isinstance(value, str):
            raise _schema_error(path, "must be a string")
        if "minLength" in schema and len(value) < schema["minLength"]:
            raise _schema_error(path, f"must contain at least {schema['minLength']} characters")
        if "pattern" in schema and re.fullmatch(schema["pattern"], value) is None:
            raise _schema_error(path, "does not match the required pattern")
    elif expected == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _schema_error(path, "must be a number")
        if "minimum" in schema and value < schema["minimum"]:
            raise _schema_error(path, f"must be at least {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            raise _schema_error(path, f"must be at most {schema['maximum']}")
    elif expected == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            raise _schema_error(path, "must be an integer")
        if "minimum" in schema and value < schema["minimum"]:
            raise _schema_error(path, f"must be at least {schema['minimum']}")
    elif expected == "boolean" and not isinstance(value, bool):
        raise _schema_error(path, "must be a boolean")
    return value


def _schema_error(path: str, message: str) -> WalterRpcError:
    return WalterRpcError(
        "INVALID_REQUEST",
        f"{path} {message}",
        data={"policy": "tool_schema", "path": path},
    )


def version_tuple(value: str) -> tuple[int, ...]:
    """Convert dotted numeric version text into a comparison tuple."""
    match = re.fullmatch(r"(\d+(?:\.\d+)*)", value)
    if match is None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Version {value!r} must contain only dot-separated integers",
        )
    return tuple(int(part) for part in match.group(1).split("."))

