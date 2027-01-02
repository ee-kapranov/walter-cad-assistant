"""Canonical per-project cross-session and cross-agent handoff store."""

from __future__ import annotations

import json
import os
import re
import stat
import tempfile
import threading
import time
from contextlib import suppress
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from walter_bridge.project import normalize_document_ref, resolve_project_root
from walter_mcp.project_memory import default_project_root

HANDOFF_DIRECTORY = "walter_docs"
HANDOFF_FILENAME = "handoff.json"
HANDOFF_MARKDOWN_FILENAME = "HANDOFF.md"
HANDOFF_VERSION = 1
DEFAULT_MAX_HANDOFF_BYTES = 512 * 1024
DEFAULT_MAX_HISTORY = 10
DEFAULT_MAX_TEXT_CHARS = 2_000
DEFAULT_MAX_LIST_ITEM_CHARS = 500
DEFAULT_MAX_LIST_ITEMS = 50
DEFAULT_MAX_AGENT_CHARS = 120

_SECRET_PATTERN = re.compile(
    r"(?ix)"
    r"-----BEGIN[ \t]+(?:RSA[ \t]+|EC[ \t]+|OPENSSH[ \t]+)?PRIVATE[ \t]+KEY-----"
    r"|(?:api[_ -]?key|authorization|credential|password|passwd|secret|token)"
    r"[ \t]*[:=][ \t]*\S+"
    r"|(?:AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,})"
)
_LONG_BASE64_PATTERN = re.compile(r"(?:[A-Za-z0-9+/]{256,}={0,2})")
_CONTROL_CHAR_INLINE_PATTERN = re.compile(r"[\x00-\x1f\x7f]")
_CONTROL_CHAR_MULTILINE_PATTERN = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_SNAPSHOT_FIELDS = frozenset(
    {
        "id",
        "updated_at",
        "document_ref",
        "state_revision",
        "agent",
        "goal",
        "completed",
        "in_progress",
        "next_steps",
        "open_questions",
        "active_files",
    }
)
_OPTIONAL_SNAPSHOT_FIELDS = frozenset({"audit_revision", "live_revision"})


class ProjectHandoffError(ValueError):
    """Project handoff could not be safely read or updated."""


def _utc_timestamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _check_safe_text(value: str, field_name: str, *, multiline: bool = False) -> str:
    pattern = _CONTROL_CHAR_MULTILINE_PATTERN if multiline else _CONTROL_CHAR_INLINE_PATTERN
    if pattern.search(value):
        raise ProjectHandoffError(f"{field_name} contains unsupported control characters")
    if _SECRET_PATTERN.search(value):
        raise ProjectHandoffError(f"{field_name} must not contain secrets or credentials")
    if _LONG_BASE64_PATTERN.search(value):
        raise ProjectHandoffError(f"{field_name} must not contain embedded base64 blobs")
    return value


def _validate_text(
    value: Any,
    field_name: str,
    *,
    max_chars: int = DEFAULT_MAX_TEXT_CHARS,
    allow_none: bool = False,
    multiline: bool = False,
) -> str | None:
    if value is None:
        if allow_none:
            return None
        raise ProjectHandoffError(f"{field_name} must be a non-empty string")
    if not isinstance(value, str):
        raise ProjectHandoffError(f"{field_name} must be a string")
    normalized = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        if allow_none:
            return None
        raise ProjectHandoffError(f"{field_name} must be a non-empty string")
    if len(normalized) > max_chars:
        raise ProjectHandoffError(f"{field_name} exceeds {max_chars} characters")
    return _check_safe_text(normalized, field_name, multiline=multiline)


