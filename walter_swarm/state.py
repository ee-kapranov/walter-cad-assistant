"""Atomic, project-local swarm state and workflow checkpoints."""

from __future__ import annotations

import json
import os
import tempfile
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from walter_bridge.project import resolve_project_root

from .contracts import TaskPacket, WorkerVerdict
from .errors import CircuitBreakerError, StateConflictError
from .permissions import restrict_private

MAX_REWORK_CYCLES = 2
TECHNOLOGIST_ORDER = ("fdm", "electroplating", "painting")
_STATE_REQUIRED = {
    "schema_version",
    "status",
    "next_role",
    "pending_packet",
    "expected_state",
    "rework_cycles",
    "history",
    "fix_order",
    "packet_queue",
    "pending_stage",
    "updated_at",
}
_STATE_OPTIONAL = {"last_verdict", "escalation", "target_status", "document_path"}


@dataclass(frozen=True)
class SwarmContext:
    project_root: Path | None
    state_path: Path | None
    document_path: Path | None
    walter_docs_present: bool
    swarm_initialized: bool
    detected_fcstd_files: tuple[Path, ...]


def project_paths(document_path: str | Path) -> tuple[Path, Path]:
    root = resolve_project_root(document_path)
    state_dir = root / "walter_docs"
    return root, state_dir / "swarm_state.json"


def _persisted_document_path(state_path: Path, project_root: Path) -> Path | None:
    try:
        with state_path.open(encoding="utf-8") as stream:
            state = json.load(stream)
    except (OSError, json.JSONDecodeError):
        return None
    raw = state.get("document_path") if isinstance(state, dict) else None
    if not isinstance(raw, str) or not raw.strip():
        return None
    path = Path(raw).expanduser()
    return (path if path.is_absolute() else project_root / path).resolve()


def _walk_roots(cwd: Path) -> list[Path]:
    home = Path.home().resolve()
    cwd_device = cwd.stat().st_dev
    roots = [cwd]
    current = cwd
    while current.parent != current:
        if current == home:
            break
        parent = current.parent
        try:
            parent_device = parent.stat().st_dev
        except OSError:
            break
        if parent_device != cwd_device:
            break
        roots.append(parent)
        if parent == home:
            break
        current = parent
    return roots


def resolve_swarm_context(
    cwd: Path,
    document_path: str | None = None,
) -> SwarmContext:
    """Resolve explicit or CWD-discovered project-local swarm context."""
    resolved_cwd = Path(cwd).expanduser().resolve()
    if document_path is not None:
        explicit = Path(document_path).expanduser()
        explicit = (
            explicit.resolve()
            if explicit.is_absolute()
            else (resolved_cwd / explicit).resolve()
        )
        project_root, state_path = project_paths(explicit)
        walter_docs = project_root / "walter_docs"
        return SwarmContext(
            project_root=project_root,
            state_path=state_path,
            document_path=explicit,
            walter_docs_present=walter_docs.is_dir(),
            swarm_initialized=state_path.is_file(),
            detected_fcstd_files=tuple(),
        )

    for candidate in _walk_roots(resolved_cwd):
        walter_docs = candidate / "walter_docs"
        state_path = walter_docs / "swarm_state.json"
        if state_path.is_file():
            return SwarmContext(
                project_root=candidate,
                state_path=state_path,
                document_path=_persisted_document_path(state_path, candidate),
                walter_docs_present=True,
                swarm_initialized=True,
                detected_fcstd_files=tuple(),
            )
        if walter_docs.is_dir():
            return SwarmContext(
                project_root=candidate,
                state_path=state_path,
                document_path=None,
                walter_docs_present=True,
                swarm_initialized=False,
                detected_fcstd_files=tuple(),
            )

    detected = tuple(
        sorted(
            (
                path.resolve()
                for path in resolved_cwd.glob("*.FCStd")
                if path.is_file()
            ),
            key=lambda path: path.name,
        )
    )
    project_root: Path | None = None
    state_path: Path | None = None
    if detected:
        project_root, state_path = project_paths(detected[0])
    return SwarmContext(
        project_root=project_root,
        state_path=state_path,
        document_path=detected[0] if len(detected) == 1 else None,
        walter_docs_present=False,
        swarm_initialized=False,
        detected_fcstd_files=detected,
    )


