"""Project-local, transferable engineering memory."""

from __future__ import annotations

import os
import re
import stat
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

DEFAULT_MAX_PROJECT_MEMORY_BYTES = 1024 * 1024
DEFAULT_MAX_ENTRY_CHARACTERS = 8_000
PROJECT_MEMORY_RELATIVE_PATH = Path(".walter") / "project-memory.md"
PROJECT_MEMORY_CATEGORIES = frozenset(
    {"constraint", "decision", "note", "preference", "workflow"}
)

_HEADER = """# W.A.L.T.E.R. Project Memory

Durable, project-specific engineering context shared by engineers and AI tools.
Do not store secrets, credentials, transient chat history, or generated model
geometry here. The live FreeCAD document remains the source of truth for the
model.
"""
_SECRET_PATTERN = re.compile(
    r"(?ix)"
    r"-----BEGIN[ \t]+(?:RSA[ \t]+|EC[ \t]+|OPENSSH[ \t]+)?PRIVATE[ \t]+KEY-----"
    r"|(?:api[_ -]?key|authorization|credential|password|passwd|secret|token)"
    r"[ \t]*[:=][ \t]*\S+"
    r"|(?:AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,})"
)
_ENTRY_PATTERN = re.compile(
    r"<!-- walter-memory-entry: (?P<entry_id>[0-9a-f-]+) -->\n"
    r"## (?P<timestamp>[^|]+?) \| (?P<category>[a-z_]+)\n\n"
    r"(?P<content>.*?)(?=\n<!-- walter-memory-entry:|\Z)",
    re.DOTALL,
)


class ProjectMemoryError(ValueError):
    """Project memory could not be safely read or updated."""


def _utc_timestamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def default_project_root() -> Path:
    configured = os.environ.get("WALTER_PROJECT_ROOT")
    root = Path(configured).expanduser() if configured else Path.cwd()
    try:
        resolved = root.resolve(strict=True)
    except OSError as exc:
        raise ProjectMemoryError(f"Project memory root is unavailable: {root}: {exc}") from exc
    if not resolved.is_dir():
        raise ProjectMemoryError(f"Project memory root is not a directory: {resolved}")
    return resolved


