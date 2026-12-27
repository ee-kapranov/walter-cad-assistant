"""Canonical per-project verification results store for FreeCAD projects."""

from __future__ import annotations

import json
import math
import os
import re
import stat
import tempfile
import threading
import time
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from walter_bridge.project import normalize_document_ref, resolve_project_root
from walter_mcp.project_memory import (
    ProjectMemoryError,
    default_project_root,
    normalize_part_ref,
)

DEFAULT_MAX_VERIFICATION_BYTES = 2 * 1024 * 1024
DEFAULT_MAX_SUMMARY_CHARACTERS = 4_000
DEFAULT_MAX_SOURCE_CHARACTERS = 120
DEFAULT_MAX_METRICS_KEYS = 64
DEFAULT_MAX_METRICS_BYTES = 16 * 1024
DEFAULT_MAX_DEFECTS = 100
VERIFICATION_DIRECTORY = "walter_docs"
VERIFICATION_FILENAME = "verification.json"
VERIFICATION_MARKDOWN_FILENAME = "VERIFICATION.md"
VERIFICATION_VERSION = 1
VERIFICATION_CHECK_TYPES = frozenset(
    {
        "geometry",
        "dfm",
        "fem",
        "export",
        "visual_qa",
        "reverse_engineering",
        "photo_compare",
        "custom",
    }
)
VERIFICATION_STATUSES = frozenset({"pass", "fail", "warning", "blocked"})

_SECRET_PATTERN = re.compile(
    r"(?ix)"
    r"-----BEGIN[ \t]+(?:RSA[ \t]+|EC[ \t]+|OPENSSH[ \t]+)?PRIVATE[ \t]+KEY-----"
    r"|(?:api[_ -]?key|authorization|credential|password|passwd|secret|token)"
    r"[ \t]*[:=][ \t]*\S+"
    r"|(?:AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,})"
)
_BASE64_KEY_PATTERN = re.compile(r"(?i)(?:data_base64|base64|image_bytes|raw_png)")
_LONG_BASE64_PATTERN = re.compile(r"(?:[A-Za-z0-9+/]{256,}={0,2})")
_ENTRY_FIELDS = frozenset(
    {
        "id",
        "created_at",
        "document_ref",
        "part_ref",
        "state_revision",
        "check_type",
        "status",
        "source",
        "summary",
        "metrics",
        "defects",
    }
)
_DEFECT_FIELDS = frozenset({"severity", "target", "message", "measured", "expected"})


class VerificationLogError(ValueError):
    """Verification log could not be safely read or updated."""