def _validate_string_list(
    value: Any,
    field_name: str,
    *,
    max_items: int = DEFAULT_MAX_LIST_ITEMS,
    max_item_chars: int = DEFAULT_MAX_LIST_ITEM_CHARS,
) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ProjectHandoffError(f"{field_name} must be a list of strings")
    if len(value) > max_items:
        raise ProjectHandoffError(f"{field_name} exceeds {max_items} items")
    items: list[str] = []
    for index, raw in enumerate(value):
        cleaned = _validate_text(
            raw,
            f"{field_name}[{index}]",
            max_chars=max_item_chars,
            allow_none=False,
            multiline=False,
        )
        assert cleaned is not None
        items.append(cleaned)
    return items


def _validate_state_revision(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ProjectHandoffError("state_revision must be a non-negative integer or null")
    return value


def _validate_snapshot(raw: Any, project_root: Path) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ProjectHandoffError("handoff entry must be a JSON object")
    if not (
        set(raw.keys()) >= _SNAPSHOT_FIELDS
        and set(raw.keys()) <= (_SNAPSHOT_FIELDS | _OPTIONAL_SNAPSHOT_FIELDS)
    ):
        raise ProjectHandoffError("handoff entry does not match schema v1")
    entry_id = raw["id"]
    if not isinstance(entry_id, str):
        raise ProjectHandoffError("handoff id must be a UUID string")
    try:
        UUID(entry_id)
    except ValueError as exc:
        raise ProjectHandoffError("handoff id must be a valid UUID string") from exc
    updated_at = _validate_text(raw["updated_at"], "updated_at", max_chars=64)
    document_ref = normalize_document_ref(project_root, document_ref=raw["document_ref"])
    state_revision = _validate_state_revision(raw["state_revision"])
    agent = _validate_text(raw["agent"], "agent", max_chars=DEFAULT_MAX_AGENT_CHARS)
    goal = _validate_text(raw["goal"], "goal", multiline=True)
    completed = _validate_string_list(raw["completed"], "completed")
    in_progress = _validate_text(
        raw["in_progress"],
        "in_progress",
        allow_none=True,
        multiline=True,
    )
    next_steps = _validate_string_list(raw["next_steps"], "next_steps")
    open_questions = _validate_string_list(raw["open_questions"], "open_questions")
    raw_files = _validate_string_list(
        raw["active_files"],
        "active_files",
        max_item_chars=260,
    )
    active_files = [
        normalize_document_ref(project_root, document_ref=item) for item in raw_files
    ]
    snapshot: dict[str, Any] = {
        "id": entry_id,
        "updated_at": updated_at,
        "document_ref": document_ref,
        "state_revision": state_revision,
        "agent": agent,
        "goal": goal,
        "completed": completed,
        "in_progress": in_progress,
        "next_steps": next_steps,
        "open_questions": open_questions,
        "active_files": active_files,
    }
    if "audit_revision" in raw:
        snapshot["audit_revision"] = _validate_state_revision(raw["audit_revision"])
    if "live_revision" in raw:
        snapshot["live_revision"] = _validate_state_revision(raw["live_revision"])
    return snapshot


def _render_bullets(items: list[str], empty_label: str) -> list[str]:
    if not items:
        return [f"_{empty_label}_"]
    return [f"- {item}" for item in items]


def render_project_handoff(
    current: dict[str, Any] | None,
    history: list[dict[str, Any]],
) -> str:
    """Render deterministic human-readable `walter_docs/HANDOFF.md`."""
    lines = [
        "# W.A.L.T.E.R. Project Session Handoff",
        "",
        (
            "> Canonical data lives in `walter_docs/handoff.json`. This file stores "
            "portable cross-session and cross-agent working context inside the project "
            "folder so any AI assistant (Antigravity, Claude Code, Codex, Gemini CLI, "
            "Cursor) can resume without reading host-specific chat logs. The live "
            "FreeCAD DAG remains the sole source of truth for geometry and "
            "`state_revision`."
        ),
        "",
    ]
    if current is None:
        lines.extend(["## Current Handoff", "", "_No session handoff recorded yet._", ""])
        return "\n".join(lines)

    rev_text = (
        str(current["state_revision"])
        if current["state_revision"] is not None
        else "unknown"
    )
    revision_lines = [f"- **State Revision:** `{rev_text}`"]
    audit_rev = current.get("audit_revision")
    live_rev = current.get("live_revision")
    if audit_rev is not None or live_rev is not None:
        audit_text = str(audit_rev) if audit_rev is not None else "unknown"
        live_text = str(live_rev) if live_rev is not None else "unknown"
        revision_lines.append(f"- **Audit Revision:** `{audit_text}`")
        if (
            isinstance(audit_rev, int)
            and isinstance(live_rev, int)
            and audit_rev != live_rev
        ):
            delta = live_rev - audit_rev
            revision_lines.append(
                f"- **Live Revision:** `{live_text}` (drifted: {delta:+d} rev since audit)"
            )
        else:
            revision_lines.append(f"- **Live Revision:** `{live_text}`")
    lines.extend(
        [
            "## Current Handoff",
            "",
            f"- **Updated:** {current['updated_at']}",
            f"- **Agent:** {current['agent']}",
            f"- **Document:** `{current['document_ref']}`",
            *revision_lines,
            "",
            "### Current Goal",
            "",
            current["goal"],
            "",
            "### Completed",
            "",
            *_render_bullets(current["completed"], "None recorded."),
            "",
            "### In Progress",
            "",
            current["in_progress"] or "_Nothing in progress._",
            "",
            "### Next Steps",
            "",
            *_render_bullets(current["next_steps"], "No next steps recorded."),
            "",
            "### Open Questions & Risks",
            "",
            *_render_bullets(current["open_questions"], "None recorded."),
            "",
            "### Active Files",
            "",
            *_render_bullets(
                [f"`{path}`" for path in current["active_files"]],
                "None recorded.",
            ),
            "",
        ]
    )
    if history:
        lines.extend(["## Recent Handoff History", ""])
        for entry in history:
            entry_rev = (
                str(entry["state_revision"])
                if entry["state_revision"] is not None
                else "unknown"
            )
            goal_one_line = " ".join(entry["goal"].split())
            if len(goal_one_line) > 140:
                goal_one_line = goal_one_line[:137] + "..."
            lines.append(
                f"- `{entry['updated_at']}` ({entry['agent']}, "
                f"`{entry['document_ref']}` @ rev `{entry_rev}`): {goal_one_line}"
            )
        lines.append("")
    return "\n".join(lines)


class ProjectHandoffStore:
    """Thread-safe atomic store for `<project_root>/walter_docs/handoff.json`."""

    _locks_guard = threading.Lock()
    _path_locks: dict[Path, threading.Lock] = {}

    def __init__(
        self,
        project_root: str | Path | None = None,
        *,
        max_bytes: int = DEFAULT_MAX_HANDOFF_BYTES,
        max_history: int = DEFAULT_MAX_HISTORY,
    ) -> None:
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0:
            raise ProjectHandoffError("max_bytes must be a positive integer")
        if (
            isinstance(max_history, bool)
            or not isinstance(max_history, int)
            or max_history < 0
        ):
            raise ProjectHandoffError("max_history must be a non-negative integer")
        base = default_project_root() if project_root is None else Path(project_root)
        self.root = base.expanduser().resolve()
        self.max_bytes = max_bytes
        self.max_history = max_history
        self._lock = self._lock_for(self.path)

    @classmethod
    def _lock_for(cls, path: Path) -> threading.Lock:
        with cls._locks_guard:
            lock = cls._path_locks.get(path)
            if lock is None:
                lock = threading.Lock()
                cls._path_locks[path] = lock
            return lock

    @classmethod
    def for_document(
        cls,
        document_path: str | Path,
        *,
        max_bytes: int = DEFAULT_MAX_HANDOFF_BYTES,
        max_history: int = DEFAULT_MAX_HISTORY,
    ) -> ProjectHandoffStore:
        return cls(
            resolve_project_root(document_path),
            max_bytes=max_bytes,
            max_history=max_history,
        )

    @property
    def docs_dir(self) -> Path:
        return self.root / HANDOFF_DIRECTORY

    @property
    def path(self) -> Path:
        return self.docs_dir / HANDOFF_FILENAME

    @property
    def markdown_path(self) -> Path:
        return self.docs_dir / HANDOFF_MARKDOWN_FILENAME

    def _validate_existing_paths(self) -> None:
        if (self.docs_dir.exists() or self.docs_dir.is_symlink()) and (
            self.docs_dir.is_symlink() or not self.docs_dir.is_dir()
        ):
            raise ProjectHandoffError(
                f"Project handoff directory must be a non-symlink directory: {self.docs_dir}"
            )
        for target in (self.path, self.markdown_path):
            if target.exists() or target.is_symlink():
                if target.is_symlink() or not target.is_file():
                    raise ProjectHandoffError(
                        f"Project handoff path must be a regular non-symlink file: {target}"
                    )
                if target.stat().st_size > self.max_bytes:
                    raise ProjectHandoffError(
                        f"Project handoff exceeds the {self.max_bytes}-byte safety limit"
                    )

    def _ensure_directory(self) -> None:
        if self.docs_dir.is_symlink():
            raise ProjectHandoffError(
                f"Project handoff directory must not be a symlink: {self.docs_dir}"
            )
        if not self.docs_dir.exists():
            self.docs_dir.mkdir(parents=True, mode=0o700)
            with suppress(OSError):
                os.chmod(self.docs_dir, 0o700)
        elif not self.docs_dir.is_dir():
            raise ProjectHandoffError(
                f"Project handoff directory is not a directory: {self.docs_dir}"
            )

    @staticmethod
    def _write_atomic(target: Path, payload: bytes, *, mode: int = 0o600) -> None:
        if target.is_symlink():
            raise ProjectHandoffError(f"Refusing to overwrite symlink: {target}")
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{target.name}.",
            suffix=".tmp",
            dir=str(target.parent),
        )
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            with suppress(OSError):
                os.chmod(tmp_path, mode)
            os.replace(tmp_path, target)
            with suppress(OSError):
                info = target.lstat()
                if not stat.S_ISREG(info.st_mode):
                    raise ProjectHandoffError(f"Unexpected non-regular file at {target}")
        except Exception:
            with suppress(OSError):
                tmp_path.unlink()
            raise

    def _encode_payload(
        self,
        current: dict[str, Any] | None,
        history: list[dict[str, Any]],
    ) -> bytes:
        doc = {
            "version": HANDOFF_VERSION,
            "current": current,
            "history": history,
        }
        return (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")

    def _decode_payload(
        self,
        data: bytes,
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        try:
            parsed = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProjectHandoffError(f"Invalid project handoff JSON: {exc}") from exc
        if not isinstance(parsed, dict) or parsed.get("version") != HANDOFF_VERSION:
            raise ProjectHandoffError(
                f"Unsupported project handoff version (expected {HANDOFF_VERSION})"
            )
        raw_current = parsed.get("current")
        current = (
            _validate_snapshot(raw_current, self.root) if raw_current is not None else None
        )
        raw_history = parsed.get("history")
        if not isinstance(raw_history, list):
            raise ProjectHandoffError("project handoff history must be a list")
        history = [_validate_snapshot(item, self.root) for item in raw_history]
        return current, history

    def _load_unlocked(self) -> tuple[dict[str, Any] | None, list[dict[str, Any]], int]:
        self._validate_existing_paths()
        if not self.path.exists():
            return None, [], 0
        try:
            data = self.path.read_bytes()
        except OSError as exc:
            raise ProjectHandoffError(
                f"Cannot read project handoff {self.path}: {exc}"
            ) from exc
        if len(data) > self.max_bytes:
            raise ProjectHandoffError(
                f"Project handoff exceeds the {self.max_bytes}-byte safety limit"
            )
        current, history = self._decode_payload(data)
        return current, history, len(data)

    def ensure_scaffold(self) -> Path:
        """Create missing canonical handoff files without overwriting existing data."""
        with self._lock:
            self._validate_existing_paths()
            if self.path.exists() and self.markdown_path.exists():
                return self.docs_dir
            current, history, _ = self._load_unlocked()
            self._ensure_directory()
            if not self.path.exists():
                self._write_atomic(
                    self.path,
                    self._encode_payload(current, history),
                    mode=0o600,
                )
            if not self.markdown_path.exists():
                self._write_atomic(
                    self.markdown_path,
                    render_project_handoff(current, history).encode("utf-8"),
                    mode=0o600,
                )
            return self.docs_dir

    def read(self) -> dict[str, Any]:
        """Read the current project handoff without creating files when absent."""
        with self._lock:
            exists = self.path.exists()
            current, history, byte_count = self._load_unlocked()
            return {
                "exists": exists,
                "path": str(self.path),
                "markdown_path": str(self.markdown_path),
                "has_handoff": current is not None,
                "history_count": len(history),
                "bytes": byte_count,
                "current": current,
                "history": history,
                "content": render_project_handoff(current, history),
            }

    def save(
        self,
        *,
        goal: str,
        completed: list[str] | None = None,
        in_progress: str | None = None,
        next_steps: list[str] | None = None,
        open_questions: list[str] | None = None,
        active_files: list[str] | None = None,
        document_path: str | Path | None = None,
        document_ref: str | None = None,
        state_revision: int | None = None,
        audit_revision: int | None = None,
        live_revision: int | None = None,
        agent: str = "walter",
    ) -> dict[str, Any]:
        """Persist a new current handoff snapshot and rotate the previous one into history."""
        resolved_ref = normalize_document_ref(
            self.root,
            document_path=document_path,
            document_ref=document_ref,
        )
        raw_files = _validate_string_list(
            active_files,
            "active_files",
            max_item_chars=260,
        )
        normalized_files = [
            normalize_document_ref(self.root, document_ref=item) for item in raw_files
        ]
        cleaned_goal = _validate_text(goal, "goal", multiline=True)
        cleaned_in_progress = _validate_text(
            in_progress,
            "in_progress",
            allow_none=True,
            multiline=True,
        )
        cleaned_agent = _validate_text(agent, "agent", max_chars=DEFAULT_MAX_AGENT_CHARS)
        entry: dict[str, Any] = {
            "id": str(uuid4()),
            "updated_at": _utc_timestamp(),
            "document_ref": resolved_ref,
            "state_revision": _validate_state_revision(state_revision),
            "agent": cleaned_agent,
            "goal": cleaned_goal,
            "completed": _validate_string_list(completed, "completed"),
            "in_progress": cleaned_in_progress,
            "next_steps": _validate_string_list(next_steps, "next_steps"),
            "open_questions": _validate_string_list(open_questions, "open_questions"),
            "active_files": normalized_files,
        }
        if audit_revision is not None:
            entry["audit_revision"] = _validate_state_revision(audit_revision)
        if live_revision is not None:
            entry["live_revision"] = _validate_state_revision(live_revision)
        with self._lock:
            previous_current, previous_history, _ = self._load_unlocked()
            history = list(previous_history)
            if previous_current is not None:
                history.insert(0, previous_current)
            history = history[: self.max_history]
            encoded = self._encode_payload(entry, history)
            while len(encoded) > self.max_bytes and history:
                history.pop()
                encoded = self._encode_payload(entry, history)
            if len(encoded) > self.max_bytes:
                raise ProjectHandoffError(
                    f"Handoff snapshot exceeds the {self.max_bytes}-byte safety limit"
                )
            self._ensure_directory()
            self._write_atomic(self.path, encoded, mode=0o600)
            self._write_atomic(
                self.markdown_path,
                render_project_handoff(entry, history).encode("utf-8"),
                mode=0o600,
            )
        return {
            "status": "saved",
            "path": str(self.path),
            "markdown_path": str(self.markdown_path),
            "entry": entry,
            "history_count": len(history),
        }
