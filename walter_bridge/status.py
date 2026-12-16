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
DEFAULT_TTL_SECONDS = 60.0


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

    def set(
        self,
        state: str,
        stage_label: str = "",
        *,
        ttl_seconds: float = DEFAULT_TTL_SECONDS,
        active_job_id: str | None = None,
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
        with self._lock:
            now = float(self._clock())
            if self._state != state:
                self._started_at = now
            self._state = state  # type: ignore[assignment]
            self._stage_label = " ".join(stage_label.split())[:MAX_STAGE_LABEL]
            self._active_job_id = (
                active_job_id.strip() if active_job_id is not None else None
            )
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
            return self._snapshot_unlocked(now)

    def _snapshot_unlocked(self, now: float) -> dict[str, Any]:
        return {
            "state": self._state,
            "stage_label": self._stage_label,
            "started_at": self._started_at,
            "elapsed_seconds": max(0.0, round(now - self._started_at, 3)),
            "active_job_id": self._active_job_id,
        }
