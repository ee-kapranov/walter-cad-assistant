"""Restricted Python escape hatch for gaps in the typed native modeling API."""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
from typing import Any

from walter_bridge.protocol import WalterRpcError

_MAX_CODE_BYTES = 64 * 1024
_MAX_PROXY_ITERATIONS = 10_000
_SAFE_BUILTINS: dict[str, Any] = {
    "abs": abs,
    "bool": bool,
    "dict": dict,
    "enumerate": enumerate,
    "float": float,
    "int": int,
    "len": len,
    "list": list,
    "max": max,
    "min": min,
    "range": range,
    "round": round,
    "set": set,
    "sorted": sorted,
    "str": str,
    "sum": sum,
    "tuple": tuple,
    "zip": zip,
}
_NAMESPACE_NAMES = {"document", "make_constraint", "read_json_file", "result"}
_FORBIDDEN_ATTRIBUTES = {
    "abortTransaction",
    "ActiveView",
    "addDocumentObserver",
    "clear",
    "clearDocument",
    "close",
    "closeDocument",
    "commitTransaction",
    "connect",
    "create_connection",
    "delete",
    "doCommand",
    "exec",
    "execCommand",
    "eval",
    "execute",
    "exit",
    "exportBrep",
    "export",
    "exportStep",
    "exportStl",
    "import",
    "load",
    "mergeProject",
    "open",
    "openDocument",
    "openTransaction",
    "popen",
    "quit",
    "recompute",
    "remove",
    "removeAll",
    "removeDocumentObserver",
    "removeObject",
    "Proxy",
    "ExtensionProxy",
    "replaceObject",
    "rmtree",
    "run",
    "runCommand",
    "save",
    "saveAs",
    "saveCopy",
    "saveImage",
    "send",
    "socket",
    "system",
    "solve",
    "unlink",
    "write",
    "writeInventor",
    "ViewObject",
    "GuiDocument",
    "SceneGraph",
}
_FORBIDDEN_NODES = (
    ast.AsyncFor,
    ast.AsyncFunctionDef,
    ast.AsyncWith,
    ast.Await,
    ast.ClassDef,
    ast.DictComp,
    ast.For,
    ast.FunctionDef,
    ast.GeneratorExp,
    ast.Global,
    ast.Import,
    ast.ImportFrom,
    ast.Lambda,
    ast.ListComp,
    ast.Nonlocal,
    ast.SetComp,
    ast.While,
    ast.With,
    ast.Yield,
    ast.YieldFrom,
)


class _PolicyVisitor(ast.NodeVisitor):
    def __init__(self, tree: ast.AST) -> None:
        self._local_names = {
            node.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
        }

    def generic_visit(self, node: ast.AST) -> None:
        if isinstance(node, _FORBIDDEN_NODES):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Python escape hatch rejects {type(node).__name__}",
                data={"policy": "restricted_ast", "node_type": type(node).__name__},
            )
        super().generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if node.id.startswith("_") or (
            node.id not in _NAMESPACE_NAMES
            and node.id not in self._local_names
            and node.id not in _SAFE_BUILTINS
            and node.id not in {"False", "None", "True"}
        ):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Name {node.id!r} is unavailable in the Python escape hatch",
                data={"policy": "restricted_namespace", "name": node.id},
            )

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr.startswith("_") or node.attr in _FORBIDDEN_ATTRIBUTES:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Attribute {node.attr!r} is unavailable in the Python escape hatch",
                data={"policy": "restricted_attribute", "attribute": node.attr},
            )
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        if isinstance(node.func, ast.Name) and node.func.id in _FORBIDDEN_ATTRIBUTES:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Call {node.func.id!r} is unavailable in the Python escape hatch",
                data={"policy": "restricted_call", "call": node.func.id},
            )
        self.generic_visit(node)


def _ensure_safe_attribute(name: str) -> None:
    if name.startswith("_") or name in _FORBIDDEN_ATTRIBUTES:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Attribute {name!r} is unavailable in the Python escape hatch",
            data={"policy": "restricted_attribute", "attribute": name},
        )


def _wrap(value: Any, document: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str, bytes)):
        return value
    if isinstance(value, list):
        return [_wrap(item, document) for item in value]
    if isinstance(value, tuple):
        return tuple(_wrap(item, document) for item in value)
    if isinstance(value, dict):
        return {key: _wrap(item, document) for key, item in value.items()}
    owner_document = getattr(value, "Document", None)
    if owner_document is not None and owner_document is not document:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Python escape hatch cannot access objects from another document",
            data={
                "policy": "document_scope",
                "target_document": getattr(owner_document, "Name", None),
                "active_document": document.Name,
            },
        )
    return _ScopeProxy(value, document)


