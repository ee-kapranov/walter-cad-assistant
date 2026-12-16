"""Registry search, hot loading, and transactional invocation for reusable tools."""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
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

if sys.platform != "win32":
    import fcntl
else:
    import msvcrt

_DEFAULT_ROOT = Path(__file__).resolve().parent
_REGISTRY_SCHEMA_VERSION = 1
_REGISTRY_LOCK_TIMEOUT_SECONDS = 5.0
_PROMOTION_BLOCKED_AUDIT_EVENTS = {
    "ctypes.dlopen",
    "ctypes.dlsym",
    "os.exec",
    "os.fork",
    "os.forkpty",
    "os.posix_spawn",
    "os.system",
    "socket.bind",
    "socket.connect",
    "socket.getaddrinfo",
    "subprocess.Popen",
}


@dataclass(frozen=True, slots=True)
class UsageToken:
    tool_id: str
    previous_count: int
    current_count: int


def _promotion_audit_path(raw_path: Any, dir_fd: int | None = None) -> str:
    if isinstance(raw_path, int):
        try:
            return os.readlink(f"/proc/self/fd/{raw_path}")
        except OSError:
            return f"<fd:{raw_path}>"

    path = os.fspath(raw_path)
    if dir_fd is None:
        return path
    try:
        directory = os.readlink(f"/proc/self/fd/{dir_fd}")
    except OSError:
        return path
    return os.path.join(directory, path)


def _promotion_audit_event(event: str, args: tuple[Any, ...]) -> None:
    """Reject host process and network escapes during candidate verification."""
    sandbox_root = os.environ.get("WALTER_PROMOTION_SANDBOX_DIR")
    if event in {"os.remove", "shutil.rmtree"} and args:
        dir_fd = args[1] if len(args) > 1 and isinstance(args[1], int) else None
        path = _promotion_audit_path(args[0], dir_fd)
        is_sandbox_path = bool(
            sandbox_root
            and os.path.abspath(path).startswith(
                os.path.abspath(sandbox_root) + os.sep
            )
        )
        if is_sandbox_path:
            return
        message = f"Promotion verifier blocked deletion outside sandbox: {path}"
        print(message, file=sys.stderr, flush=True)
        raise PermissionError(message)
    if event == "os.rename" and len(args) >= 2:
        source_dir_fd = args[2] if len(args) > 2 and isinstance(args[2], int) else None
        target_dir_fd = args[3] if len(args) > 3 and isinstance(args[3], int) else None
        source = _promotion_audit_path(args[0], source_dir_fd)
        target = _promotion_audit_path(args[1], target_dir_fd)
        sandbox_prefix = (
            os.path.abspath(sandbox_root) + os.sep if sandbox_root else None
        )
        if sandbox_prefix and all(
            os.path.abspath(path).startswith(sandbox_prefix)
            for path in (source, target)
        ):
            return
        message = f"Promotion verifier blocked rename outside sandbox: {source} -> {target}"
        print(message, file=sys.stderr, flush=True)
        raise PermissionError(message)
    if event in _PROMOTION_BLOCKED_AUDIT_EVENTS or event.startswith(
        ("socket.connect", "socket.bind", "os.kill", "os.system")
    ):
        message = f"Promotion verifier blocked audit event {event!r}"
        print(message, file=sys.stderr, flush=True)
        raise PermissionError(message)
    if event == "open" and args:
        mode = args[1] if len(args) > 1 else None
        flags = args[2] if len(args) > 2 else 0
        write_mode = isinstance(mode, str) and any(char in mode for char in "wax+")
        write_flags = isinstance(flags, int) and bool(
            flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)
        )
        path = (
            _promotion_audit_path(args[0])
            if isinstance(args[0], (str, os.PathLike, int))
            else ""
        )
        allowed_write_roots = (sandbox_root,) if sandbox_root else ()
        is_sandbox_write = any(
            os.path.abspath(path).startswith(os.path.abspath(root) + os.sep)
            for root in allowed_write_roots
            if root
        )
        if (write_mode or write_flags) and path != os.devnull and not is_sandbox_write:
            message = f"Promotion verifier blocked write outside user/temp roots: {path}"
            print(message, file=sys.stderr, flush=True)
            raise PermissionError(message)


