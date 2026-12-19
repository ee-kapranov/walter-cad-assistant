"""Visible project-local engineering intent for multi-file FreeCAD projects."""

from __future__ import annotations

import json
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

DEFAULT_MAX_PROJECT_MEMORY_BYTES = 1024 * 1024
DEFAULT_MAX_ENTRY_CHARACTERS = 8_000
PROJECT_MEMORY_DIRECTORY = "walter_docs"
PROJECT_MEMORY_FILENAME = "project_memory.json"
PROJECT_MEMORY_MARKDOWN_FILENAME = "MEMORY.md"
PROJECT_MEMORY_CATEGORIES = frozenset(
    {"constraint", "decision", "note", "preference", "workflow"}
)
PROJECT_MEMORY_VERSION = 1

_SECRET_PATTERN = re.compile(
    r"(?ix)"
    r"-----BEGIN[ \t]+(?:RSA[ \t]+|EC[ \t]+|OPENSSH[ \t]+)?PRIVATE[ \t]+KEY-----"
    r"|(?:api[_ -]?key|authorization|credential|password|passwd|secret|token)"
    r"[ \t]*[:=][ \t]*\S+"
    r"|(?:AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,})"
)
_DAG_GEOMETRY_PATTERN = re.compile(
    r"(?ix)"
    r"\b\d+(?:[.,]\d+)?\s*(?:mm|cm|m|in(?:ch(?:es)?)?|deg(?:ree)?s?|°)\b"
    r"|\b(?:Body\d*|Sketch\d*|Pad\d*|Pocket\d*|Fillet\d*)\b"
)
_ENTRY_FIELDS = {
    "id",
    "category",
    "content",
    "created_at",
    "document_ref",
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


def render_project_memory(entries: list[dict[str, Any]]) -> str:
    """Render canonical memory entries into a readable, grouped Markdown file."""
    project_entries = [entry for entry in entries if entry["document_ref"] == "*"]
    grouped: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        if entry["document_ref"] != "*":
            grouped.setdefault(entry["document_ref"], []).append(entry)
    lines = [
        "# W.A.L.T.E.R. Project Memory",
        "",
        "> Canonical data lives in `walter_docs/project_memory.json`. The live "
        "FreeCAD DAG remains the sole source of truth for geometry and feature "
        "trees. Put engineer-authored freeform notes in separate `.md` files, "
        "such as `notes.md`; this generated file excludes them.",
        "",
        "## Project-Wide Decisions",
        "",
    ]
    if project_entries:
        for entry in project_entries:
            lines.extend(_render_entry(entry))
    else:
        lines.extend(["_No project-wide decisions recorded._", ""])
    lines.extend(["## Per-File Decisions", ""])
    if grouped:
        for document_ref in sorted(grouped):
            lines.extend([f"### `{document_ref}`", ""])
            for entry in grouped[document_ref]:
                lines.extend(_render_entry(entry))
    else:
        lines.extend(["_No per-file decisions recorded._", ""])
    return "\n".join(lines).rstrip() + "\n"


def _render_entry(entry: dict[str, Any]) -> list[str]:
    return [
        f"#### {entry['category']} — {entry['created_at']}",
        "",
        entry["content"],
        "",
        f"<!-- walter-memory-entry: {entry['id']} -->",
        "",
    ]


class ProjectMemoryStore:
    """Schema-validated JSON memory with a generated visible Markdown view."""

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
        self.markdown_path = self.root / PROJECT_MEMORY_DIRECTORY / PROJECT_MEMORY_MARKDOWN_FILENAME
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
            if not self.path.exists():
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
                data = self.path.read_bytes()
            except OSError as exc:
                raise ProjectMemoryError(f"Cannot read project memory {self.path}: {exc}") from exc
            if len(data) > self.max_bytes:
                raise ProjectMemoryError(
                    f"Project memory exceeds the {self.max_bytes}-byte safety limit"
                )
            entries = self._decode_entries(data)
            return {
                "exists": True,
                "path": str(self.path),
                "markdown_path": str(self.markdown_path),
                "entry_count": len(entries),
                "bytes": len(data),
                "entries": entries,
                "content": render_project_memory(entries),
            }

    def query(
        self,
        *,
        categories: list[str] | None = None,
        contains: str | None = None,
        since: str | None = None,
        until: str | None = None,
        document_ref: str | None = None,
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
        entries = []
        for entry in self.read()["entries"]:
            created_at = _parse_timestamp(entry["created_at"])
            if categories is not None and entry["category"] not in categories:
                continue
            if normalized_ref is not None and entry["document_ref"] != normalized_ref:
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
            "exists": self.path.exists(),
            "path": str(self.path),
            "filters": {
                "categories": categories,
                "contains": contains,
                "since": since,
                "until": until,
                "document_ref": normalized_ref,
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

    def append(
        self,
        category: str,
        content: str,
        *,
        document_path: str | Path | None = None,
        document_ref: str | None = None,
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
                "project memory stores non-DAG intent only; keep dimensions and "
                "feature-tree objects in the live FreeCAD document"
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
        entry = {
            "id": str(uuid4()),
            "category": normalized_category,
            "content": normalized_content,
            "created_at": _utc_timestamp(),
            "document_ref": normalized_ref,
        }
        with self._lock:
            entries = self._load_entries()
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
            "status": "appended",
            "path": str(self.path),
            "markdown_path": str(self.markdown_path),
            **entry,
            "entry_id": entry["id"],
            "timestamp": entry["created_at"],
        }

    def ensure_scaffold(self) -> Path:
        """Create missing canonical memory files without replacing existing data."""
        with self._lock:
            self._validate_existing_paths()
            if self.path.exists() and self.markdown_path.exists():
                return self.path.parent
            entries = self._load_entries()
            self._ensure_directory()
            if not self.path.exists():
                self._write_atomic(
                    self.path,
                    self._encode_entries([]),
                    mode=0o600,
                )
            if not self.markdown_path.exists():
                self._write_atomic(
                    self.markdown_path,
                    render_project_memory(entries).encode("utf-8"),
                    mode=0o600,
                )
            return self.path.parent

    def _load_entries(self) -> list[dict[str, Any]]:
        self._validate_existing_paths()
        if not self.path.exists():
            return []
        return self._decode_entries(self.path.read_bytes())

    def _encode_entries(self, entries: list[dict[str, Any]]) -> bytes:
        for entry in entries:
            self._validate_entry(entry)
        payload = {
            "schema_version": PROJECT_MEMORY_VERSION,
            "entries": entries,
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
            or payload["schema_version"] != PROJECT_MEMORY_VERSION
            or not isinstance(payload["entries"], list)
        ):
            raise ProjectMemoryError("Project memory JSON does not match schema version 1")
        entries = payload["entries"]
        seen_ids: set[str] = set()
        for index, entry in enumerate(entries):
            try:
                self._validate_entry(entry)
            except ProjectMemoryError as exc:
                raise ProjectMemoryError(f"Invalid project memory entry {index}: {exc}") from exc
            if entry["id"] in seen_ids:
                raise ProjectMemoryError("Project memory contains duplicate entry IDs")
            seen_ids.add(entry["id"])
        return entries

    def _validate_entry(self, entry: Any) -> None:
        if not isinstance(entry, dict) or set(entry) != _ENTRY_FIELDS:
            raise ProjectMemoryError("project memory entry fields do not match the schema")
        try:
            UUID(entry["id"])
        except (TypeError, ValueError) as exc:
            raise ProjectMemoryError("entry id must be a UUID") from exc
        if entry["category"] not in PROJECT_MEMORY_CATEGORIES:
            raise ProjectMemoryError("entry category is not supported")
        if (
            not isinstance(entry["content"], str)
            or not entry["content"].strip()
            or len(entry["content"]) > self.max_entry_characters
        ):
            raise ProjectMemoryError("entry content is invalid")
        if _SECRET_PATTERN.search(entry["content"]):
            raise ProjectMemoryError("entry content appears to contain a secret")
        if _DAG_GEOMETRY_PATTERN.search(entry["content"]):
            raise ProjectMemoryError(
                "project memory must not contain DAG geometry dimensions or feature-tree names"
            )
        _parse_timestamp(entry["created_at"])
        normalize_document_ref(self.root, document_ref=entry["document_ref"])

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
