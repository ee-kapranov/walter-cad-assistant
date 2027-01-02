"""Visible project-local decision log for multi-file FreeCAD projects."""

from __future__ import annotations

import json
import os
import re
import stat
import tempfile
import threading
import time
from collections.abc import Mapping, Sequence
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from walter_bridge.project import normalize_document_ref, resolve_project_root

DEFAULT_MAX_PROJECT_MEMORY_BYTES = 1024 * 1024
DEFAULT_MAX_ENTRY_CHARACTERS = 8_000
DEFAULT_MAX_PART_REF_CHARACTERS = 160
PROJECT_MEMORY_DIRECTORY = "walter_docs"
PROJECT_MEMORY_FILENAME = "decisions.json"
PROJECT_MEMORY_MARKDOWN_FILENAME = "DECISIONS.md"
LEGACY_PROJECT_MEMORY_DIRECTORY = ".walter"
LEGACY_PROJECT_MEMORY_FILENAME = "project_memory.json"
LEGACY_PROJECT_MEMORY_MARKDOWN_FILENAME = "MEMORY.md"
PROJECT_MEMORY_CATEGORIES = frozenset(
    {"constraint", "decision", "note", "preference", "workflow"}
)
PROJECT_MEMORY_STATUSES = frozenset({"active", "superseded"})
PROJECT_MEMORY_VERSION = 2

_SECRET_PATTERN = re.compile(
    r"(?ix)"
    r"-----BEGIN[ \t]+(?:RSA[ \t]+|EC[ \t]+|OPENSSH[ \t]+)?PRIVATE[ \t]+KEY-----"
    r"|(?:api[_ -]?key|authorization|credential|password|passwd|secret|token)"
    r"[ \t]*[:=][ \t]*\S+"
    r"|(?:AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,})"
)
_DAG_GEOMETRY_PATTERN = re.compile(
    r"\b(?:Body|Sketch|Pad|Pocket|Fillet|Chamfer|DatumPlane|SubShapeBinder)\d+\b"
)
_CONTROL_CHAR_PATTERN = re.compile(r"[\x00-\x1f\x7f]")
_V1_ENTRY_FIELDS = {
    "id",
    "category",
    "content",
    "created_at",
    "document_ref",
}
_ENTRY_FIELDS = _V1_ENTRY_FIELDS | {
    "part_ref",
    "status",
    "supersedes",
}


class ProjectMemoryError(ValueError):
    """Project memory could not be safely read or updated."""


def _utc_timestamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def default_project_root() -> Path:
    configured = os.environ.get("WALTER_PROJECT_ROOT")
    return (
        Path(configured).expanduser().resolve()
        if configured
        else Path.cwd().resolve()
    )


