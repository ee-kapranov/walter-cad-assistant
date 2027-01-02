"""Local JSONL audit trail for MCP and bridge activity."""

from __future__ import annotations

import hashlib
import json
import os
import re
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
_LAST_RESULT_ID: ContextVar[str | None] = ContextVar(
    "walter_mcp_last_result_id",
    default=None,
)


def get_last_result_id() -> str | None:
    """Return the most recent stored result_id in the current request context."""
    return _LAST_RESULT_ID.get()


def set_last_result_id(value: str | None) -> Any:
    """Set the current request's last stored result_id and return the reset token."""
    return _LAST_RESULT_ID.set(value)


def reset_last_result_id(token: Any) -> None:
    """Restore the previous last_result_id context value."""
    _LAST_RESULT_ID.reset(token)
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
        agent_role: str | None = None,
        agent_name: str | None = None,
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
        self.agent_role: str | None = agent_role
        self.agent_name: str | None = agent_name
        self._lock = threading.Lock()
        self._write_failure_reported = False

    def set_agent_identity(
        self,
        *,
        agent_role: str | None = None,
        agent_name: str | None = None,
    ) -> None:
        """Set default agent identity stamped on subsequent audit events."""
        with self._lock:
            self.agent_role = agent_role
            self.agent_name = agent_name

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
        if self.agent_role is not None and "agent_role" not in fields:
            record["agent_role"] = self.agent_role
        if self.agent_name is not None and "agent_name" not in fields:
            record["agent_name"] = self.agent_name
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
            "agent_counts": {},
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
        agent_counts: Counter[str] = Counter(
            str(record.get("agent_name") or record.get("agent_role") or "unknown")
            for record in records
        )
        result.update(
            {
                "event_count": len(records),
                "event_counts": dict(sorted(event_counts.items())),
                "agent_counts": dict(sorted(agent_counts.items())),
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
        _LAST_RESULT_ID.set(result_id)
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

    def read_all_records(self, *, include_rotated: bool = True) -> tuple[list[dict[str, Any]], int]:
        """Read audit JSONL records, optionally including the rotated ``.1`` file."""
        paths = (
            [self.path.with_name(f"{self.path.name}.1"), self.path]
            if include_rotated
            else [self.path]
        )
        return self._read_records_from_paths(paths)

    def read_all_results(self, *, include_rotated: bool = True) -> tuple[list[dict[str, Any]], int]:
        """Read stored result JSONL records, optionally including the rotated ``.1`` file."""
        paths = (
            [self.result_path.with_name(f"{self.result_path.name}.1"), self.result_path]
            if include_rotated
            else [self.result_path]
        )
        return self._read_records_from_paths(paths)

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
        agent_names: list[str] | None = None,
        agent_roles: list[str] | None = None,
        trace_id: str | None = None,
        contains: str | None = None,
        since: str | None = None,
        until: str | None = None,
        compact: bool = True,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Return a filtered, paginated view of sanitized audit records."""
        if not isinstance(compact, bool):
            raise ValueError("compact must be a boolean")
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
            (agent_names, "agent_names"),
            (agent_roles, "agent_roles"),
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
                "agent_names": agent_names,
                "agent_roles": agent_roles,
                "trace_id": trace_id,
                "contains": contains,
                "since": since,
                "until": until,
                "compact": compact,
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
        agent_name_set = set(agent_names or [])
        agent_role_set = set(agent_roles or [])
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
            if agent_name_set and record.get("agent_name") not in agent_name_set:
                continue
            if agent_role_set and record.get("agent_role") not in agent_role_set:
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
        if compact:
            page = [self._compact_event(record) for record in page]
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
    def _compact_event(record: Mapping[str, Any]) -> dict[str, Any]:
        nested_result = record.get("result")
        result_id = record.get("result_id")
        if result_id is None and isinstance(nested_result, Mapping):
            result_id = nested_result.get("result_id")
        duration = record.get("duration_ms")
        item: dict[str, Any] = {
            "timestamp": record.get("timestamp"),
            "event_type": record.get("event_type"),
            "tool_name": record.get("tool_name"),
            "method": record.get("method"),
            "status": record.get("status"),
            "duration_ms": (
                round(float(duration), 1)
                if isinstance(duration, (int, float)) and not isinstance(duration, bool)
                else None
            ),
            "trace_id": record.get("trace_id"),
            "result_id": result_id,
        }
        if record.get("agent_name") is not None:
            item["agent_name"] = record.get("agent_name")
        if record.get("agent_role") is not None:
            item["agent_role"] = record.get("agent_role")
        if record.get("error") is not None:
            item["error"] = record.get("error")
        elif record.get("error_code") is not None:
            item["error_code"] = record.get("error_code")
        return item

    _BRACKET_SEGMENT_RE = re.compile(r"^([^\[\]]*)((?:\[\d+\])+)$")
    _BRACKET_INDEX_RE = re.compile(r"\[(\d+)\]")

    @classmethod
    def _parse_path_tokens(cls, path: str) -> list[str | int]:
        segments = path.split(".")
        if not segments or len(segments) > 10 or any(not seg for seg in segments):
            raise ValueError(f"invalid dot-path {path!r}")
        tokens: list[str | int] = []
        for segment in segments:
            if "[" not in segment and "]" not in segment:
                tokens.append(segment)
                continue
            match = cls._BRACKET_SEGMENT_RE.fullmatch(segment)
            if match is None:
                raise ValueError(f"invalid dot-path {path!r}")
            key_part, brackets = match.groups()
            if key_part:
                tokens.append(key_part)
            for idx_str in cls._BRACKET_INDEX_RE.findall(brackets):
                tokens.append(int(idx_str))
        if not tokens or len(tokens) > 12:
            raise ValueError(f"invalid dot-path {path!r}")
        return tokens

    @classmethod
    def _resolve_dot_path(cls, value: Any, path: str) -> tuple[bool, Any]:
        tokens = cls._parse_path_tokens(path)
        current = value
        for token in tokens:
            if isinstance(token, int):
                if not isinstance(current, list) or token < 0 or token >= len(current):
                    return False, None
                current = current[token]
            elif isinstance(current, Mapping):
                if token not in current:
                    return False, None
                current = current[token]
            elif isinstance(current, list):
                if not token.isdigit():
                    return False, None
                idx = int(token)
                if idx < 0 or idx >= len(current):
                    return False, None
                current = current[idx]
            else:
                return False, None
        return True, current

    @classmethod
    def _matches_condition(cls, item: Any, condition: Mapping[str, Any]) -> bool:
        field = condition["field"]
        op = condition["op"]
        expected = condition.get("value")
        found, actual = cls._resolve_dot_path(item, field)
        if op == "exists":
            want = True if expected is None else bool(expected)
            return found is want
        if not found:
            return False
        if op == "eq":
            return actual == expected
        if op == "ne":
            return actual != expected
        if op == "contains":
            if isinstance(actual, str) and isinstance(expected, str):
                return expected.casefold() in actual.casefold()
            if isinstance(actual, list):
                return expected in actual
            return False
        if op == "in":
            return isinstance(expected, list) and actual in expected
        if (
            isinstance(actual, bool)
            or isinstance(expected, bool)
            or not isinstance(actual, (int, float, str))
            or type(actual) is not type(expected)
            and not (
                isinstance(actual, (int, float))
                and isinstance(expected, (int, float))
            )
        ):
            return False
        if op == "gt":
            return actual > expected
        if op == "gte":
            return actual >= expected
        if op == "lt":
            return actual < expected
        if op == "lte":
            return actual <= expected
        return False

    def query_result(
        self,
        *,
        result_id: str | None = None,
        trace_id: str | None = None,
        bridge_request_id: int | None = None,
        item_path: str | None = None,
        where: list[dict[str, Any]] | None = None,
        select: list[str] | None = None,
        sort_by: str | None = None,
        descending: bool = False,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Filter, project, sort, and paginate a stored structured bridge result."""
        if not isinstance(descending, bool):
            raise ValueError("descending must be a boolean")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or not 1 <= limit <= 200
        ):
            raise ValueError("limit must be an integer from 1 to 200")
        if item_path is not None and (not isinstance(item_path, str) or not item_path):
            raise ValueError("item_path must be a non-empty string")
        if sort_by is not None and (not isinstance(sort_by, str) or not sort_by):
            raise ValueError("sort_by must be a non-empty string")

        allowed_ops = {"eq", "ne", "gt", "gte", "lt", "lte", "contains", "in", "exists"}
        validated_where: list[dict[str, Any]] = []
        if where is not None:
            if not isinstance(where, list) or len(where) > 20:
                raise ValueError("where must be a list of at most 20 filter conditions")
            for idx, cond in enumerate(where):
                if not isinstance(cond, Mapping):
                    raise ValueError(f"where[{idx}] must be an object")
                field = cond.get("field")
                op = cond.get("op")
                if not isinstance(field, str) or not field:
                    raise ValueError(f"where[{idx}].field must be a non-empty string")
                self._resolve_dot_path({}, field)  # validate dot-path syntax
                if not isinstance(op, str) or op not in allowed_ops:
                    raise ValueError(
                        f"where[{idx}].op must be one of {sorted(allowed_ops)}"
                    )
                if op != "exists" and "value" not in cond:
                    raise ValueError(f"where[{idx}].value is required for op={op!r}")
                validated_where.append(dict(cond))

        validated_select: list[str] | None = None
        if select is not None:
            if (
                not isinstance(select, list)
                or not select
                or len(select) > 30
                or any(not isinstance(item, str) or not item for item in select)
                or len(set(select)) != len(select)
            ):
                raise ValueError("select must be a unique non-empty list of up to 30 paths")
            for path in select:
                self._resolve_dot_path({}, path)
            validated_select = list(select)
        if sort_by is not None:
            self._resolve_dot_path({}, sort_by)

        lookup = self.get_result(
            result_id=result_id,
            trace_id=trace_id,
            bridge_request_id=bridge_request_id,
        )
        if not lookup.get("found"):
            return lookup
        record = lookup["record"]
        root = record.get("result")

        resolved_path = item_path
        if item_path is not None:
            found_target, target = self._resolve_dot_path(root, item_path)
            if not found_target:
                raise ValueError(f"item_path {item_path!r} was not found in stored result")
        elif (
            isinstance(root, Mapping)
            and (validated_where or sort_by is not None)
        ):
            common_keys = ("objects", "sub_elements", "events", "slices", "items", "results")
            matches = [key for key in common_keys if isinstance(root.get(key), list)]
            if len(matches) == 1:
                resolved_path = matches[0]
                target = root[matches[0]]
            else:
                target = root
        else:
            target = root

        base: dict[str, Any] = {
            "found": True,
            "result_id": record.get("result_id"),
            "method": record.get("method"),
            "timestamp": record.get("timestamp"),
            "trace_id": record.get("trace_id"),
            "item_path": resolved_path,
        }

        if not isinstance(target, list):
            if validated_select is not None and isinstance(target, Mapping):
                projected = {
                    path: (val if found else None)
                    for path in validated_select
                    for found, val in [self._resolve_dot_path(target, path)]
                }
                base["value"] = projected
            else:
                base["value"] = target
            return base

        total_count = len(target)
        filtered = (
            [
                item
                for item in target
                if all(self._matches_condition(item, cond) for cond in validated_where)
            ]
            if validated_where
            else list(target)
        )
        if sort_by is not None:
            present: list[tuple[Any, Any]] = []
            missing: list[Any] = []
            for item in filtered:
                found_val, val = self._resolve_dot_path(item, sort_by)
                if not found_val or val is None:
                    missing.append(item)
                else:
                    present.append((val, item))
            try:
                present.sort(key=lambda pair: pair[0], reverse=descending)
            except TypeError:
                present.sort(key=lambda pair: str(pair[0]), reverse=descending)
            filtered = [pair[1] for pair in present] + missing

        matched_count = len(filtered)
        page = filtered[offset : offset + limit]
        if validated_select is not None:
            projected_page: list[Any] = []
            for item in page:
                if isinstance(item, Mapping):
                    projected_page.append(
                        {
                            path: (val if found else None)
                            for path in validated_select
                            for found, val in [self._resolve_dot_path(item, path)]
                        }
                    )
                else:
                    projected_page.append(item)
            page = projected_page

        base.update(
            {
                "total_count": total_count,
                "matched_count": matched_count,
                "returned_count": len(page),
                "offset": offset,
                "limit": limit,
                "items": page,
            }
        )
        return base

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
        result_token = _LAST_RESULT_ID.set(None)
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
            _LAST_RESULT_ID.reset(result_token)
            _CURRENT_TRACE_ID.reset(trace_token)


audit_log = McpAuditLog.from_environment()