def stage_id(packet: TaskPacket) -> str:
    if packet.process_profile is None:
        return packet.role
    return f"{packet.role}:{packet.process_profile}"


def _restrict(path: Path, directory: bool = False) -> None:
    restrict_private(path, directory=directory)


def _atomic_json_write(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _restrict(path.parent, directory=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", dir=str(path.parent)
    )
    temporary = Path(temporary_name)
    try:
        if os.name != "nt":
            os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, sort_keys=True, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        _restrict(path)
        if os.name != "nt":
            directory_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
    finally:
        if temporary.exists():
            temporary.unlink()


def consolidate_fix_order(
    verdicts: Iterable[WorkerVerdict | dict[str, Any]],
) -> dict[str, Any]:
    """Consolidate sequential technologist verdicts into one ordered builder input."""
    normalized = [
        item if isinstance(item, WorkerVerdict) else WorkerVerdict.from_dict(item)
        for item in verdicts
    ]
    positions = {profile: index for index, profile in enumerate(TECHNOLOGIST_ORDER)}
    technologists = [
        verdict
        for verdict in normalized
        if verdict.role == "technologist"
        and verdict.process_profile in TECHNOLOGIST_ORDER
    ]
    technologists.sort(
        key=lambda verdict: positions.get(verdict.process_profile or "", 999)
    )
    return {
        "title": "Fix Order",
        "steps": [
            {
                "process_profile": verdict.process_profile,
                "status": verdict.status,
                "findings": list(verdict.findings),
                "constraints": list(verdict.new_constraints),
                "state_header": verdict.state_header,
            }
            for verdict in technologists
        ],
    }


class AtomicStateStore:
    """Atomic state store guarded by the runner's single-worker lease."""

    def __init__(
        self,
        document_path: str | Path | None,
        *,
        project_root: str | Path | None = None,
    ) -> None:
        self.document_path = (
            Path(document_path).expanduser().resolve()
            if document_path is not None
            else None
        )
        if project_root is not None:
            self.project_root = Path(project_root).expanduser().resolve()
            self.path = self.project_root / "walter_docs" / "swarm_state.json"
        elif self.document_path is not None:
            self.project_root, self.path = project_paths(self.document_path)
        else:
            raise ValueError("document_path or project_root is required")

    @property
    def exists(self) -> bool:
        return self.path.exists()

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            return self.default_state()
        try:
            with self.path.open(encoding="utf-8") as stream:
                value = json.load(stream)
        except (OSError, json.JSONDecodeError) as exc:
            raise StateConflictError(f"Cannot read swarm state: {exc}") from exc
        if not isinstance(value, dict) or value.get("schema_version") != 1:
            raise StateConflictError("Unsupported swarm state format")
        self._validate_state(value)
        return value

    @staticmethod
    def _validate_state(value: dict[str, Any]) -> None:
        missing = _STATE_REQUIRED - set(value)
        additional = set(value) - _STATE_REQUIRED - _STATE_OPTIONAL
        if missing or additional:
            raise StateConflictError(
                "Swarm state fields do not match the strict contract",
                details={
                    "missing": sorted(missing),
                    "additional": sorted(additional),
                },
            )
        statuses = {
            "IDLE",
            "READY",
            "PASS",
            "REWORK",
            "BLOCKED",
            "DONE",
            "ESCALATE_TO_ENGINEER",
        }
        if value["status"] not in statuses:
            raise StateConflictError("Swarm state contains an unsupported status")
        if not isinstance(value["expected_state"], str):
            raise StateConflictError("Swarm expected_state must be a string")
        if value["next_role"] is not None and not isinstance(value["next_role"], str):
            raise StateConflictError("Swarm next_role must be a string or null")
        if value["pending_stage"] is not None and not isinstance(
            value["pending_stage"], str
        ):
            raise StateConflictError("Swarm pending_stage must be a string or null")
        if not isinstance(value["packet_queue"], list):
            raise StateConflictError("Swarm packet_queue must be an array")
        if value["pending_packet"] is not None:
            pending = TaskPacket.from_dict(value["pending_packet"])
            if value["pending_stage"] is None or value["next_role"] != pending.role:
                raise StateConflictError(
                    "Swarm pending packet is not bound to a role and stage"
                )
        for packet in value["packet_queue"]:
            TaskPacket.from_dict(packet)
        if not isinstance(value["history"], list):
            raise StateConflictError("Swarm history must be an array")
        for record in value["history"]:
            if not isinstance(record, dict) or set(record) != {"packet", "verdict"}:
                raise StateConflictError("Swarm history entry has invalid fields")
            TaskPacket.from_dict(record["packet"])
            WorkerVerdict.from_dict(record["verdict"])
        if value.get("last_verdict") is not None:
            WorkerVerdict.from_dict(value["last_verdict"])
        cycles = value["rework_cycles"]
        if not isinstance(cycles, dict) or any(
            not isinstance(key, str)
            or isinstance(count, bool)
            or not isinstance(count, int)
            or count < 0
            for key, count in cycles.items()
        ):
            raise StateConflictError("Swarm rework_cycles must map stages to counts")
        if value["fix_order"] is not None and not isinstance(value["fix_order"], dict):
            raise StateConflictError("Swarm fix_order must be an object or null")
        if "document_path" in value and (
            not isinstance(value["document_path"], str) or not value["document_path"].strip()
        ):
            raise StateConflictError("Swarm document_path must be a non-empty string")
        if not isinstance(value["updated_at"], (int, float)) or isinstance(
            value["updated_at"], bool
        ):
            raise StateConflictError("Swarm updated_at must be numeric")

    def default_state(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "status": "IDLE",
            "next_role": None,
            "pending_packet": None,
            "expected_state": "",
            "rework_cycles": {},
            "history": [],
            "fix_order": None,
            "packet_queue": [],
            "pending_stage": None,
            "updated_at": time.time(),
        }

    def initialize(
        self,
        packet: TaskPacket | Sequence[TaskPacket] | None = None,
    ) -> dict[str, Any]:
        state = self.default_state()
        if self.document_path is not None:
            state["document_path"] = str(self.document_path)
        packets = list(packet) if isinstance(packet, Sequence) else [packet]
        packets = [item for item in packets if item is not None]
        if any(not isinstance(item, TaskPacket) for item in packets):
            raise StateConflictError("Swarm route must contain TaskPacket objects")
        if packets:
            first = packets[0]
            state.update(
                {
                    "status": "READY",
                    "next_role": first.role,
                    "pending_packet": first.to_dict(),
                    "packet_queue": [item.to_dict() for item in packets[1:]],
                    "pending_stage": stage_id(first),
                    "expected_state": first.expected_state,
                }
            )
        self.save(state)
        return state

    def save(self, state: dict[str, Any]) -> None:
        state["schema_version"] = 1
        state["updated_at"] = time.time()
        _atomic_json_write(self.path, state)

    def checkpoint(
        self,
        packet: TaskPacket,
        verdict: WorkerVerdict,
        *,
        stage: str = "default",
    ) -> dict[str, Any]:
        state = self.load()
        if stage == "default":
            stage = stage_id(packet)
        if state.get("pending_packet") is not None:
            pending = TaskPacket.from_dict(state["pending_packet"])
            if pending.to_dict() != packet.to_dict():
                raise StateConflictError(
                    "TaskPacket does not match the approved pending route"
                )
        if state.get("pending_stage") is not None and state["pending_stage"] != stage:
            raise StateConflictError(
                "Worker stage does not match the approved pending route",
                details={
                    "expected": state["pending_stage"],
                    "received": stage,
                },
            )
        if state.get("expected_state") not in ("", packet.expected_state):
            raise StateConflictError(
                "TaskPacket expected_state does not match persisted swarm state",
                details={
                    "expected": state.get("expected_state"),
                    "received": packet.expected_state,
                },
            )
        if verdict.role != packet.role or verdict.process_profile != packet.process_profile:
            raise StateConflictError("WorkerVerdict identity does not match TaskPacket")
        state.setdefault("history", []).append(
            {"packet": packet.to_dict(), "verdict": verdict.to_dict()}
        )
        state["expected_state"] = verdict.state_header
        state["last_verdict"] = verdict.to_dict()
        state["pending_packet"] = None
        state["pending_stage"] = None
        state["next_role"] = None

        if packet.role == "technologist":
            profiles = {
                item.process_profile
                for item in (
                    WorkerVerdict.from_dict(record["verdict"])
                    for record in state["history"]
                )
                if item.role == "technologist"
            }
            if set(TECHNOLOGIST_ORDER).issubset(profiles):
                state["fix_order"] = consolidate_fix_order(
                    record["verdict"]
                    for record in state["history"]
                    if record["verdict"].get("role") == "technologist"
                )

        cycles = state.setdefault("rework_cycles", {})
        if verdict.status == "REWORK":
            cycles[stage] = int(cycles.get(stage, 0)) + 1
            state["status"] = "REWORK"
            if cycles[stage] >= MAX_REWORK_CYCLES:
                state["status"] = "ESCALATE_TO_ENGINEER"
                state["escalation"] = {
                    "code": "ESCALATE_TO_ENGINEER",
                    "stage": stage,
                    "rework_cycles": cycles[stage],
                }
                self.save(state)
                raise CircuitBreakerError(
                    "Circuit breaker opened after two rework cycles",
                    details=state["escalation"],
                )
            ledger = list(packet.constraints_ledger)
            for constraint in verdict.new_constraints:
                if constraint not in ledger:
                    ledger.append(constraint)
            if len(ledger) > 15:
                raise StateConflictError(
                    "Rework would exceed the 15-entry constraints ledger"
                )
            retry = TaskPacket.from_dict(
                {
                    **packet.to_dict(),
                    "constraints_ledger": ledger,
                    "expected_state": verdict.state_header,
                }
            )
            state["pending_packet"] = retry.to_dict()
            state["next_role"] = retry.role
            state["pending_stage"] = stage
        elif verdict.status == "BLOCKED":
            state["status"] = "BLOCKED"
        else:
            cycles.pop(stage, None)
            queue = state.setdefault("packet_queue", [])
            if queue:
                next_raw = queue.pop(0)
                next_raw["expected_state"] = verdict.state_header
                if next_raw["role"].startswith("builder_") and state["fix_order"]:
                    fix_summary = json.dumps(
                        state["fix_order"],
                        ensure_ascii=False,
                        sort_keys=True,
                    )
                    prefix = "Fix Order (single consolidated input): "
                    fix_constraint = (prefix + fix_summary)[:2_000]
                    if fix_constraint not in next_raw["constraints_ledger"]:
                        next_raw["constraints_ledger"].append(fix_constraint)
                    if len(next_raw["constraints_ledger"]) > 15:
                        raise StateConflictError(
                            "Builder Fix Order would exceed the 15-entry constraints ledger"
                        )
                next_packet = TaskPacket.from_dict(next_raw)
                state["pending_packet"] = next_packet.to_dict()
                state["next_role"] = next_packet.role
                state["pending_stage"] = stage_id(next_packet)
                state["status"] = "READY"
            else:
                target_status = state.get("target_status", "PASS")
                state["status"] = "PASS" if target_status != "PASS" else "DONE"
        self.save(state)
        return state


StateStore = AtomicStateStore