def _parse_timestamp(value: Any) -> datetime:
    if not isinstance(value, str) or not value:
        raise ProjectMemoryError("entry created_at must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ProjectMemoryError("entry created_at must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def normalize_part_ref(part_ref: str | None) -> str:
    """Validate and normalize a part, body, or subsystem scope identifier."""
    if part_ref is None:
        return "*"
    if not isinstance(part_ref, str):
        raise ProjectMemoryError("part_ref must be a string")
    normalized = part_ref.strip()
    if not normalized or normalized == "*":
        return "*"
    if len(normalized) > DEFAULT_MAX_PART_REF_CHARACTERS:
        raise ProjectMemoryError(
            f"part_ref exceeds the {DEFAULT_MAX_PART_REF_CHARACTERS}-character limit"
        )
    if _CONTROL_CHAR_PATTERN.search(normalized):
        raise ProjectMemoryError("part_ref must not contain control characters")
    if "\\" in normalized:
        raise ProjectMemoryError("part_ref must use POSIX separators")
    if normalized.startswith("/") or normalized.endswith("/"):
        raise ProjectMemoryError("part_ref must not start or end with '/'")
    segments = normalized.split("/")
    if any(segment in {"", ".", ".."} for segment in segments):
        raise ProjectMemoryError("part_ref must not contain empty or traversal segments")
    if _SECRET_PATTERN.search(normalized):
        raise ProjectMemoryError("part_ref must not contain secrets")
    return normalized


def render_project_memory(entries: list[dict[str, Any]]) -> str:
    """Render canonical decision entries into a grouped, readable Markdown log."""
    project_wide = [
        entry
        for entry in entries
        if entry["document_ref"] == "*" and entry.get("part_ref", "*") == "*"
    ]
    project_parts: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        part_ref = entry.get("part_ref", "*")
        if entry["document_ref"] == "*" and part_ref != "*":
            project_parts.setdefault(part_ref, []).append(entry)

    per_file: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for entry in entries:
        if entry["document_ref"] != "*":
            part_ref = entry.get("part_ref", "*")
            per_file.setdefault(entry["document_ref"], {}).setdefault(
                part_ref, []
            ).append(entry)

    lines = [
        "# W.A.L.T.E.R. Project Decision Log",
        "",
        "> Canonical data lives in `walter_docs/decisions.json`. The live "
        "FreeCAD DAG remains the sole source of truth for geometry and feature "
        "trees. Put engineer-authored freeform notes in separate `.md` files, "
        "such as `notes.md`; this generated file excludes them.",
        "",
        "## Project-Wide Decisions",
        "",
    ]
    if project_wide:
        for entry in project_wide:
            lines.extend(_render_entry(entry))
    else:
        lines.extend(["_No project-wide decisions recorded._", ""])

    if project_parts:
        lines.extend(["## Project-Wide Part / Subsystem Decisions", ""])
        for part_ref in sorted(project_parts):
            lines.extend([f"### Part / Scope: `{part_ref}`", ""])
            for entry in project_parts[part_ref]:
                lines.extend(_render_entry(entry))

    lines.extend(["## Per-File & Per-Part Decisions", ""])
    if per_file:
        for document_ref in sorted(per_file):
            lines.extend([f"### `{document_ref}`", ""])
            parts_map = per_file[document_ref]
            if "*" in parts_map:
                for entry in parts_map["*"]:
                    lines.extend(_render_entry(entry))
            for part_ref in sorted(key for key in parts_map if key != "*"):
                lines.extend([f"#### Part / Scope: `{part_ref}`", ""])
                for entry in parts_map[part_ref]:
                    lines.extend(_render_entry(entry))
    else:
        lines.extend(["_No per-file decisions recorded._", ""])
    return "\n".join(lines).rstrip() + "\n"


def _render_entry(entry: dict[str, Any]) -> list[str]:
    status = entry.get("status", "active")
    badge = " [superseded]" if status == "superseded" else ""
    heading_level = (
        "#####"
        if entry["document_ref"] != "*" and entry.get("part_ref", "*") != "*"
        else "####"
    )
    lines = [
        f"{heading_level} {entry['category']}{badge} — {entry['created_at']}",
        "",
        entry["content"],
        "",
    ]
    supersedes = entry.get("supersedes")
    if supersedes:
        lines.extend([f"Supersedes: `{supersedes}`", ""])
    lines.extend([f"<!-- walter-memory-entry: {entry['id']} -->", ""])
    return lines


class ProjectMemoryStore:
    """Schema-validated JSON decision log with a generated visible Markdown view."""

    def __init__(
        self,
        root: Path,
        *,
        max_bytes: int = DEFAULT_MAX_PROJECT_MEMORY_BYTES,
        max_entry_characters: int = DEFAULT_MAX_ENTRY_CHARACTERS,
    ) -> None:
        if max_bytes <= 0:
            raise ValueError("max_bytes must be greater than zero")
        if max_entry_characters <= 0:
            raise ValueError("max_entry_characters must be greater than zero")
        self.root = root.expanduser().resolve()
        self.path = self.root / PROJECT_MEMORY_DIRECTORY / PROJECT_MEMORY_FILENAME
        self.markdown_path = (
            self.root / PROJECT_MEMORY_DIRECTORY / PROJECT_MEMORY_MARKDOWN_FILENAME
        )
        self.legacy_path = (
            self.root / LEGACY_PROJECT_MEMORY_DIRECTORY / LEGACY_PROJECT_MEMORY_FILENAME
        )
        self.max_bytes = max_bytes
        self.max_entry_characters = max_entry_characters
        self._lock = threading.Lock()

    @classmethod
    def from_environment(cls) -> ProjectMemoryStore:
        return cls(default_project_root())

    @classmethod
    def for_document(cls, document_path: str | Path) -> ProjectMemoryStore:
        if not isinstance(document_path, (str, Path)) or (
            isinstance(document_path, str) and not document_path.strip()
        ):
            raise ProjectMemoryError(
                "document_path must identify a saved project document"
            )
        return cls(resolve_project_root(document_path))

    def read(self) -> dict[str, Any]:
        with self._lock:
            self._validate_existing_paths()
            source_path = self._resolve_read_path()
            if source_path is None:
                return {
                    "exists": False,
                    "path": str(self.path),
                    "markdown_path": str(self.markdown_path),
                    "entry_count": 0,
                    "bytes": 0,
                    "entries": [],
                    "content": "",
                }
            try:
                data = source_path.read_bytes()
            except OSError as exc:
                raise ProjectMemoryError(
                    f"Cannot read project memory {source_path}: {exc}"
                ) from exc
            if len(data) > self.max_bytes:
                raise ProjectMemoryError(
                    f"Project memory exceeds the {self.max_bytes}-byte safety limit"
                )
            entries = self._decode_entries(data)
            result: dict[str, Any] = {
                "exists": True,
                "path": str(self.path),
                "markdown_path": str(self.markdown_path),
                "entry_count": len(entries),
                "bytes": len(data),
                "entries": entries,
                "content": render_project_memory(entries),
            }
            if source_path == self.legacy_path:
                result["legacy_source"] = str(self.legacy_path)
            return result

    def query(
        self,
        *,
        categories: list[str] | None = None,
        contains: str | None = None,
        since: str | None = None,
        until: str | None = None,
        document_ref: str | None = None,
        part_ref: str | None = None,
        status: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ProjectMemoryError("offset must be a non-negative integer")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
            raise ProjectMemoryError("limit must be an integer from 1 to 200")
        if categories is not None and (
            not isinstance(categories, list)
            or not categories
            or len(set(categories)) != len(categories)
            or any(category not in PROJECT_MEMORY_CATEGORIES for category in categories)
        ):
            raise ProjectMemoryError(
                "categories must be a unique list of supported categories"
            )
        if status is not None and status not in PROJECT_MEMORY_STATUSES:
            expected = ", ".join(sorted(PROJECT_MEMORY_STATUSES))
            raise ProjectMemoryError(f"status must be one of: {expected}")
        if contains is not None and (not isinstance(contains, str) or not contains):
            raise ProjectMemoryError("contains must be a non-empty string")
        since_time = self._query_timestamp(since, "since")
        until_time = self._query_timestamp(until, "until")
        if since_time is not None and until_time is not None and since_time > until_time:
            raise ProjectMemoryError("since must not be later than until")
        normalized_ref = (
            normalize_document_ref(self.root, document_ref=document_ref)
            if document_ref is not None
            else None
        )
        normalized_part = (
            normalize_part_ref(part_ref) if part_ref is not None else None
        )
        snapshot = self.read()
        entries = []
        for entry in snapshot["entries"]:
            created_at = _parse_timestamp(entry["created_at"])
            if categories is not None and entry["category"] not in categories:
                continue
            if status is not None and entry.get("status", "active") != status:
                continue
            if normalized_ref is not None and entry["document_ref"] != normalized_ref:
                continue
            if normalized_part is not None and entry.get("part_ref", "*") != normalized_part:
                continue
            if contains is not None and contains.casefold() not in entry["content"].casefold():
                continue
            if since_time is not None and created_at < since_time:
                continue
            if until_time is not None and created_at > until_time:
                continue
            entries.append(entry)
        entries.sort(key=lambda entry: (entry["created_at"], entry["id"]), reverse=True)
        page = entries[offset : offset + limit]
        return {
            "exists": bool(snapshot["exists"]),
            "path": str(self.path),
            "filters": {
                "categories": categories,
                "contains": contains,
                "since": since,
                "until": until,
                "document_ref": normalized_ref,
                "part_ref": normalized_part,
                "status": status,
            },
            "total_count": len(entries),
            "returned_count": len(page),
            "offset": offset,
            "limit": limit,
            "entries": page,
        }

    @staticmethod
    def _query_timestamp(value: str | None, name: str) -> datetime | None:
        if value is None:
            return None
        try:
            return _parse_timestamp(value)
        except ProjectMemoryError as exc:
            raise ProjectMemoryError(f"{name} must be a valid ISO-8601 timestamp") from exc

    def _build_entry(
        self,
        category: str,
        content: str,
        *,
        document_path: str | Path | None = None,
        document_ref: str | None = None,
        part_ref: str | None = None,
        supersedes: str | None = None,
    ) -> dict[str, Any]:
        normalized_category = category.strip().casefold()
        normalized_content = content.strip()
        if normalized_category not in PROJECT_MEMORY_CATEGORIES:
            expected = ", ".join(sorted(PROJECT_MEMORY_CATEGORIES))
            raise ProjectMemoryError(f"category must be one of: {expected}")
        if not normalized_content:
            raise ProjectMemoryError("content must not be empty")
        if len(normalized_content) > self.max_entry_characters:
            raise ProjectMemoryError(
                f"content exceeds the {self.max_entry_characters}-character limit"
            )
        if _DAG_GEOMETRY_PATTERN.search(normalized_content):
            raise ProjectMemoryError(
                "project memory stores non-DAG intent only; keep numbered "
                "FreeCAD feature-tree object IDs in part_ref or the live document"
            )
        if _SECRET_PATTERN.search(normalized_content):
            raise ProjectMemoryError(
                "content appears to contain a secret; store no credentials or tokens "
                "in project memory"
            )
        normalized_ref = normalize_document_ref(
            self.root,
            document_path=document_path,
            document_ref=document_ref,
        )
        normalized_part = normalize_part_ref(part_ref)
        normalized_supersedes = self._validate_supersedes(supersedes)
        return {
            "id": str(uuid4()),
            "category": normalized_category,
            "content": normalized_content,
            "created_at": _utc_timestamp(),
            "document_ref": normalized_ref,
            "part_ref": normalized_part,
            "status": "active",
            "supersedes": normalized_supersedes,
        }

    def append(
        self,
        category: str,
        content: str,
        *,
        document_path: str | Path | None = None,
        document_ref: str | None = None,
        part_ref: str | None = None,
        supersedes: str | None = None,
    ) -> dict[str, Any]:
        entry = self._build_entry(
            category,
            content,
            document_path=document_path,
            document_ref=document_ref,
            part_ref=part_ref,
            supersedes=supersedes,
        )
        normalized_supersedes = entry["supersedes"]
        with self._lock:
            entries = self._load_entries()
            if normalized_supersedes is not None:
                matched = False
                for existing in entries:
                    if existing["id"] == normalized_supersedes:
                        existing["status"] = "superseded"
                        matched = True
                        break
                if not matched:
                    raise ProjectMemoryError(
                        f"supersedes entry ID not found: {normalized_supersedes}"
                    )
            entries.append(entry)
            encoded = self._encode_entries(entries)
            if len(encoded) > self.max_bytes:
                raise ProjectMemoryError(
                    f"Appending would exceed the {self.max_bytes}-byte safety limit"
                )
            self._ensure_directory()
            self._write_atomic(self.path, encoded, mode=0o600)
            self._write_atomic(
                self.markdown_path,
                render_project_memory(entries).encode("utf-8"),
                mode=0o600,
            )
        return {
            **entry,
            "status": "appended",
            "entry_status": entry["status"],
            "path": str(self.path),
            "markdown_path": str(self.markdown_path),
            "entry_id": entry["id"],
            "timestamp": entry["created_at"],
        }

    def append_many(
        self,
        items: Sequence[Mapping[str, Any]],
        *,
        document_path: str | Path | None = None,
        default_document_ref: str | None = None,
    ) -> dict[str, Any]:
        """Atomically validate and append a batch of entries (1..50) in one write."""
        if not items:
            raise ProjectMemoryError("entries must contain at least 1 item")
        if len(items) > 50:
            raise ProjectMemoryError("entries must contain at most 50 items")
        created: list[dict[str, Any]] = []
        for idx, raw in enumerate(items):
            if not isinstance(raw, Mapping):
                raise ProjectMemoryError(f"entries[{idx}] must be an object")
            category = raw.get("category")
            content = raw.get("content")
            if not isinstance(category, str) or not isinstance(content, str):
                raise ProjectMemoryError(
                    f"entries[{idx}] requires string category and content"
                )
            item_ref = raw.get("document_ref")
            created.append(
                self._build_entry(
                    category,
                    content,
                    document_path=document_path,
                    document_ref=item_ref if item_ref is not None else default_document_ref,
                    part_ref=raw.get("part_ref"),
                    supersedes=raw.get("supersedes"),
                )
            )
        with self._lock:
            entries = self._load_entries()
            by_id = {existing["id"]: existing for existing in entries}
            for entry in created:
                target_id = entry["supersedes"]
                if target_id is not None:
                    if target_id not in by_id:
                        raise ProjectMemoryError(
                            f"supersedes entry ID not found: {target_id}"
                        )
                    by_id[target_id]["status"] = "superseded"
                entries.append(entry)
                by_id[entry["id"]] = entry
            encoded = self._encode_entries(entries)
            if len(encoded) > self.max_bytes:
                raise ProjectMemoryError(
                    f"Appending batch would exceed the {self.max_bytes}-byte safety limit"
                )
            self._ensure_directory()
            self._write_atomic(self.path, encoded, mode=0o600)
            self._write_atomic(
                self.markdown_path,
                render_project_memory(entries).encode("utf-8"),
                mode=0o600,
            )
        return {
            "status": "appended",
            "appended_count": len(created),
            "entries": created,
            "entry_ids": [entry["id"] for entry in created],
            "path": str(self.path),
            "markdown_path": str(self.markdown_path),
        }

    def ensure_scaffold(self) -> Path:
        """Create missing canonical decision-log files without replacing existing data."""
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
                    render_project_memory(entries).encode("utf-8"),
                    mode=0o600,
                )
            return self.path.parent

    @staticmethod
    def _validate_supersedes(value: str | None) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise ProjectMemoryError("supersedes must be a valid UUID string")
        normalized = value.strip()
        try:
            UUID(normalized)
        except ValueError as exc:
            raise ProjectMemoryError("supersedes must be a valid UUID string") from exc
        return normalized

    def _resolve_read_path(self) -> Path | None:
        if self.path.exists():
            return self.path
        if self._legacy_path_valid_if_present():
            return self.legacy_path
        return None

    def _legacy_path_valid_if_present(self) -> bool:
        legacy_dir = self.legacy_path.parent
        if legacy_dir.is_symlink():
            raise ProjectMemoryError(
                f"Legacy project memory directory must not be a symlink: {legacy_dir}"
            )
        if not legacy_dir.exists():
            return False
        if not legacy_dir.is_dir():
            raise ProjectMemoryError(
                f"Legacy project memory path is not a directory: {legacy_dir}"
            )
        if self.legacy_path.is_symlink():
            raise ProjectMemoryError(
                f"Legacy project memory file must not be a symlink: {self.legacy_path}"
            )
        if not self.legacy_path.exists():
            return False
        if not stat.S_ISREG(self.legacy_path.stat().st_mode):
            raise ProjectMemoryError(
                f"Legacy project memory file is not a regular file: {self.legacy_path}"
            )
        return True

    def _load_entries(self) -> list[dict[str, Any]]:
        self._validate_existing_paths()
        source_path = self._resolve_read_path()
        if source_path is None:
            return []
        data = source_path.read_bytes()
        if len(data) > self.max_bytes:
            raise ProjectMemoryError(
                f"Project memory exceeds the {self.max_bytes}-byte safety limit"
            )
        return self._decode_entries(data)

    def _encode_entries(self, entries: list[dict[str, Any]]) -> bytes:
        normalized = [self._validate_entry(entry) for entry in entries]
        payload = {
            "schema_version": PROJECT_MEMORY_VERSION,
            "entries": normalized,
        }
        return (
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        ).encode("utf-8")

    def _decode_entries(self, data: bytes) -> list[dict[str, Any]]:
        try:
            payload = json.loads(data)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProjectMemoryError(
                f"Invalid project memory JSON: {self.path}: {exc}"
            ) from exc
        if (
            not isinstance(payload, dict)
            or set(payload) != {"schema_version", "entries"}
            or payload["schema_version"] not in {1, PROJECT_MEMORY_VERSION}
            or not isinstance(payload["entries"], list)
        ):
            raise ProjectMemoryError(
                "Project memory JSON does not match schema version 1 or 2"
            )
        schema_version = payload["schema_version"]
        entries: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for index, raw_entry in enumerate(payload["entries"]):
            try:
                entry = self._validate_entry(raw_entry, schema_version=schema_version)
            except ProjectMemoryError as exc:
                raise ProjectMemoryError(
                    f"Invalid project memory entry {index}: {exc}"
                ) from exc
            if entry["id"] in seen_ids:
                raise ProjectMemoryError("Project memory contains duplicate entry IDs")
            seen_ids.add(entry["id"])
            entries.append(entry)
        return entries

    def _validate_entry(
        self,
        entry: Any,
        *,
        schema_version: int = PROJECT_MEMORY_VERSION,
    ) -> dict[str, Any]:
        if not isinstance(entry, dict):
            raise ProjectMemoryError("project memory entry must be an object")
        keys = set(entry)
        if schema_version == 1 and keys == _V1_ENTRY_FIELDS:
            normalized_entry = {
                **entry,
                "part_ref": "*",
                "status": "active",
                "supersedes": None,
            }
        elif keys == _ENTRY_FIELDS:
            normalized_entry = dict(entry)
        elif keys == _V1_ENTRY_FIELDS:
            normalized_entry = {
                **entry,
                "part_ref": "*",
                "status": "active",
                "supersedes": None,
            }
        else:
            raise ProjectMemoryError("project memory entry fields do not match the schema")
        try:
            UUID(normalized_entry["id"])
        except (TypeError, ValueError) as exc:
            raise ProjectMemoryError("entry id must be a UUID") from exc
        if normalized_entry["category"] not in PROJECT_MEMORY_CATEGORIES:
            raise ProjectMemoryError("entry category is not supported")
        if (
            not isinstance(normalized_entry["content"], str)
            or not normalized_entry["content"].strip()
            or len(normalized_entry["content"]) > self.max_entry_characters
        ):
            raise ProjectMemoryError("entry content is invalid")
        if _SECRET_PATTERN.search(normalized_entry["content"]):
            raise ProjectMemoryError("entry content appears to contain a secret")
        if _DAG_GEOMETRY_PATTERN.search(normalized_entry["content"]):
            raise ProjectMemoryError(
                "project memory must not contain numbered FreeCAD feature-tree "
                "object IDs; use part_ref instead"
            )
        _parse_timestamp(normalized_entry["created_at"])
        normalize_document_ref(self.root, document_ref=normalized_entry["document_ref"])
        normalized_entry["part_ref"] = normalize_part_ref(normalized_entry["part_ref"])
        if normalized_entry["status"] not in PROJECT_MEMORY_STATUSES:
            raise ProjectMemoryError("entry status is not supported")
        normalized_entry["supersedes"] = self._validate_supersedes(
            normalized_entry["supersedes"]
        )
        return normalized_entry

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
            raise ProjectMemoryError(f"Cannot atomically write {path}: {exc}") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            if temporary_path is not None:
                with suppress(FileNotFoundError):
                    temporary_path.unlink()

    def _ensure_directory(self) -> None:
        directory = self.path.parent
        if directory.is_symlink():
            raise ProjectMemoryError(
                f"Project memory directory must not be a symlink: {directory}"
            )
        try:
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError as exc:
            raise ProjectMemoryError(
                f"Cannot create project memory directory {directory}: {exc}"
            ) from exc
        self._validate_existing_paths()
        if os.name != "nt":
            try:
                os.chmod(directory, 0o700)
            except OSError as exc:
                raise ProjectMemoryError(
                    f"Cannot restrict project memory directory {directory}: {exc}"
                ) from exc

    def _validate_existing_paths(self) -> None:
        directory = self.path.parent
        if directory.is_symlink():
            raise ProjectMemoryError(
                f"Project memory directory must not be a symlink: {directory}"
            )
        if directory.exists() and not directory.is_dir():
            raise ProjectMemoryError(f"Project memory path is not a directory: {directory}")
        for path, label in (
            (self.path, "Project memory file"),
            (self.markdown_path, "Generated project memory file"),
        ):
            if path.is_symlink():
                raise ProjectMemoryError(f"{label} must not be a symlink: {path}")
            if path.exists() and not stat.S_ISREG(path.stat().st_mode):
                raise ProjectMemoryError(f"{label} is not a regular file: {path}")