def _utc_timestamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _parse_timestamp(value: Any) -> datetime:
    if not isinstance(value, str) or not value:
        raise VerificationLogError("entry created_at must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise VerificationLogError(
            "entry created_at must be a valid ISO-8601 timestamp"
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _check_no_secrets_or_blobs(text: str, field_name: str) -> None:
    if _SECRET_PATTERN.search(text):
        raise VerificationLogError(
            f"{field_name} appears to contain a secret; store no credentials or tokens"
        )
    if _LONG_BASE64_PATTERN.search(text):
        raise VerificationLogError(
            f"{field_name} appears to contain encoded binary/image data"
        )


def _normalize_part(value: str | None) -> str:
    try:
        return normalize_part_ref(value)
    except ProjectMemoryError as exc:
        raise VerificationLogError(str(exc)) from exc


def _validate_metrics_value(value: Any, path: str, *, depth: int = 0) -> Any:
    if depth > 4:
        raise VerificationLogError(f"metrics field {path} exceeds nesting depth limit")
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise VerificationLogError(f"metrics field {path} must be finite")
        return value
    if isinstance(value, str):
        if len(value) > 1_000:
            raise VerificationLogError(f"metrics field {path} exceeds string length limit")
        _check_no_secrets_or_blobs(value, path)
        return value
    if isinstance(value, list):
        if len(value) > 64:
            raise VerificationLogError(f"metrics field {path} exceeds list length limit")
        return [
            _validate_metrics_value(item, f"{path}[{idx}]", depth=depth + 1)
            for idx, item in enumerate(value)
        ]
    if isinstance(value, dict):
        if len(value) > DEFAULT_MAX_METRICS_KEYS:
            raise VerificationLogError(
                f"metrics field {path} exceeds {DEFAULT_MAX_METRICS_KEYS} keys"
            )
        normalized: dict[str, Any] = {}
        for key, nested in value.items():
            if not isinstance(key, str) or not key.strip() or len(key) > 120:
                raise VerificationLogError(f"metrics contains an invalid key under {path}")
            if _BASE64_KEY_PATTERN.search(key):
                raise VerificationLogError(
                    f"metrics must not contain binary/image key {key!r}"
                )
            _check_no_secrets_or_blobs(key, f"{path}.{key}")
            normalized[key] = _validate_metrics_value(
                nested, f"{path}.{key}", depth=depth + 1
            )
        return normalized
    raise VerificationLogError(f"metrics field {path} must be JSON-serializable")


def _validate_metrics(metrics: Any) -> dict[str, Any]:
    if metrics is None:
        return {}
    if not isinstance(metrics, dict):
        raise VerificationLogError("metrics must be a JSON object")
    normalized = _validate_metrics_value(metrics, "metrics", depth=0)
    encoded = json.dumps(normalized, ensure_ascii=False, sort_keys=True).encode("utf-8")
    if len(encoded) > DEFAULT_MAX_METRICS_BYTES:
        raise VerificationLogError(
            f"metrics exceed the {DEFAULT_MAX_METRICS_BYTES}-byte limit"
        )
    return normalized


def _validate_defect_scalar(value: Any, field_name: str) -> str | int | float | bool | None:
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise VerificationLogError(f"defect field {field_name} must be finite")
        return value
    if isinstance(value, str):
        stripped = value.strip()
        if len(stripped) > 1_000:
            raise VerificationLogError(f"defect field {field_name} exceeds length limit")
        _check_no_secrets_or_blobs(stripped, field_name)
        return stripped
    raise VerificationLogError(
        f"defect field {field_name} must be a string, number, boolean, or null"
    )


def _validate_defects(defects: Any) -> list[dict[str, Any]]:
    if defects is None:
        return []
    if not isinstance(defects, list):
        raise VerificationLogError("defects must be a list of objects")
    if len(defects) > DEFAULT_MAX_DEFECTS:
        raise VerificationLogError(
            f"defects exceed the {DEFAULT_MAX_DEFECTS}-item limit"
        )
    normalized: list[dict[str, Any]] = []
    for index, raw in enumerate(defects):
        if not isinstance(raw, dict):
            raise VerificationLogError(f"defect {index} must be an object")
        unexpected = set(raw) - _DEFECT_FIELDS
        if unexpected:
            raise VerificationLogError(
                f"defect {index} contains unexpected fields: {sorted(unexpected)}"
            )
        item: dict[str, Any] = {}
        for key in sorted(raw):
            item[key] = _validate_defect_scalar(raw[key], f"defects[{index}].{key}")
        normalized.append(item)
    return normalized


def _compute_latest_by_target(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    latest: dict[tuple[str, str, str], tuple[tuple[str, int, int], dict[str, Any]]] = {}
    for index, entry in enumerate(entries):
        key = (entry["document_ref"], entry["part_ref"], entry["check_type"])
        rev = entry["state_revision"] if isinstance(entry["state_revision"], int) else -1
        rank = (entry["created_at"], rev, index)
        existing = latest.get(key)
        if existing is None or rank >= existing[0]:
            latest[key] = (rank, entry)
    return [latest[key][1] for key in sorted(latest)]


def _md_cell(value: str, *, max_len: int = 120) -> str:
    single_line = " ".join(value.replace("|", "\\|").splitlines()).strip()
    if len(single_line) > max_len:
        return single_line[: max_len - 1] + "…"
    return single_line


def render_verification_log(entries: list[dict[str, Any]]) -> str:
    """Render verification results into a summary matrix and grouped history."""
    lines = [
        "# W.A.L.T.E.R. Verification Results",
        "",
        "> Canonical data lives in `walter_docs/verification.json`. Every entry "
        "records geometric, DFM, FEM, QA, export, or reverse-engineering evidence "
        "bound to a document, part scope, and FreeCAD `state_revision`.",
        "",
        "## Latest Verification Matrix",
        "",
    ]
    latest = _compute_latest_by_target(entries)
    if latest:
        lines.extend(
            [
                "| Document | Part / Scope | Check | Rev | Status | Timestamp | Summary |",
                "| --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for entry in latest:
            rev = (
                f"rev {entry['state_revision']}"
                if entry["state_revision"] is not None
                else "—"
            )
            lines.append(
                f"| `{_md_cell(entry['document_ref'], max_len=80)}` "
                f"| `{_md_cell(entry['part_ref'], max_len=80)}` "
                f"| `{entry['check_type']}` "
                f"| {rev} "
                f"| **{entry['status'].upper()}** "
                f"| {entry['created_at']} "
                f"| {_md_cell(entry['summary'], max_len=100)} |"
            )
        lines.append("")
    else:
        lines.extend(["_No verification results recorded yet._", ""])

    lines.extend(["## Verification History", ""])
    if not entries:
        lines.extend(["_No verification history recorded yet._", ""])
        return "\n".join(lines).rstrip() + "\n"

    grouped: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for entry in entries:
        grouped.setdefault(entry["document_ref"], {}).setdefault(
            entry["part_ref"], []
        ).append(entry)

    for document_ref in sorted(grouped):
        lines.extend([f"### `{document_ref}`", ""])
        parts_map = grouped[document_ref]
        for part_ref in sorted(parts_map):
            lines.extend([f"#### Part / Scope: `{part_ref}`", ""])
            ordered = [
                item
                for _rank, item in sorted(
                    enumerate(parts_map[part_ref]),
                    key=lambda pair: (pair[1]["created_at"], pair[0]),
                    reverse=True,
                )
            ]
            for entry in ordered:
                rev = (
                    f"rev {entry['state_revision']}"
                    if entry["state_revision"] is not None
                    else "rev ?"
                )
                header = (
                    f"##### `{entry['check_type']}` — **{entry['status'].upper()}** "
                    f"({rev}, `{entry['source']}`, {entry['created_at']})"
                )
                lines.extend([header, "", entry["summary"], ""])
                if entry["metrics"]:
                    compact = json.dumps(
                        entry["metrics"], ensure_ascii=False, sort_keys=True
                    )
                    lines.extend([f"- **Metrics:** `{compact}`", ""])
                if entry["defects"]:
                    lines.append("- **Defects:**")
                    for defect in entry["defects"]:
                        parts = [
                            f"{key}={defect[key]}"
                            for key in ("severity", "target", "message", "measured", "expected")
                            if key in defect and defect[key] is not None
                        ]
                        lines.append(f"  - {', '.join(parts)}")
                    lines.append("")
                lines.extend([f"<!-- walter-verification-entry: {entry['id']} -->", ""])
    return "\n".join(lines).rstrip() + "\n"


class VerificationLogStore:
    """Schema-validated JSON verification log with a generated Markdown view."""

    def __init__(
        self,
        root: Path,
        *,
        max_bytes: int = DEFAULT_MAX_VERIFICATION_BYTES,
        max_summary_characters: int = DEFAULT_MAX_SUMMARY_CHARACTERS,
    ) -> None:
        if max_bytes <= 0:
            raise ValueError("max_bytes must be greater than zero")
        if max_summary_characters <= 0:
            raise ValueError("max_summary_characters must be greater than zero")
        self.root = root.expanduser().resolve()
        self.path = self.root / VERIFICATION_DIRECTORY / VERIFICATION_FILENAME
        self.markdown_path = (
            self.root / VERIFICATION_DIRECTORY / VERIFICATION_MARKDOWN_FILENAME
        )
        self.max_bytes = max_bytes
        self.max_summary_characters = max_summary_characters
        self._lock = threading.Lock()

    @classmethod
    def from_environment(cls) -> VerificationLogStore:
        return cls(default_project_root())

    @classmethod
    def for_document(cls, document_path: str | Path) -> VerificationLogStore:
        if not isinstance(document_path, (str, Path)) or (
            isinstance(document_path, str) and not document_path.strip()
        ):
            raise VerificationLogError(
                "document_path must identify a saved project document"
            )
        return cls(resolve_project_root(document_path))

    def read(self) -> dict[str, Any]:
        with self._lock:
            self._validate_existing_paths()
            if not self.path.exists():
                return {
                    "exists": False,
                    "path": str(self.path),
                    "markdown_path": str(self.markdown_path),
                    "entry_count": 0,
                    "bytes": 0,
                    "entries": [],
                    "latest_by_target": [],
                    "content": "",
                }
            try:
                data = self.path.read_bytes()
            except OSError as exc:
                raise VerificationLogError(
                    f"Cannot read verification log {self.path}: {exc}"
                ) from exc
            if len(data) > self.max_bytes:
                raise VerificationLogError(
                    f"Verification log exceeds the {self.max_bytes}-byte safety limit"
                )
            entries = self._decode_entries(data)
            return {
                "exists": True,
                "path": str(self.path),
                "markdown_path": str(self.markdown_path),
                "entry_count": len(entries),
                "bytes": len(data),
                "entries": entries,
                "latest_by_target": _compute_latest_by_target(entries),
                "content": render_verification_log(entries),
            }

    def query(
        self,
        *,
        check_types: list[str] | None = None,
        statuses: list[str] | None = None,
        document_ref: str | None = None,
        part_ref: str | None = None,
        state_revision: int | None = None,
        contains: str | None = None,
        since: str | None = None,
        until: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise VerificationLogError("offset must be a non-negative integer")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
            raise VerificationLogError("limit must be an integer from 1 to 200")
        if check_types is not None and (
            not isinstance(check_types, list)
            or not check_types
            or len(set(check_types)) != len(check_types)
            or any(item not in VERIFICATION_CHECK_TYPES for item in check_types)
        ):
            raise VerificationLogError(
                "check_types must be a unique list of supported check types"
            )
        if statuses is not None and (
            not isinstance(statuses, list)
            or not statuses
            or len(set(statuses)) != len(statuses)
            or any(item not in VERIFICATION_STATUSES for item in statuses)
        ):
            raise VerificationLogError(
                "statuses must be a unique list of supported statuses"
            )
        if state_revision is not None and (
            isinstance(state_revision, bool)
            or not isinstance(state_revision, int)
            or state_revision < 0
        ):
            raise VerificationLogError(
                "state_revision must be a non-negative integer"
            )
        if contains is not None and (not isinstance(contains, str) or not contains):
            raise VerificationLogError("contains must be a non-empty string")
        since_time = self._query_timestamp(since, "since")
        until_time = self._query_timestamp(until, "until")
        if since_time is not None and until_time is not None and since_time > until_time:
            raise VerificationLogError("since must not be later than until")
        normalized_ref = (
            normalize_document_ref(self.root, document_ref=document_ref)
            if document_ref is not None
            else None
        )
        normalized_part = _normalize_part(part_ref) if part_ref is not None else None
        snapshot = self.read()
        matched: list[tuple[tuple[str, int], dict[str, Any]]] = []
        needle = contains.casefold() if contains is not None else None
        for index, entry in enumerate(snapshot["entries"]):
            created_at = _parse_timestamp(entry["created_at"])
            if check_types is not None and entry["check_type"] not in check_types:
                continue
            if statuses is not None and entry["status"] not in statuses:
                continue
            if normalized_ref is not None and entry["document_ref"] != normalized_ref:
                continue
            if normalized_part is not None and entry["part_ref"] != normalized_part:
                continue
            if state_revision is not None and entry["state_revision"] != state_revision:
                continue
            if needle is not None:
                haystack = " ".join(
                    (
                        entry["summary"],
                        entry["source"],
                        entry["part_ref"],
                        json.dumps(entry["metrics"], ensure_ascii=False),
                        json.dumps(entry["defects"], ensure_ascii=False),
                    )
                ).casefold()
                if needle not in haystack:
                    continue
            if since_time is not None and created_at < since_time:
                continue
            if until_time is not None and created_at > until_time:
                continue
            matched.append(((entry["created_at"], index), entry))
        matched.sort(key=lambda pair: pair[0], reverse=True)
        entries = [entry for _rank, entry in matched]
        page = entries[offset : offset + limit]
        return {
            "exists": bool(snapshot["exists"]),
            "path": str(self.path),
            "filters": {
                "check_types": check_types,
                "statuses": statuses,
                "document_ref": normalized_ref,
                "part_ref": normalized_part,
                "state_revision": state_revision,
                "contains": contains,
                "since": since,
                "until": until,
            },
            "total_count": len(entries),
            "returned_count": len(page),
            "offset": offset,
            "limit": limit,
            "entries": page,
        }

    def append(
        self,
        *,
        check_type: str,
        status: str,
        summary: str,
        document_path: str | Path | None = None,
        document_ref: str | None = None,
        part_ref: str | None = None,
        state_revision: int | None = None,
        source: str = "manual",
        metrics: dict[str, Any] | None = None,
        defects: list[dict[str, Any]] | None = None,
        dedupe_key: str | None = None,
    ) -> dict[str, Any]:
        normalized_check = check_type.strip().casefold()
        normalized_status = status.strip().casefold()
        normalized_summary = summary.strip()
        normalized_source = source.strip()
        if normalized_check not in VERIFICATION_CHECK_TYPES:
            expected = ", ".join(sorted(VERIFICATION_CHECK_TYPES))
            raise VerificationLogError(f"check_type must be one of: {expected}")
        if normalized_status not in VERIFICATION_STATUSES:
            expected = ", ".join(sorted(VERIFICATION_STATUSES))
            raise VerificationLogError(f"status must be one of: {expected}")
        if not normalized_summary:
            raise VerificationLogError("summary must not be empty")
        if len(normalized_summary) > self.max_summary_characters:
            raise VerificationLogError(
                f"summary exceeds the {self.max_summary_characters}-character limit"
            )
        _check_no_secrets_or_blobs(normalized_summary, "summary")
        if (
            not normalized_source
            or len(normalized_source) > DEFAULT_MAX_SOURCE_CHARACTERS
        ):
            raise VerificationLogError(
                f"source must be 1 to {DEFAULT_MAX_SOURCE_CHARACTERS} characters"
            )
        _check_no_secrets_or_blobs(normalized_source, "source")
        if state_revision is not None and (
            isinstance(state_revision, bool)
            or not isinstance(state_revision, int)
            or state_revision < 0
        ):
            raise VerificationLogError(
                "state_revision must be a non-negative integer"
            )
        normalized_ref = normalize_document_ref(
            self.root,
            document_path=document_path,
            document_ref=document_ref,
        )
        normalized_part = _normalize_part(part_ref)
        metrics_payload: Any = (
            dict(metrics)
            if isinstance(metrics, dict)
            else ({} if metrics is None else metrics)
        )
        if dedupe_key is not None:
            if not isinstance(dedupe_key, str) or not dedupe_key.strip():
                raise VerificationLogError("dedupe_key must be a non-empty string")
            if isinstance(metrics_payload, dict):
                metrics_payload["dedupe_key"] = dedupe_key.strip()
        validated_metrics = _validate_metrics(metrics_payload)
        validated_defects = _validate_defects(defects)

        entry = {
            "id": str(uuid4()),
            "created_at": _utc_timestamp(),
            "document_ref": normalized_ref,
            "part_ref": normalized_part,
            "state_revision": state_revision,
            "check_type": normalized_check,
            "status": normalized_status,
            "source": normalized_source,
            "summary": normalized_summary,
            "metrics": validated_metrics,
            "defects": validated_defects,
        }
        with self._lock:
            entries = self._load_entries()
            if dedupe_key is not None:
                target_key = dedupe_key.strip()
                for existing in entries:
                    if existing["metrics"].get("dedupe_key") == target_key:
                        return {
                            "record_status": "already_recorded",
                            "path": str(self.path),
                            "markdown_path": str(self.markdown_path),
                            **existing,
                            "entry_id": existing["id"],
                        }
            entries.append(entry)
            encoded = self._encode_entries(entries)
            if len(encoded) > self.max_bytes:
                raise VerificationLogError(
                    f"Appending would exceed the {self.max_bytes}-byte safety limit"
                )
            self._ensure_directory()
            self._write_atomic(self.path, encoded, mode=0o600)
            self._write_atomic(
                self.markdown_path,
                render_verification_log(entries).encode("utf-8"),
                mode=0o600,
            )
        return {
            "record_status": "recorded",
            "path": str(self.path),
            "markdown_path": str(self.markdown_path),
            **entry,
            "entry_id": entry["id"],
        }

    def ensure_scaffold(self) -> Path:
        """Create missing canonical verification files without replacing data."""
        with self._lock:
            self._validate_existing_paths()
            if self.path.exists() and self.markdown_path.exists():
                return self.path.parent
            entries = self._load_entries()
            self._ensure_directory()
            if not self.path.exists():
                self._write_atomic(
                    self.path,
                    self._encode_entries(entries),
                    mode=0o600,
                )
            if not self.markdown_path.exists():
                self._write_atomic(
                    self.markdown_path,
                    render_verification_log(entries).encode("utf-8"),
                    mode=0o600,
                )
            return self.path.parent

    @staticmethod
    def _query_timestamp(value: str | None, name: str) -> datetime | None:
        if value is None:
            return None
        try:
            return _parse_timestamp(value)
        except VerificationLogError as exc:
            raise VerificationLogError(
                f"{name} must be a valid ISO-8601 timestamp"
            ) from exc

    def _load_entries(self) -> list[dict[str, Any]]:
        self._validate_existing_paths()
        if not self.path.exists():
            return []
        data = self.path.read_bytes()
        if len(data) > self.max_bytes:
            raise VerificationLogError(
                f"Verification log exceeds the {self.max_bytes}-byte safety limit"
            )
        return self._decode_entries(data)

    def _encode_entries(self, entries: list[dict[str, Any]]) -> bytes:
        validated = [self._validate_entry(entry) for entry in entries]
        payload = {
            "schema_version": VERIFICATION_VERSION,
            "entries": validated,
        }
        return (
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        ).encode("utf-8")

    def _decode_entries(self, data: bytes) -> list[dict[str, Any]]:
        try:
            payload = json.loads(data)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise VerificationLogError(
                f"Invalid verification log JSON: {self.path}: {exc}"
            ) from exc
        if (
            not isinstance(payload, dict)
            or set(payload) != {"schema_version", "entries"}
            or payload["schema_version"] != VERIFICATION_VERSION
            or not isinstance(payload["entries"], list)
        ):
            raise VerificationLogError(
                "Verification log JSON does not match schema version 1"
            )
        entries: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for index, raw_entry in enumerate(payload["entries"]):
            try:
                entry = self._validate_entry(raw_entry)
            except VerificationLogError as exc:
                raise VerificationLogError(
                    f"Invalid verification log entry {index}: {exc}"
                ) from exc
            if entry["id"] in seen_ids:
                raise VerificationLogError(
                    "Verification log contains duplicate entry IDs"
                )
            seen_ids.add(entry["id"])
            entries.append(entry)
        return entries

    def _validate_entry(self, entry: Any) -> dict[str, Any]:
        if not isinstance(entry, dict) or set(entry) != _ENTRY_FIELDS:
            raise VerificationLogError(
                "verification log entry fields do not match the schema"
            )
        try:
            UUID(entry["id"])
        except (TypeError, ValueError) as exc:
            raise VerificationLogError("entry id must be a UUID") from exc
        _parse_timestamp(entry["created_at"])
        normalize_document_ref(self.root, document_ref=entry["document_ref"])
        part_ref = _normalize_part(entry["part_ref"])
        state_revision = entry["state_revision"]
        if state_revision is not None and (
            isinstance(state_revision, bool)
            or not isinstance(state_revision, int)
            or state_revision < 0
        ):
            raise VerificationLogError("entry state_revision must be non-negative int or null")
        if entry["check_type"] not in VERIFICATION_CHECK_TYPES:
            raise VerificationLogError("entry check_type is not supported")
        if entry["status"] not in VERIFICATION_STATUSES:
            raise VerificationLogError("entry status is not supported")
        if (
            not isinstance(entry["source"], str)
            or not entry["source"].strip()
            or len(entry["source"]) > DEFAULT_MAX_SOURCE_CHARACTERS
        ):
            raise VerificationLogError("entry source is invalid")
        _check_no_secrets_or_blobs(entry["source"], "source")
        if (
            not isinstance(entry["summary"], str)
            or not entry["summary"].strip()
            or len(entry["summary"]) > self.max_summary_characters
        ):
            raise VerificationLogError("entry summary is invalid")
        _check_no_secrets_or_blobs(entry["summary"], "summary")
        return {
            **entry,
            "part_ref": part_ref,
            "metrics": _validate_metrics(entry["metrics"]),
            "defects": _validate_defects(entry["defects"]),
        }

    def _write_atomic(self, path: Path, payload: bytes, *, mode: int) -> None:
        descriptor = -1
        temporary_path: Path | None = None
        try:
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=f".{path.name}.",
                suffix=".tmp",
                dir=path.parent,
            )
            temporary_path = Path(temporary_name)
            os.fchmod(descriptor, mode)
            with os.fdopen(descriptor, "wb") as stream:
                descriptor = -1
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_path, path)
            temporary_path = None
            os.chmod(path, mode)
        except OSError as exc:
            raise VerificationLogError(f"Cannot atomically write {path}: {exc}") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            if temporary_path is not None:
                with suppress(FileNotFoundError):
                    temporary_path.unlink()

    def _ensure_directory(self) -> None:
        directory = self.path.parent
        if directory.is_symlink():
            raise VerificationLogError(
                f"Verification log directory must not be a symlink: {directory}"
            )
        try:
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError as exc:
            raise VerificationLogError(
                f"Cannot create verification log directory {directory}: {exc}"
            ) from exc
        self._validate_existing_paths()
        if os.name != "nt":
            try:
                os.chmod(directory, 0o700)
            except OSError as exc:
                raise VerificationLogError(
                    f"Cannot restrict verification log directory {directory}: {exc}"
                ) from exc

    def _validate_existing_paths(self) -> None:
        directory = self.path.parent
        if directory.is_symlink():
            raise VerificationLogError(
                f"Verification log directory must not be a symlink: {directory}"
            )
        if directory.exists() and not directory.is_dir():
            raise VerificationLogError(
                f"Verification log path is not a directory: {directory}"
            )
        for path, label in (
            (self.path, "Verification log file"),
            (self.markdown_path, "Generated verification log file"),
        ):
            if path.is_symlink():
                raise VerificationLogError(f"{label} must not be a symlink: {path}")
            if path.exists() and not stat.S_ISREG(path.stat().st_mode):
                raise VerificationLogError(f"{label} is not a regular file: {path}")
