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
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

DEFAULT_MAX_AUDIT_BYTES = 5 * 1024 * 1024
DEFAULT_MAX_RESULT_BYTES = 2 * 1024 * 1024
DEFAULT_MAX_RESULT_RECORD_BYTES = 256 * 1024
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


def _safe_value(
    value: Any,
    *,
    key: str | None = None,
    depth: int = 0,
    depth_limit: int = 4,
    list_limit: int = 40,
) -> Any:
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
    if depth >= depth_limit:
        return f"<{type(value).__name__}>"
    if isinstance(value, Mapping):
        return {
            str(item_key): _safe_value(
                item_value,
                key=str(item_key),
                depth=depth + 1,
                depth_limit=depth_limit,
                list_limit=list_limit,
            )
            for item_key, item_value in value.items()
        }
    if isinstance(value, (list, tuple)):
        if len(value) > list_limit:
            return {
                "item_count": len(value),
                "sample": [
                    _safe_value(
                        item,
                        depth=depth + 1,
                        depth_limit=depth_limit,
                        list_limit=list_limit,
                    )
                    for item in value[:10]
                ],
            }
        return [
            _safe_value(
                item,
                depth=depth + 1,
                depth_limit=depth_limit,
                list_limit=list_limit,
            )
            for item in value
        ]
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
            "isError",
            "is_error",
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
        result_path: Path | None = None,
        max_result_bytes: int = DEFAULT_MAX_RESULT_BYTES,
        max_result_record_bytes: int = DEFAULT_MAX_RESULT_RECORD_BYTES,
    ) -> None:
        if max_bytes <= 0:
            raise ValueError("max_bytes must be greater than zero")
        self.path = path.expanduser().resolve()
        self.result_path = (
            result_path.expanduser().resolve()
            if result_path is not None
            else self.path.with_name("mcp-results.jsonl")
        )
        self.enabled = enabled
        self.max_bytes = max_bytes
        if max_result_bytes <= 0:
            raise ValueError("max_result_bytes must be greater than zero")
        if max_result_record_bytes <= 0:
            raise ValueError("max_result_record_bytes must be greater than zero")
        self.max_result_bytes = max_result_bytes
        self.max_result_record_bytes = max_result_record_bytes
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
            max_result_bytes=_audit_int_from_environment(
                "WALTER_RESULT_MAX_BYTES",
                DEFAULT_MAX_RESULT_BYTES,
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

    def store_result(
        self,
        *,
        method: str,
        bridge_request_id: int,
        result: Any,
    ) -> str | None:
        """Persist one bounded sanitized structured bridge result."""
        if not self.enabled:
            return None
        result_id = str(uuid4())
        safe_result = _safe_value(
            result,
            depth_limit=12,
            list_limit=200,
        )
        payload = json.dumps(
            safe_result,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        if len(payload) > self.max_result_record_bytes:
            safe_result = {
                "truncated": True,
                "byte_size": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
                "summary": result_summary(result),
            }
            payload = json.dumps(
                safe_result,
                ensure_ascii=False,
                allow_nan=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        record = {
            "schema_version": 1,
            "result_id": result_id,
            "timestamp": _utc_timestamp(),
            "method": method,
            "bridge_request_id": bridge_request_id,
            "trace_id": _CURRENT_TRACE_ID.get(),
            "byte_size": len(payload),
            "result": safe_result,
        }
        line = (
            json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
        ).encode()
        with self._lock:
            self._write_file(self.result_path, line, self.max_result_bytes)
        return result_id

    def get_result(
        self,
        *,
        result_id: str | None = None,
        trace_id: str | None = None,
        bridge_request_id: int | None = None,
    ) -> dict[str, Any]:
        """Retrieve one bounded result by durable result or trace identity."""
        selectors = [
            result_id is not None,
            trace_id is not None,
            bridge_request_id is not None,
        ]
        if sum(selectors) != 1:
            raise ValueError(
                "exactly one of result_id, trace_id, or bridge_request_id is required"
            )
        if not self.enabled or not self.result_path.is_file():
            return {"found": False, "selectors": self._result_selectors(
                result_id,
                trace_id,
                bridge_request_id,
            )}
        records, _malformed = self._read_records_from_paths(
            [self.result_path.with_name(f"{self.result_path.name}.1"), self.result_path]
        )
        matches = [
            record
            for record in records
            if (
                (result_id is not None and record.get("result_id") == result_id)
                or (trace_id is not None and record.get("trace_id") == trace_id)
                or (
                    bridge_request_id is not None
                    and record.get("bridge_request_id") == bridge_request_id
                )
            )
        ]
        if not matches:
            return {"found": False, "selectors": self._result_selectors(
                result_id,
                trace_id,
                bridge_request_id,
            )}
        return {"found": True, "record": matches[-1]}

    @staticmethod
    def _result_selectors(
        result_id: str | None,
        trace_id: str | None,
        bridge_request_id: int | None,
    ) -> dict[str, Any]:
        return {
            "result_id": result_id,
            "trace_id": trace_id,
            "bridge_request_id": bridge_request_id,
        }

    def query(
        self,
        *,
        event_types: list[str] | None = None,
        tool_names: list[str] | None = None,
        methods: list[str] | None = None,
        statuses: list[str] | None = None,
        trace_id: str | None = None,
        contains: str | None = None,
        since: str | None = None,
        until: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Return a filtered, paginated view of sanitized audit records."""
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or not 1 <= limit <= 200
        ):
            raise ValueError("limit must be an integer from 1 to 200")
        for value, name in (
            (event_types, "event_types"),
            (tool_names, "tool_names"),
            (methods, "methods"),
            (statuses, "statuses"),
        ):
            if value is not None and (
                not isinstance(value, list)
                or not value
                or len(value) > 100
                or any(not isinstance(item, str) or not item for item in value)
                or len(set(value)) != len(value)
            ):
                raise ValueError(f"{name} must be a unique non-empty string list")
        for value, name in ((trace_id, "trace_id"), (contains, "contains")):
            if value is not None and (not isinstance(value, str) or not value):
                raise ValueError(f"{name} must be a non-empty string")
        since_time = self._parse_timestamp(since, "since")
        until_time = self._parse_timestamp(until, "until")
        if since_time is not None and until_time is not None and since_time > until_time:
            raise ValueError("since must not be later than until")
        result: dict[str, Any] = {
            "enabled": self.enabled,
            "path": str(self.path),
            "schema_version": self.schema_version,
            "observability": {
                "external_ai_file_reads": "not_observable_by_mcp_server",
            },
            "filters": {
                "event_types": event_types,
                "tool_names": tool_names,
                "methods": methods,
                "statuses": statuses,
                "trace_id": trace_id,
                "contains": contains,
                "since": since,
                "until": until,
            },
            "total_count": 0,
            "returned_count": 0,
            "offset": offset,
            "limit": limit,
            "malformed_record_count": 0,
            "events": [],
        }
        if not self.enabled or not self.path.is_file():
            return result
        records, malformed_record_count = self._read_records()
        event_type_set = set(event_types or [])
        tool_name_set = set(tool_names or [])
        method_set = set(methods or [])
        status_set = set(statuses or [])
        contains_text = contains.casefold() if contains is not None else None
        matched: list[dict[str, Any]] = []
        for record in records:
            if event_type_set and record.get("event_type") not in event_type_set:
                continue
            if tool_name_set and record.get("tool_name") not in tool_name_set:
                continue
            if method_set and record.get("method") not in method_set:
                continue
            if status_set and record.get("status") not in status_set:
                continue
            if trace_id is not None and record.get("trace_id") != trace_id:
                continue
            record_time = self._parse_record_timestamp(record)
            if since_time is not None and (
                record_time is None or record_time < since_time
            ):
                continue
            if until_time is not None and (
                record_time is None or record_time > until_time
            ):
                continue
            if contains_text is not None and contains_text not in json.dumps(
                record,
                ensure_ascii=False,
                sort_keys=True,
            ).casefold():
                continue
            matched.append(record)
        matched.reverse()
        page = matched[offset : offset + limit]
        result.update(
            {
                "total_count": len(matched),
                "returned_count": len(page),
                "malformed_record_count": malformed_record_count,
                "events": page,
            }
        )
        return result

    @staticmethod
    def _parse_timestamp(value: str | None, name: str) -> datetime | None:
        if value is None:
            return None
        if not isinstance(value, str) or not value:
            raise ValueError(f"{name} must be a non-empty ISO-8601 timestamp")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{name} must be a valid ISO-8601 timestamp") from exc
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    @classmethod
    def _parse_record_timestamp(cls, record: Mapping[str, Any]) -> datetime | None:
        value = record.get("timestamp")
        if not isinstance(value, str):
            return None
        try:
            return cls._parse_timestamp(value, "timestamp")
        except ValueError:
            return None

    def _read_records(self) -> tuple[list[dict[str, Any]], int]:
        return self._read_records_from_paths([self.path])

    def _read_records_from_paths(
        self,
        paths: list[Path],
    ) -> tuple[list[dict[str, Any]], int]:
        lines: list[bytes] = []
        with self._lock:
            for path in paths:
                if path.is_file():
                    with path.open("rb") as stream:
                        lines.extend(stream.read().splitlines())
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
        self._write_file(self.path, line, self.max_bytes)

    def _write_file(self, path: Path, line: bytes, max_bytes: int) -> None:
        try:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size + len(line) > max_bytes:
                rotated = path.with_name(f"{path.name}.1")
                rotated.unlink(missing_ok=True)
                path.replace(rotated)
            descriptor = os.open(
                path,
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
            if isinstance(result, Mapping):
                is_error = result.get("isError") is True or result.get("is_error") is True
            else:
                is_error = (
                    getattr(result, "is_error", False) is True
                    or getattr(result, "isError", False) is True
                )
            status = "error" if is_error else "ok"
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