def install_promotion_audit_hook() -> None:
    """Install the process-level guard before importing a candidate test."""
    sys.addaudithook(_promotion_audit_event)
    sys.dont_write_bytecode = True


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
        existing_registry = self._load_registry()
        if any(item["id"] == candidate["id"] for item in existing_registry["tools"]):
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Reusable tool {candidate['id']!r} already exists",
                data={"tool_id": candidate["id"]},
            )
        for field in ("source_sha256", "verified_at", "verified_freecad_version"):
            candidate.pop(field, None)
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
            with self._registry_transaction() as registry:
                if any(item["id"] == candidate["id"] for item in registry["tools"]):
                    raise WalterRpcError(
                        "INVALID_REQUEST",
                        f"Reusable tool {candidate['id']!r} already exists",
                        data={"tool_id": candidate["id"]},
                    )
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
        _legacy_test_result: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Mark a candidate stable only after running its FreeCAD headless test."""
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
        evidence = self._run_headless_test(expected_test_path, tool_id)
        with self._registry_transaction() as current_registry:
            current = next(
                (item for item in current_registry["tools"] if item["id"] == tool_id),
                None,
            )
            if current is None or current["test_status"] != "untested":
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"Reusable tool {tool_id!r} changed during promotion",
                )
            current_source = source_path.read_text(encoding="utf-8")
            validate_tool_source(current_source, filename=str(source_path))
            current_hash = hashlib.sha256(current_source.encode("utf-8")).hexdigest()
            if current_hash != source_hash:
                raise WalterRpcError(
                    "TOOL_SOURCE_MISMATCH",
                    "Reusable tool source changed during verification",
                    data={
                        "verified_source_sha256": source_hash,
                        "current_source_sha256": current_hash,
                    },
                )
            current["test_status"] = "passing"
            current["source_sha256"] = source_hash
            current["verified_at"] = datetime.now(UTC).isoformat()
            current["verified_freecad_version"] = evidence["freecad_version"]
            self._write_registry(current_registry)
        return {
            "tool_id": tool_id,
            "test_status": "passing",
            "source_sha256": source_hash,
            "test_path": str(expected_test_path),
            "verified_at": current["verified_at"],
            "verified_freecad_version": evidence["freecad_version"],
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
        verifier_tool_id = os.environ.get("WALTER_PROMOTION_TEST_TOOL_ID")
        if entry["test_status"] != "passing" and verifier_tool_id != tool_id:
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
        with self._registry_transaction() as registry:
            entries = registry["tools"]
            matching = next(
                (entry for entry in entries if entry["id"] == token.tool_id),
                None,
            )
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
        if registry.get("schema_version") != _REGISTRY_SCHEMA_VERSION:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "Reusable tool registry schema_version is unsupported",
                data={
                    "expected_schema_version": _REGISTRY_SCHEMA_VERSION,
                    "actual_schema_version": registry.get("schema_version"),
                },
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
        current_hash = hashlib.sha256(source.encode("utf-8")).hexdigest()
        expected_hash = entry.get("source_sha256")
        if entry["test_status"] == "passing" and current_hash != expected_hash:
            raise WalterRpcError(
                "TOOL_SOURCE_MISMATCH",
                f"Reusable tool {entry['id']!r} source no longer matches its verified hash",
                data={
                    "tool_id": entry["id"],
                    "expected_source_sha256": expected_hash,
                    "actual_source_sha256": current_hash,
                },
            )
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
        with self._registry_transaction() as registry:
            entry = next(
                (
                    candidate
                    for candidate in registry["tools"]
                    if candidate["id"] == tool_id
                ),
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

    @contextmanager
    def _registry_transaction(self) -> Iterator[dict[str, Any]]:
        self.root.mkdir(parents=True, exist_ok=True)
        lock_path = self.root / ".registry.lock"
        with lock_path.open("a+", encoding="utf-8") as lock:
            if sys.platform == "win32" and lock.tell() == 0:
                lock.seek(0)
                if not lock.read(1):
                    lock.write("\0")
                    lock.flush()
                lock.seek(0)
            deadline = time.monotonic() + _REGISTRY_LOCK_TIMEOUT_SECONDS
            while True:
                try:
                    self._lock_file(lock)
                    break
                except (BlockingIOError, PermissionError) as exc:
                    if time.monotonic() >= deadline:
                        raise WalterRpcError(
                            "REGISTRY_LOCK_TIMEOUT",
                            "Timed out waiting for the reusable tool registry lock",
                            data={
                                "lock_path": str(lock_path),
                                "timeout_seconds": _REGISTRY_LOCK_TIMEOUT_SECONDS,
                            },
                        ) from exc
                    time.sleep(0.01)
            try:
                yield self._load_registry()
            finally:
                self._unlock_file(lock)

    @staticmethod
    def _lock_file(lock: Any) -> None:
        if sys.platform == "win32":
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            return
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    @staticmethod
    def _unlock_file(lock: Any) -> None:
        if sys.platform == "win32":
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            return
        fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def _run_headless_test(self, test_path: Path, tool_id: str) -> dict[str, Any]:
        command = self._freecad_verifier_command(test_path, tool_id)
        if command is None:
            raise WalterRpcError(
                "VERIFIER_UNAVAILABLE",
                "No local FreeCAD headless verifier is available for promotion",
            )
        from walter_bridge.runtime import sanitize_launch_environment

        try:
            with tempfile.TemporaryDirectory(prefix="walter-promotion-") as sandbox_dir:
                environment = sanitize_launch_environment(os.environ)
                environment["WALTER_PROMOTION_SANDBOX_DIR"] = sandbox_dir
                environment["TMPDIR"] = sandbox_dir
                completed = subprocess.run(
                    command,
                    cwd=self.root.parent,
                    env=environment,
                    capture_output=True,
                    text=True,
                    timeout=300,
                    check=False,
                )
        except subprocess.TimeoutExpired as exc:
            raise WalterRpcError(
                "VERIFIER_UNAVAILABLE",
                "FreeCAD headless promotion verification timed out",
                data={"test_path": str(test_path), "timeout_seconds": 300},
            ) from exc
        marker = "WALTER_PROMOTION_VERIFIED="
        if completed.returncode != 0:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "Reusable tool headless promotion test failed",
                data={
                    "test_path": str(test_path),
                    "returncode": completed.returncode,
                    "stdout": completed.stdout[-4000:],
                    "stderr": completed.stderr[-4000:],
                },
            )
        for line in reversed((completed.stdout + "\n" + completed.stderr).splitlines()):
            if marker in line:
                raw = line.split(marker, 1)[1]
                try:
                    evidence = json.loads(raw)
                except json.JSONDecodeError as exc:
                    raise WalterRpcError(
                        "VERIFIER_UNAVAILABLE",
                        "FreeCAD verifier returned malformed evidence",
                        data={"marker": raw},
                    ) from exc
                version = evidence.get("freecad_version")
                if not isinstance(version, str) or not version:
                    break
                return {"freecad_version": version}
        raise WalterRpcError(
            "VERIFIER_UNAVAILABLE",
            "FreeCAD verifier did not report its version",
            data={"test_path": str(test_path)},
        )

    def _freecad_verifier_command(
        self,
        test_path: Path,
        tool_id: str,
    ) -> list[str] | None:
        repository_candidates = [
            self.root.parent,
            _DEFAULT_ROOT.parent,
        ]
        dependency_paths = [
            str(path)
            for candidate in repository_candidates
            for path in (
                candidate,
                candidate / ".freecad-test-deps",
                *candidate.glob(".venv/lib/python*/site-packages"),
            )
        ]
        python_code = (
            "import json,os,sys; "
            "import tempfile; "
            f"sys.path[:0]={dependency_paths!r}; "
            f"os.environ['WALTER_PROMOTION_TEST_TOOL_ID']={tool_id!r}; "
            "tempfile.tempdir=os.environ['WALTER_PROMOTION_SANDBOX_DIR']; "
            "from walter_tools.loader import install_promotion_audit_hook; "
            "install_promotion_audit_hook(); "
            "import pytest,FreeCAD; "
            "print('WALTER_PROMOTION_VERIFIED='+json.dumps("
            "{'freecad_version': '.'.join(str(v) for v in FreeCAD.Version())}),"
            "flush=True); "
            f"result=pytest.main(['-q','-s','-p','no:cacheprovider',{str(test_path)!r}]); "
            "raise SystemExit(result)"
        )
        configured = os.environ.get("WALTER_FREECAD_VERIFIER")
        if configured:
            command = shlex.split(configured)
            if command and Path(command[0]).suffix.lower() == ".appimage":
                command.insert(1, "--appimage-extract-and-run")
            return [*command, "-c", python_code] if command else None
        for key in ("FREECAD_APPIMAGE", "APPIMAGE"):
            appimage = os.environ.get(key)
            if appimage and Path(appimage).is_file():
                return [appimage, "--appimage-extract-and-run", "-c", python_code]
        for executable in ("freecadcmd", "FreeCADCmd"):
            resolved = shutil.which(executable)
            if resolved:
                return [resolved, "-c", python_code]
        flatpak = shutil.which("flatpak")
        if flatpak:
            flatpak_id = os.environ.get(
                "FREECAD_FLATPAK_ID",
                "org.freecad.FreeCAD",
            )
            try:
                probe = subprocess.run(
                    [flatpak, "info", flatpak_id],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
            except (OSError, subprocess.TimeoutExpired):
                probe = None
            if probe is not None and probe.returncode == 0:
                return [
                    flatpak,
                    "run",
                    "--filesystem=host",
                    "--command=freecadcmd",
                    flatpak_id,
                    "-c",
                    python_code,
                ]
        return None

