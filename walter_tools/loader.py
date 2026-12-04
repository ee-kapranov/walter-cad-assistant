"""Registry search, hot loading, and transactional invocation for reusable tools."""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

from walter_bridge.protocol import WalterRpcError
from walter_tools.sdk import (
    validate_params,
    validate_registry_entry,
    validate_tool_source,
    version_tuple,
)

_DEFAULT_ROOT = Path(__file__).resolve().parent


@dataclass(frozen=True, slots=True)
class UsageToken:
    tool_id: str
    previous_count: int
    current_count: int


class ToolLoader:
    """Load stable tool modules from a validated local registry."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = (root or _DEFAULT_ROOT).resolve()
        self.registry_path = self.root / "registry.json"

    def search(
        self,
        query: str = "",
        category: str | None = None,
    ) -> dict[str, Any]:
        entries = self._entries()
        if not isinstance(query, str):
            raise WalterRpcError("INVALID_REQUEST", "query must be a string")
        needle = query.strip().casefold()
        if category is not None and not isinstance(category, str):
            raise WalterRpcError("INVALID_REQUEST", "category must be a string")
        if category is not None and category not in {
            "modeling",
            "analysis",
            "dfm",
            "export",
            "inspection",
        }:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"category {category!r} is unsupported",
            )
        results = []
        for entry in entries.values():
            if entry["test_status"] != "passing":
                continue
            if category is not None and entry["category"] != category:
                continue
            haystack = " ".join(
                [
                    entry["id"],
                    entry["description"],
                    *entry["tags"],
                ]
            ).casefold()
            if needle and needle not in haystack:
                continue
            results.append(entry)
        results.sort(key=lambda item: item["id"])
        return {"tools": results, "count": len(results)}

    def register_candidate(
        self,
        entry: dict[str, Any],
        source: str,
    ) -> dict[str, Any]:
        """Register validated tool source without exposing it as stable."""
        candidate = json.loads(json.dumps(entry))
        if not isinstance(candidate, dict):
            raise WalterRpcError("INVALID_REQUEST", "Promotion entry must be an object")
        candidate["test_status"] = "untested"
        candidate["usage_count"] = 0
        validate_registry_entry(candidate)
        validate_tool_source(source, filename=candidate["module"])
        registry = self._load_registry()
        if any(item["id"] == candidate["id"] for item in registry["tools"]):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Reusable tool {candidate['id']!r} already exists",
                data={"tool_id": candidate["id"]},
            )
        expected_module = (
            f"walter_tools.tools.{candidate['category']}.{candidate['id']}"
        )
        if candidate["module"] != expected_module:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "Promotion module must match tool category and id",
                data={
                    "expected_module": expected_module,
                    "actual_module": candidate["module"],
                },
            )
        if re.fullmatch(
            r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*",
            candidate["module"],
        ) is None:
            raise WalterRpcError("INVALID_REQUEST", "Promotion module path is invalid")
        path = self._module_path(candidate["module"], require_file=False)
        if path.exists():
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Reusable tool module already exists: {path}",
                data={"module": candidate["module"]},
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{candidate['id']}.",
            suffix=".py.tmp",
            dir=path.parent,
        )
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(source)
                if not source.endswith("\n"):
                    stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_path, path)
            registry["tools"].append(candidate)
            self._write_registry(registry)
        except BaseException:
            temporary_path.unlink(missing_ok=True)
            if path.exists():
                path.unlink()
            raise
        return {
            "tool": candidate,
            "source_path": str(path),
            "stable": False,
            "test_status": "untested",
        }

    def promote_candidate(
        self,
        tool_id: str,
        test_result: dict[str, Any],
    ) -> dict[str, Any]:
        """Mark an untested candidate stable after verified headless evidence."""
        if not isinstance(test_result, dict):
            raise WalterRpcError(
                "INVALID_REQUEST",
                "Promotion test_result must be an object",
            )
        if test_result.get("passed") is not True:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "Promotion requires a passing FreeCAD headless test",
                data={"test_result": test_result},
            )
        if test_result.get("tool_id") != tool_id:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "Promotion evidence tool_id does not match the candidate",
                data={
                    "expected_tool_id": tool_id,
                    "actual_tool_id": test_result.get("tool_id"),
                },
            )
        registry = self._load_registry()
        entry = next((item for item in registry["tools"] if item["id"] == tool_id), None)
        if entry is None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Reusable tool {tool_id!r} was not found",
                data={"tool_id": tool_id},
            )
        if entry["test_status"] != "untested":
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Reusable tool {tool_id!r} is not an untested candidate",
                data={"tool_id": tool_id, "test_status": entry["test_status"]},
            )
        expected_test_path = self.root / "tests" / f"test_{tool_id}.py"
        reported_test_path = test_result.get("test_path")
        if reported_test_path != str(expected_test_path):
            raise WalterRpcError(
                "INVALID_REQUEST",
                "Promotion evidence must identify the candidate's headless test",
                data={
                    "expected_test_path": str(expected_test_path),
                    "actual_test_path": reported_test_path,
                },
            )
        if not expected_test_path.is_file():
            raise WalterRpcError(
                "INVALID_REQUEST",
                "Promotion headless test file is missing",
                data={"test_path": str(expected_test_path)},
            )
        source_path = self._module_path(entry["module"])
        source = source_path.read_text(encoding="utf-8")
        validate_tool_source(source, filename=str(source_path))
        source_hash = hashlib.sha256(source.encode("utf-8")).hexdigest()
        if test_result.get("source_sha256") != source_hash:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "Promotion evidence does not match the current tool source",
                data={
                    "expected_source_sha256": source_hash,
                    "actual_source_sha256": test_result.get("source_sha256"),
                },
            )
        entry["test_status"] = "passing"
        self._write_registry(registry)
        return {
            "tool_id": tool_id,
            "test_status": "passing",
            "source_sha256": source_hash,
            "test_path": str(expected_test_path),
        }

    def run(
        self,
        *,
        document: Any,
        tool_id: str,
        params: Any,
        freecad_version: str,
    ) -> tuple[dict[str, Any], UsageToken]:
        entries = self._entries()
        entry = entries.get(tool_id)
        if entry is None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Reusable tool {tool_id!r} was not found",
                data={"tool_id": tool_id},
            )
        if entry["test_status"] != "passing":
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Reusable tool {tool_id!r} is not stable",
                data={"tool_id": tool_id, "test_status": entry["test_status"]},
            )
        if version_tuple(freecad_version) < version_tuple(entry["min_freecad_version"]):
            raise WalterRpcError(
                "WORKBENCH_UNAVAILABLE",
                f"Reusable tool {tool_id!r} requires FreeCAD "
                f"{entry['min_freecad_version']} or newer",
                data={
                    "tool_id": tool_id,
                    "required_version": entry["min_freecad_version"],
                    "installed_version": freecad_version,
                },
            )
        checked_params = validate_params(params, entry["parameters"], tool_id=tool_id)
        module = self._load_module(entry)
        entrypoint = getattr(module, entry["entrypoint"], None)
        if not callable(entrypoint):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Reusable tool {tool_id!r} does not define callable "
                f"{entry['entrypoint']!r}",
                data={"tool_id": tool_id, "entrypoint": entry["entrypoint"]},
            )
        token = self._increment_usage(tool_id)
        try:
            result = entrypoint(document, checked_params)
            if not isinstance(result, dict):
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"Reusable tool {tool_id!r} must return an object",
                )
            try:
                json.dumps(result, allow_nan=False)
            except (TypeError, ValueError) as exc:
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"Reusable tool {tool_id!r} returned non-JSON data",
                ) from exc
            validate_params(result, entry["returns"], tool_id=tool_id)
            return result, token
        except BaseException:
            self.rollback_usage(token)
            raise

    def rollback_usage(self, token: UsageToken) -> None:
        registry = self._load_registry()
        entries = registry["tools"]
        matching = next((entry for entry in entries if entry["id"] == token.tool_id), None)
        if matching is None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Cannot restore usage counter for missing tool {token.tool_id!r}",
            )
        if matching["usage_count"] != token.current_count:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Cannot safely restore usage counter for tool {token.tool_id!r}",
                data={
                    "expected_count": token.current_count,
                    "actual_count": matching["usage_count"],
                },
            )
        matching["usage_count"] = token.previous_count
        self._write_registry(registry)

    def _entries(self) -> dict[str, dict[str, Any]]:
        registry = self._load_registry()
        entries: dict[str, dict[str, Any]] = {}
        for entry in registry["tools"]:
            validate_registry_entry(entry)
            if entry["id"] in entries:
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"Duplicate reusable tool id {entry['id']!r}",
                )
            entries[entry["id"]] = entry
        return entries

    def _load_registry(self) -> dict[str, Any]:
        try:
            registry = json.loads(self.registry_path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Reusable tool registry is missing at {self.registry_path}",
            ) from exc
        except json.JSONDecodeError as exc:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Reusable tool registry is invalid JSON: {exc.msg}",
            ) from exc
        if not isinstance(registry, dict) or not isinstance(registry.get("tools"), list):
            raise WalterRpcError(
                "INVALID_REQUEST",
                "Reusable tool registry must contain a tools array",
            )
        return registry

    def _module_path(
        self,
        module_name: str,
        *,
        require_file: bool = True,
    ) -> Path:
        package_parts = module_name.split(".")
        if package_parts[0] != "walter_tools":
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Tool module {module_name!r} must belong to walter_tools",
            )
        path = self.root.joinpath(*package_parts[1:]).with_suffix(".py")
        if not path.resolve().is_relative_to(self.root):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Tool module {module_name!r} escapes the registry root",
            )
        if require_file and not path.is_file():
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Tool module file is missing: {path}",
                data={"module": module_name},
            )
        return path

    def _load_module(self, entry: dict[str, Any]) -> ModuleType:
        path = self._module_path(entry["module"])
        try:
            source = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Cannot read reusable tool module {entry['module']!r}",
            ) from exc
        validate_tool_source(source, filename=str(path))
        importlib.invalidate_caches()
        module_name = entry["module"]
        existing = sys.modules.get(module_name)
        if existing is not None:
            if Path(getattr(existing, "__file__", path)).resolve() != path.resolve():
                return self._exec_fresh_module(entry, path)
            cached = getattr(existing, "__cached__", None)
            if cached:
                Path(cached).unlink(missing_ok=True)
            if self.root != _DEFAULT_ROOT:
                return self._exec_fresh_module(entry, path, existing=existing)
            try:
                return importlib.reload(existing)
            except (ImportError, OSError, SyntaxError) as exc:
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"Cannot hot-reload reusable tool {entry['id']!r}",
                ) from exc
        return self._exec_fresh_module(entry, path)

    def _exec_fresh_module(
        self,
        entry: dict[str, Any],
        path: Path,
        *,
        existing: ModuleType | None = None,
    ) -> ModuleType:
        module_name = entry["module"]
        spec = importlib.util.spec_from_file_location(module_name, path)
        if spec is None or spec.loader is None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Cannot import reusable tool {entry['id']!r}",
            )
        module = existing or importlib.util.module_from_spec(spec)
        if existing is not None:
            existing.__spec__ = spec
        sys.modules[module_name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(module_name, None)
            raise
        return module

    def _increment_usage(self, tool_id: str) -> UsageToken:
        registry = self._load_registry()
        entry = next(
            (candidate for candidate in registry["tools"] if candidate["id"] == tool_id),
            None,
        )
        if entry is None:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Reusable tool {tool_id!r} disappeared from the registry",
            )
        previous = int(entry["usage_count"])
        entry["usage_count"] = previous + 1
        self._write_registry(registry)
        return UsageToken(tool_id, previous, previous + 1)

    def _write_registry(self, registry: dict[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".registry.",
            suffix=".json.tmp",
            dir=self.root,
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(registry, stream, indent=2, ensure_ascii=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_name, self.registry_path)
        except BaseException:
            Path(temporary_name).unlink(missing_ok=True)
            raise

