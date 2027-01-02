"""Thread-safe, headless-safe agent activity state for the live bridge."""

from __future__ import annotations

import time
from threading import Lock
from typing import Any, Literal

AgentState = Literal[
    "idle",
    "inspecting",
    "thinking",
    "proposing",
    "modeling",
    "auditing",
    "solving",
    "exporting",
    "paused_edit_mode",
]

AGENT_STATES: frozenset[str] = frozenset(
    {
        "idle",
        "inspecting",
        "thinking",
        "proposing",
        "modeling",
        "auditing",
        "solving",
        "exporting",
        "paused_edit_mode",
    }
)
MAX_STAGE_LABEL = 160
MAX_AGENT_ID = 64
DEFAULT_TTL_SECONDS = 60.0


def _validate_agent_field(value: str | None, field_name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string or None")
    stripped = value.strip()
    if not stripped or len(stripped) > MAX_AGENT_ID:
        raise ValueError(
            f"{field_name} must be a non-empty string up to {MAX_AGENT_ID} chars"
        )
    return stripped


class AgentStatus:
    """Maintain a bounded activity state without importing FreeCAD or Qt."""

    def __init__(self, *, clock: Any = time.monotonic) -> None:
        self._clock = clock
        self._lock = Lock()
        self._state: AgentState = "idle"
        self._stage_label = ""
        self._started_at = float(clock())
        self._expires_at: float | None = None
        self._active_job_id: str | None = None
        self._agent_name: str | None = None
        self._agent_role: str | None = None
        self._last_agent_name: str | None = None
        self._last_agent_role: str | None = None

    def set(
        self,
        state: str,
        stage_label: str = "",
        *,
        ttl_seconds: float = DEFAULT_TTL_SECONDS,
        active_job_id: str | None = None,
        agent_name: str | None = None,
        agent_role: str | None = None,
    ) -> dict[str, Any]:
        if state not in AGENT_STATES:
            raise ValueError(f"Unsupported agent state: {state!r}")
        if not isinstance(stage_label, str):
            raise TypeError("stage_label must be a string")
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, (int, float)):
            raise TypeError("ttl_seconds must be a number")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        if active_job_id is not None and (
            not isinstance(active_job_id, str) or not active_job_id.strip()
        ):
            raise TypeError("active_job_id must be a non-empty string or None")
        clean_agent_name = _validate_agent_field(agent_name, "agent_name")
        clean_agent_role = _validate_agent_field(agent_role, "agent_role")
        with self._lock:
            now = float(self._clock())
            if self._state != state:
                self._started_at = now
            self._state = state  # type: ignore[assignment]
            self._stage_label = " ".join(stage_label.split())[:MAX_STAGE_LABEL]
            self._active_job_id = (
                active_job_id.strip() if active_job_id is not None else None
            )
            if state == "idle":
                self._agent_name = None
                self._agent_role = None
            else:
                self._agent_name = clean_agent_name
                self._agent_role = clean_agent_role
            if clean_agent_name is not None:
                self._last_agent_name = clean_agent_name
            if clean_agent_role is not None:
                self._last_agent_role = clean_agent_role
            self._expires_at = None if state == "idle" else now + float(ttl_seconds)
            return self._snapshot_unlocked(now)

    def idle(self) -> dict[str, Any]:
        return self.set("idle")

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            now = float(self._clock())
            if self._expires_at is not None and now >= self._expires_at:
                self._state = "idle"
                self._stage_label = ""
                self._started_at = now
                self._expires_at = None
                self._active_job_id = None
                self._agent_name = None
                self._agent_role = None
            return self._snapshot_unlocked(now)

    def _snapshot_unlocked(self, now: float) -> dict[str, Any]:
        return {
            "state": self._state,
            "stage_label": self._stage_label,
            "started_at": self._started_at,
            "elapsed_seconds": max(0.0, round(now - self._started_at, 3)),
            "active_job_id": self._active_job_id,
            "agent_name": self._agent_name,
            "agent_role": self._agent_role,
            "last_agent_name": self._last_agent_name,
            "last_agent_role": self._last_agent_role,
        }
