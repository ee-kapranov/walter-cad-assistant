"""Local JSONL audit trail for MCP and bridge activity."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import time
from collections import Counter
from collections.abc import Mapping
from contextvars import ContextVar
from pathlib import Path
from typing import Any
from uuid import uuid4

DEFAULT_MAX_AUDIT_BYTES = 5 * 1024 * 1024
_CURRENT_TRACE_ID: ContextVar[str | None] = ContextVar(
    "walter_mcp_audit_trace_id",
    default=None,
)
_SENSITIVE_KEYS = {
    "api_key",
    "apikey",
    "authorization",
    "credential",
    "password",
    "secret",
    "token",
}


def default_audit_path() -> Path:
    state_home = os.environ.get("XDG_STATE_HOME")
    root = Path(state_home).expanduser() if state_home else Path.home() / ".local" / "state"
    return root / "walter-cad" / "mcp-audit.jsonl"


def _audit_int_from_environment(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc
    if value <= 0:
        raise ValueError(f"{name} must be greater than zero")
    return value


def _utc_timestamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _safe_value(value: Any, *, key: str | None = None, depth: int = 0) -> Any:
    if key is not None:
        normalized_key = key.casefold()
        if normalized_key in _SENSITIVE_KEYS or normalized_key.endswith(
            ("_api_key", "_apikey", "_credential", "_password", "_secret", "_token")
        ):
            return "<redacted>"
    if key == "code" and isinstance(value, str):
        return {
            "redacted": True,
            "characters": len(value),
            "sha256": hashlib.sha256(value.encode("utf-8")).hexdigest(),
        }
    if key == "content" and isinstance(value, str):
        return {
            "redacted": True,
            "characters": len(value),
            "sha256": hashlib.sha256(value.encode("utf-8")).hexdigest(),
        }
    if depth >= 4:
        return f"<{type(value).__name__}>"
    if isinstance(value, Mapping):
        return {
            str(item_key): _safe_value(
                item_value,
                key=str(item_key),
                depth=depth + 1,
            )
            for item_key, item_value in value.items()
        }
    if isinstance(value, (list, tuple)):
        if len(value) > 40:
            return {
                "item_count": len(value),
                "sample": [_safe_value(item, depth=depth + 1) for item in value[:10]],
            }
        return [_safe_value(item, depth=depth + 1) for item in value]
    if isinstance(value, bytes):
        return {
            "bytes": len(value),
            "sha256": hashlib.sha256(value).hexdigest(),
        }
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return f"<{type(value).__name__}>"


def result_summary(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        scalar_keys = (
            "bridge_instance_id",
            "error_code",
            "method",
            "protocol_version",
            "request_id",
            "request_outcome",
            "state_revision",
            "status",
        )
        summary = {
            key: value[key]
            for key in scalar_keys
            if key in value and isinstance(value[key], (str, int, float, bool))
        }
        summary["keys"] = sorted(str(key) for key in value)
        return summary
    is_error = getattr(value, "is_error", None)
    content = getattr(value, "content", None)
    summary = {"result_type": type(value).__name__}
    if isinstance(is_error, bool):
        summary["is_error"] = is_error
    if isinstance(content, list):
        summary["content_types"] = [
            str(getattr(item, "type", type(item).__name__)) for item in content
        ]
    return summary


class McpAuditLog:
    """Append-only audit log with bounded rotation and local-only permissions."""

    schema_version = 1

    def __init__(
        self,
        path: Path,
        *,
        enabled: bool = True,
        max_bytes: int = DEFAULT_MAX_AUDIT_BYTES,
    ) -> None:
        if max_bytes <= 0:
            raise ValueError("max_bytes must be greater than zero")
        self.path = path.expanduser().resolve()
        self.enabled = enabled
        self.max_bytes = max_bytes
        self._lock = threading.Lock()
        self._write_failure_reported = False

    @classmethod
    def from_environment(cls) -> McpAuditLog:
        raw = os.environ.get("WALTER_AUDIT_LOG")
        if raw is not None and not raw.strip():
            raise ValueError("WALTER_AUDIT_LOG must be a non-empty path or 0 to disable")
        enabled = raw != "0"
        path = default_audit_path() if raw is None or not enabled else Path(raw)
        return cls(
            path,
            enabled=enabled,
            max_bytes=_audit_int_from_environment(
                "WALTER_AUDIT_MAX_BYTES",
                DEFAULT_MAX_AUDIT_BYTES,
            ),
        )

    def record(
        self,
        event_type: str,
        *,
        status: str,
        duration_ms: float | None = None,
        **fields: Any,
    ) -> str | None:
        if not self.enabled:
            return None
        event_id = str(uuid4())
        record = {
            "schema_version": self.schema_version,
            "event_id": event_id,
            "timestamp": _utc_timestamp(),
            "event_type": event_type,
            "status": status,
            "process_id": os.getpid(),
        }
        trace_id = _CURRENT_TRACE_ID.get()
        if trace_id is not None:
            record["trace_id"] = trace_id
        if duration_ms is not None:
            record["duration_ms"] = round(duration_ms, 3)
        record.update(_safe_value(fields))
        line = (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
        with self._lock:
            self._write(line)
        return event_id

    def summary(self, *, limit: int = 50) -> dict[str, Any]:
        if limit < 1 or limit > 500:
            raise ValueError("limit must be from 1 to 500")
        result: dict[str, Any] = {
            "enabled": self.enabled,
            "path": str(self.path),
            "schema_version": self.schema_version,
            "limit": limit,
            "observability": {
                "mcp_tool_calls": True,
                "mcp_resource_reads": True,
                "bridge_calls": True,
                "external_ai_file_reads": "not_observable_by_mcp_server",
            },
            "event_count": 0,
            "event_counts": {},
            "error_count": 0,
            "malformed_record_count": 0,
            "recent": [],
        }
        if not self.enabled or not self.path.is_file():
            return result
        records, malformed_record_count = self._read_records()
        event_counts: Counter[str] = Counter(
            str(record.get("event_type", "unknown")) for record in records
        )
        result.update(
            {
                "event_count": len(records),
                "event_counts": dict(sorted(event_counts.items())),
                "error_count": sum(record.get("status") == "error" for record in records),
                "malformed_record_count": malformed_record_count,
                "recent": records[-limit:],
            }
        )
        return result

    def _read_records(self) -> tuple[list[dict[str, Any]], int]:
        with self._lock, self.path.open("rb") as stream:
            lines = stream.read().splitlines()
        records: list[dict[str, Any]] = []
        malformed_record_count = 0
        for line in lines:
            try:
                value = json.loads(line)
            except (UnicodeDecodeError, json.JSONDecodeError):
                malformed_record_count += 1
                continue
            if isinstance(value, dict):
                records.append(value)
            else:
                malformed_record_count += 1
        return records, malformed_record_count

    def _write(self, line: bytes) -> None:
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if self.path.exists() and self.path.stat().st_size + len(line) > self.max_bytes:
                rotated = self.path.with_name(f"{self.path.name}.1")
                rotated.unlink(missing_ok=True)
                self.path.replace(rotated)
            descriptor = os.open(
                self.path,
                os.O_APPEND | os.O_CREAT | os.O_WRONLY,
                0o600,
            )
            try:
                os.write(descriptor, line)
                os.fchmod(descriptor, 0o600)
            finally:
                os.close(descriptor)
        except OSError as exc:
            if not self._write_failure_reported:
                print(
                    f"W.A.L.T.E.R. MCP audit write failed for {self.path}: {exc}",
                    file=sys.stderr,
                )
                self._write_failure_reported = True


class AuditMiddleware:
    """Observe all MCP inbound requests without altering their wire contract."""

    def __init__(self, audit_log: McpAuditLog) -> None:
        self.audit_log = audit_log

    async def __call__(self, context: Any, call_next: Any) -> Any:
        trace_token = _CURRENT_TRACE_ID.set(str(uuid4()))
        started = time.perf_counter()
        params = context.params if isinstance(context.params, Mapping) else {}
        event_type = "mcp_request"
        fields: dict[str, Any] = {
            "method": context.method,
            "request_id": context.request_id,
        }
        if context.method == "tools/call":
            event_type = "mcp_tool_call"
            fields["tool_name"] = params.get("name")
            fields["arguments"] = params.get("arguments", {})
        elif context.method == "resources/read":
            event_type = "mcp_resource_read"
            fields["uri"] = params.get("uri")
        try:
            result = await call_next(context)
        except BaseException as exc:
            self.audit_log.record(
                event_type,
                status="error",
                duration_ms=(time.perf_counter() - started) * 1000,
                error_type=type(exc).__name__,
                error=str(exc),
                **fields,
            )
            raise
        else:
            status = "error" if getattr(result, "is_error", False) is True else "ok"
            self.audit_log.record(
                event_type,
                status=status,
                duration_ms=(time.perf_counter() - started) * 1000,
                result=result_summary(result),
                **fields,
            )
            return result
        finally:
            _CURRENT_TRACE_ID.reset(trace_token)


audit_log = McpAuditLog.from_environment()