class ProjectMemoryStore:
    """Append-only Markdown memory scoped to one project directory."""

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
        if not self.root.is_dir():
            raise ProjectMemoryError(f"Project memory root is not a directory: {self.root}")
        self.path = self.root / PROJECT_MEMORY_RELATIVE_PATH
        self.max_bytes = max_bytes
        self.max_entry_characters = max_entry_characters
        self._lock = threading.Lock()

    @classmethod
    def from_environment(cls) -> ProjectMemoryStore:
        return cls(default_project_root())

    def read(self) -> dict[str, Any]:
        with self._lock:
            self._validate_existing_paths()
            if not self.path.exists():
                return {
                    "exists": False,
                    "path": str(self.path),
                    "entry_count": 0,
                    "bytes": 0,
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
            try:
                content = data.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ProjectMemoryError("Project memory must be valid UTF-8") from exc
            return {
                "exists": True,
                "path": str(self.path),
                "entry_count": content.count("\n<!-- walter-memory-entry:"),
                "bytes": len(data),
                "content": content,
            }

    def query(
        self,
        *,
        categories: list[str] | None = None,
        contains: str | None = None,
        since: str | None = None,
        until: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Return bounded parsed memory entries without exposing the whole file."""
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ProjectMemoryError("offset must be a non-negative integer")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
            raise ProjectMemoryError("limit must be an integer from 1 to 200")
        if categories is not None and (
            not isinstance(categories, list)
            or not categories
            or len(categories) > len(PROJECT_MEMORY_CATEGORIES)
            or len(set(categories)) != len(categories)
            or any(
                not isinstance(category, str)
                or category not in PROJECT_MEMORY_CATEGORIES
                for category in categories
            )
        ):
            raise ProjectMemoryError(
                "categories must be a unique list of supported categories"
            )
        if contains is not None and (not isinstance(contains, str) or not contains):
            raise ProjectMemoryError("contains must be a non-empty string")
        since_time = self._parse_timestamp(since, "since")
        until_time = self._parse_timestamp(until, "until")
        if since_time is not None and until_time is not None and since_time > until_time:
            raise ProjectMemoryError("since must not be later than until")
        memory = self.read()
        entries = []
        for match in _ENTRY_PATTERN.finditer(memory["content"]):
            timestamp = match.group("timestamp").strip()
            timestamp_value = self._parse_timestamp(timestamp, "timestamp")
            category = match.group("category")
            content = match.group("content").strip()
            if categories is not None and category not in categories:
                continue
            if contains is not None and contains.casefold() not in content.casefold():
                continue
            if since_time is not None and timestamp_value < since_time:
                continue
            if until_time is not None and timestamp_value > until_time:
                continue
            entries.append(
                {
                    "entry_id": match.group("entry_id"),
                    "timestamp": timestamp,
                    "category": category,
                    "content": content,
                }
            )
        entries.reverse()
        page = entries[offset : offset + limit]
        return {
            "exists": bool(memory["exists"]),
            "path": memory["path"],
            "filters": {
                "categories": categories,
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

    @staticmethod
    def _parse_timestamp(value: str | None, name: str) -> datetime | None:
        if value is None:
            return None
        if not isinstance(value, str) or not value:
            raise ProjectMemoryError(f"{name} must be an ISO-8601 timestamp")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ProjectMemoryError(
                f"{name} must be a valid ISO-8601 timestamp"
            ) from exc
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def append(self, category: str, content: str) -> dict[str, Any]:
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
        if _SECRET_PATTERN.search(normalized_content):
            raise ProjectMemoryError(
                "content appears to contain a secret; store no credentials or tokens "
                "in project memory"
            )

        entry_id = str(uuid4())
        timestamp = _utc_timestamp()
        entry = (
            f"\n<!-- walter-memory-entry: {entry_id} -->\n"
            f"## {timestamp} | {normalized_category}\n\n"
            f"{normalized_content}\n"
        ).encode()

        with self._lock:
            self._ensure_directory()
            self._validate_existing_paths()
            current_size = self.path.stat().st_size if self.path.exists() else 0
            payload = (
                entry
                if current_size
                else (_HEADER.encode("utf-8") + entry.lstrip(b"\n"))
            )
            if current_size + len(payload) > self.max_bytes:
                raise ProjectMemoryError(
                    f"Appending would exceed the {self.max_bytes}-byte safety limit"
                )
            try:
                descriptor = os.open(
                    self.path,
                    os.O_APPEND | os.O_CREAT | os.O_WRONLY,
                    0o644,
                )
                try:
                    os.write(descriptor, payload)
                    if os.name != "nt":
                        os.fchmod(descriptor, 0o644)
                finally:
                    os.close(descriptor)
            except OSError as exc:
                raise ProjectMemoryError(
                    f"Cannot append to project memory {self.path}: {exc}"
                ) from exc

        return {
            "status": "appended",
            "path": str(self.path),
            "entry_id": entry_id,
            "timestamp": timestamp,
            "category": normalized_category,
        }

    def _ensure_directory(self) -> None:
        directory = self.path.parent
        if directory.is_symlink():
            raise ProjectMemoryError(
                f"Project memory directory must not be a symlink: {directory}"
            )
        try:
            directory.mkdir(mode=0o755, parents=True, exist_ok=True)
        except OSError as exc:
            raise ProjectMemoryError(
                f"Cannot create project memory directory {directory}: {exc}"
            ) from exc
        if not directory.is_dir():
            raise ProjectMemoryError(f"Project memory path is not a directory: {directory}")

    def _validate_existing_paths(self) -> None:
        directory = self.path.parent
        if directory.is_symlink():
            raise ProjectMemoryError(
                f"Project memory directory must not be a symlink: {directory}"
            )
        if directory.exists() and not directory.is_dir():
            raise ProjectMemoryError(f"Project memory path is not a directory: {directory}")
        if self.path.is_symlink():
            raise ProjectMemoryError(f"Project memory file must not be a symlink: {self.path}")
        if self.path.exists() and not stat.S_ISREG(self.path.stat().st_mode):
            raise ProjectMemoryError(f"Project memory is not a regular file: {self.path}")