def _unwrap(value: Any) -> Any:
    if isinstance(value, _ScopeProxy):
        return value._value
    if isinstance(value, list):
        return [_unwrap(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_unwrap(item) for item in value)
    if isinstance(value, dict):
        return {key: _unwrap(item) for key, item in value.items()}
    return value


def _reject_json_constant(value: str) -> Any:
    raise ValueError(f"non-standard JSON constant {value}")


class _ScopeProxy:
    __slots__ = ("_document", "_value")

    def __init__(self, value: Any, document: Any) -> None:
        self._value = value
        self._document = document

    def __getattr__(self, name: str) -> Any:
        _ensure_safe_attribute(name)
        value = getattr(self._value, name)
        if callable(value):
            return _CallableProxy(value, self._document)
        return _wrap(value, self._document)

    def __setattr__(self, name: str, value: Any) -> None:
        if name in {"_value", "_document"}:
            object.__setattr__(self, name, value)
            return
        _ensure_safe_attribute(name)
        setattr(self._value, name, _unwrap(value))

    def __len__(self) -> int:
        return len(self._value)

    def __iter__(self) -> Any:
        for index, value in enumerate(self._value):
            if index >= _MAX_PROXY_ITERATIONS:
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    "Python escape hatch iteration limit exceeded",
                    data={
                        "policy": "iteration_limit",
                        "limit": _MAX_PROXY_ITERATIONS,
                    },
                )
            yield _wrap(value, self._document)

    def __getitem__(self, key: Any) -> Any:
        return _wrap(self._value[_unwrap(key)], self._document)

    def __repr__(self) -> str:
        return repr(self._value)


class _CallableProxy:
    __slots__ = ("_callable", "_document")

    def __init__(self, value: Any, document: Any) -> None:
        self._callable = value
        self._document = document

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        value = self._callable(
            *(_unwrap(item) for item in args),
            **{key: _unwrap(item) for key, item in kwargs.items()},
        )
        return _wrap(value, self._document)


class _DocumentProxy(_ScopeProxy):
    __slots__ = ()

    def __init__(self, document: Any) -> None:
        super().__init__(document, document)


def _make_sketch_constraint(
    sketch_proxy: Any,
    *args: Any,
) -> Any:
    sketch = _unwrap(sketch_proxy)
    if (
        getattr(sketch, "TypeId", "")
        != "Sketcher::SketchObject"
        or not getattr(sketch, "Constraints", None)
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "make_constraint requires an existing non-empty sketch",
        )
    return type(sketch.Constraints[0])(*args)


def _read_json_file(path_value: Any) -> Any:
    if not isinstance(path_value, str) or not path_value.strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "read_json_file requires a non-empty string path",
            data={"policy": "restricted_json_file"},
        )

    from walter_bridge.runtime import workspace_path

    try:
        workspace = workspace_path()
    except (OSError, ValueError) as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Cannot determine the configured workspace: {exc}",
            data={"policy": "restricted_json_file"},
        ) from exc

    copilot_home = Path(
        os.environ.get("COPILOT_HOME", str(Path.home() / ".copilot"))
    ).expanduser()
    allowed_roots = (
        workspace.resolve(),
        (copilot_home / "session-state").resolve(),
    )
    candidate = Path(path_value).expanduser()
    if not candidate.is_absolute():
        candidate = workspace / candidate

    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Cannot resolve JSON file {path_value!r}: {exc}",
            data={"policy": "restricted_json_file", "path": path_value},
        ) from exc

    if not resolved.is_file() or not any(
        resolved == root or resolved.is_relative_to(root)
        for root in allowed_roots
    ):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"JSON file {path_value!r} is outside allowed workspace or session roots",
            data={"policy": "restricted_json_file", "path": path_value},
        )

    try:
        text = resolved.read_text(encoding="utf-8")
        return json.loads(
            text,
            parse_constant=_reject_json_constant,
        )
    except json.JSONDecodeError as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"JSON file {path_value!r} is invalid: {exc.msg}",
            data={
                "policy": "restricted_json_file",
                "line": exc.lineno,
                "column": exc.colno,
            },
        ) from exc
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Cannot read JSON file {path_value!r}: {exc}",
            data={"policy": "restricted_json_file", "path": path_value},
        ) from exc


def execute_python(
    *,
    document: Any,
    params: dict[str, Any],
) -> dict[str, Any]:
    code = params.get("code")
    reason = params.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        raise WalterRpcError("INVALID_REQUEST", "reason must be a non-empty string")
    if not isinstance(code, str) or not code.strip():
        raise WalterRpcError("INVALID_REQUEST", "code must be a non-empty string")
    if len(code.encode("utf-8")) > _MAX_CODE_BYTES:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"code must not exceed {_MAX_CODE_BYTES} bytes",
        )
    try:
        tree = ast.parse(code, filename="<walter-python>", mode="exec")
    except SyntaxError as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Python syntax error: {exc.msg}",
            data={"line": exc.lineno, "offset": exc.offset},
        ) from exc
    _PolicyVisitor(tree).visit(tree)
    result: dict[str, Any] = {}
    namespace = {
        "__builtins__": _SAFE_BUILTINS,
        "document": _DocumentProxy(document),
        "make_constraint": _make_sketch_constraint,
        "read_json_file": _read_json_file,
        "result": result,
    }
    try:
        exec(compile(tree, "<walter-python>", "exec"), namespace, namespace)
    except WalterRpcError:
        raise
    except BaseException as exc:
        raise WalterRpcError(
            "RECOMPUTE_FAILED",
            f"Python escape hatch failed: {type(exc).__name__}: {exc}",
            data={"exception_type": type(exc).__name__},
        ) from exc
    try:
        json.dumps(result, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Python escape hatch result must contain only JSON-serializable values",
        ) from exc
    return {"reason": reason.strip(), "result": result}
