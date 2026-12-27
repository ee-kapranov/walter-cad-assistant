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

from .contracts import (
    MAX_CONSTRAINTS,
    TaskPacket,
    WorkerVerdict,
    sanitize_untrusted_text,
)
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
_STATE_OPTIONAL = {
    "last_verdict",
    "escalation",
    "target_status",
    "document_path",
    "project_root",
    "target_documents",
    "project_documents",
    "goal",
    "last_error",
}

MAX_PROJECT_SCAN_DEPTH = 8
MAX_PROJECT_DOCUMENTS = 10_000


@dataclass(frozen=True)
class SwarmContext:
    project_root: Path
    state_path: Path
    document_path: Path | None
    target_documents: tuple[str, ...]
    project_documents: tuple[str, ...]
    walter_docs_present: bool
    swarm_initialized: bool
    detected_fcstd_files: tuple[str, ...]


def project_paths(path: str | Path) -> tuple[Path, Path]:
    root = resolve_project_root(path, project_rooted=True)
    state_dir = root / "walter_docs"
    return root, state_dir / "swarm_state.json"


def _relative_document_path(project_root: Path, document_path: Path) -> str:
    try:
        relative = document_path.resolve().relative_to(project_root)
    except ValueError as exc:
        raise ValueError("Document path must be inside the project root") from exc
    if relative == Path(".") or not relative.name.endswith(".FCStd"):
        raise ValueError("Document path must identify a .FCStd file in the project root")
    return relative.as_posix()


def discover_project_documents(project_root: str | Path) -> tuple[str, ...]:
    """Return bounded, deterministic project-relative .FCStd file paths."""
    root = Path(project_root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("project_root must identify an existing directory")
    found: list[str] = []
    for current_root, directory_names, file_names in os.walk(root, followlinks=False):
        current = Path(current_root)
        relative_parts = current.relative_to(root).parts
        if len(relative_parts) >= MAX_PROJECT_SCAN_DEPTH:
            directory_names[:] = []
        else:
            directory_names[:] = sorted(
                name
                for name in directory_names
                if not name.startswith(".") and name != "walter_docs"
            )
        for file_name in sorted(file_names):
            if not file_name.endswith(".FCStd"):
                continue
            candidate = current / file_name
            if candidate.is_symlink():
                continue
            found.append(candidate.relative_to(root).as_posix())
            if len(found) > MAX_PROJECT_DOCUMENTS:
                raise ValueError(
                    f"Project contains more than {MAX_PROJECT_DOCUMENTS} .FCStd files"
                )
    return tuple(sorted(found))


def _load_state_file(state_path: Path) -> dict[str, Any] | None:
    try:
        with state_path.open(encoding="utf-8") as stream:
            state = json.load(stream)
    except (OSError, json.JSONDecodeError):
        return None
    return state if isinstance(state, dict) else None


def _persisted_document_path(state: dict[str, Any], project_root: Path) -> Path | None:
    raw = state.get("document_path")
    if not isinstance(raw, str) or not raw.strip():
        return None
    path = Path(raw).expanduser()
    return (path if path.is_absolute() else project_root / path).resolve()


def normalize_document_selection(
    project_root: Path,
    project_documents: Sequence[str],
    documents: Sequence[str | Path] | None = None,
    document_path: str | Path | None = None,
    cwd: Path | None = None,
) -> tuple[tuple[str, ...], Path | None]:
    if document_path is not None and documents is not None:
        raise ValueError("--document-path cannot be combined with --documents")
    if document_path is not None:
        raw_document = Path(document_path).expanduser()
        path = (
            raw_document.resolve()
            if raw_document.is_absolute()
            else ((cwd or Path.cwd()) / raw_document).resolve()
        )
        return (_relative_document_path(project_root, path),), path
    if documents is not None:
        normalized: list[str] = []
        seen: set[str] = set()
        for raw in documents:
            raw_path = Path(raw).expanduser()
            path = (
                raw_path.resolve()
                if raw_path.is_absolute()
                else ((cwd or Path.cwd()) / raw_path).resolve()
            )
            relative = _relative_document_path(project_root, path)
            if relative not in seen:
                normalized.append(relative)
                seen.add(relative)
        primary = (project_root / normalized[0]).resolve() if len(normalized) == 1 else None
        return tuple(sorted(normalized)), primary
    target_documents = (project_documents[0],) if len(project_documents) == 1 else ()
    primary = (project_root / target_documents[0]).resolve() if target_documents else None
    return target_documents, primary


def resolve_swarm_context(
    cwd: Path,
    document_path: str | None = None,
    *,
    project_root: str | Path | None = None,
    documents: Sequence[str] | None = None,
) -> SwarmContext:
    """Resolve explicit or CWD-discovered project-rooted swarm context."""
    resolved_cwd = Path(cwd).expanduser().resolve()
    explicit_project = None
    if project_root is not None:
        raw_project = Path(project_root).expanduser()
        explicit_project = (
            raw_project.resolve()
            if raw_project.is_absolute()
            else (resolved_cwd / raw_project).resolve()
        )
    if document_path is not None or documents is not None:
        source = (
            document_path
            if document_path is not None
            else documents[0]
            if documents
            else resolved_cwd
        )
        root = explicit_project or resolve_project_root(
            (resolved_cwd / Path(source)).resolve()
            if source and not Path(source).is_absolute()
            else source,
            project_rooted=True,
        )
    else:
        root = explicit_project or resolve_project_root(
            resolved_cwd, project_rooted=True
        )
    if not root.is_dir():
        raise ValueError("project_root must identify an existing directory")
    root = root.resolve()
    state_path = root / "walter_docs" / "swarm_state.json"
    project_documents = discover_project_documents(root)
    stored = _load_state_file(state_path)
    if document_path is None and documents is None and stored is not None:
        raw_targets = stored.get("target_documents")
        targets = (
            tuple(item for item in raw_targets if isinstance(item, str))
            if isinstance(raw_targets, list)
            else ()
        )
        if "target_documents" not in stored:
            persisted = _persisted_document_path(stored, root)
            if persisted is not None:
                targets = (_relative_document_path(root, persisted),)
        primary = (
            (root / targets[0]).resolve()
            if len(targets) == 1
            else _persisted_document_path(stored, root)
        )
    else:
        targets, primary = normalize_document_selection(
            root,
            project_documents,
            documents,
            document_path,
            resolved_cwd,
        )
    return SwarmContext(
        project_root=root,
        state_path=state_path,
        document_path=primary,
        target_documents=targets,
        project_documents=project_documents,
        walter_docs_present=(root / "walter_docs").is_dir(),
        swarm_initialized=state_path.is_file(),
        detected_fcstd_files=project_documents,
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
        target_documents: Sequence[str] | None = None,
        project_documents: Sequence[str] | None = None,
        goal: str | None = None,
    ) -> None:
        if project_root is not None:
            self.project_root = Path(project_root).expanduser().resolve()
            self.path = self.project_root / "walter_docs" / "swarm_state.json"
        elif document_path is not None:
            self.project_root, self.path = project_paths(document_path)
        else:
            raise ValueError("document_path or project_root is required")
        explicit_document = (
            Path(document_path).expanduser().resolve()
            if document_path is not None
            else None
        )
        if explicit_document is not None:
            _relative_document_path(self.project_root, explicit_document)
        inventory = list(
            project_documents
            if project_documents is not None
            else discover_project_documents(self.project_root)
        )
        if explicit_document is not None:
            explicit_relative = _relative_document_path(
                self.project_root, explicit_document
            )
            if explicit_relative not in inventory:
                inventory.append(explicit_relative)
        self.project_documents = tuple(sorted(set(inventory)))
        if target_documents is None:
            targets = (
                (_relative_document_path(self.project_root, explicit_document),)
                if explicit_document is not None
                else ((self.project_documents[0],) if len(self.project_documents) == 1 else ())
            )
        else:
            targets = tuple(target_documents)
            for target in targets:
                if not isinstance(target, str):
                    raise ValueError("target_documents must contain relative POSIX paths")
                _relative_document_path(self.project_root, self.project_root / target)
                if "\\" in target or Path(target).is_absolute():
                    raise ValueError("target_documents must use relative POSIX paths")
        self.target_documents = tuple(sorted(set(targets)))
        self.document_path = (
            explicit_document
            if explicit_document is not None
            else (
                (self.project_root / self.target_documents[0]).resolve()
                if len(self.target_documents) == 1
                else None
            )
        )
        self.goal = goal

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
        normalized = dict(value)
        normalized["project_root"] = str(self.project_root)
        if "target_documents" not in normalized:
            legacy_document = _persisted_document_path(normalized, self.project_root)
            if legacy_document is not None:
                try:
                    normalized["target_documents"] = [
                        _relative_document_path(self.project_root, legacy_document)
                    ]
                except ValueError as exc:
                    raise StateConflictError(
                        "Swarm legacy document_path must stay inside project_root"
                    ) from exc
            else:
                normalized["target_documents"] = []
        normalized["project_documents"] = list(self.project_documents)
        canonical_targets: list[str] = []
        for target in normalized["target_documents"]:
            target_path = Path(target)
            if "\\" in target or target_path.is_absolute():
                raise StateConflictError(
                    "Swarm target_documents must use relative POSIX paths"
                )
            try:
                canonical = _relative_document_path(
                    self.project_root, self.project_root / target_path
                )
            except ValueError as exc:
                raise StateConflictError(
                    "Swarm target_documents must stay inside project_root"
                ) from exc
            if canonical != target or canonical not in self.project_documents:
                raise StateConflictError(
                    "Swarm target_documents must identify current project documents"
                )
            canonical_targets.append(canonical)
        normalized["target_documents"] = sorted(set(canonical_targets))
        binding = {
            "project_documents": list(self.project_documents),
            "target_documents": list(normalized["target_documents"]),
        }
        if normalized["pending_packet"] is not None:
            normalized["pending_packet"] = {
                **normalized["pending_packet"],
                **binding,
            }
        normalized["packet_queue"] = [
            {**packet, **binding} for packet in normalized["packet_queue"]
        ]
        normalized["history"] = [
            {**record, "packet": {**record["packet"], **binding}}
            for record in normalized["history"]
        ]
        return normalized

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
        if "project_root" in value and (
            not isinstance(value["project_root"], str)
            or not value["project_root"].strip()
        ):
            raise StateConflictError("Swarm project_root must be a non-empty string")
        for name in ("target_documents", "project_documents"):
            if name in value and (
                not isinstance(value[name], list)
                or any(not isinstance(item, str) or not item for item in value[name])
            ):
                raise StateConflictError(f"Swarm {name} must be an array of paths")
        if "goal" in value and (
            not isinstance(value["goal"], str) or not value["goal"].strip()
        ):
            raise StateConflictError("Swarm goal must be a non-empty string")
        if "last_error" in value and (
            not isinstance(value["last_error"], dict)
            or not isinstance(value["last_error"].get("code"), str)
            or not isinstance(value["last_error"].get("message"), str)
        ):
            raise StateConflictError("Swarm last_error must be a structured error")
        if not isinstance(value["updated_at"], (int, float)) or isinstance(
            value["updated_at"], bool
        ):
            raise StateConflictError("Swarm updated_at must be numeric")

    def default_state(self) -> dict[str, Any]:
        state: dict[str, Any] = {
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
            "project_root": str(self.project_root),
            "target_documents": list(self.target_documents),
            "project_documents": list(self.project_documents),
            "updated_at": time.time(),
        }
        if self.document_path is not None:
            state["document_path"] = str(self.document_path)
        if self.goal is not None:
            state["goal"] = self.goal
        return state

    def initialize(
        self,
        packet: TaskPacket | Sequence[TaskPacket] | None = None,
        *,
        goal: str | None = None,
    ) -> dict[str, Any]:
        state = self.default_state()
        selected_goal = goal if goal is not None else self.goal
        if selected_goal is not None:
            if not isinstance(selected_goal, str) or not selected_goal.strip():
                raise StateConflictError("Swarm goal must be a non-empty string")
            state["goal"] = selected_goal.strip()
        packets = list(packet) if isinstance(packet, Sequence) else [packet]
        packets = [item for item in packets if item is not None]
        if any(not isinstance(item, TaskPacket) for item in packets):
            raise StateConflictError("Swarm route must contain TaskPacket objects")
        packets = [
            TaskPacket.from_dict(
                {
                    **item.to_dict(),
                    "project_documents": list(self.project_documents),
                    "target_documents": list(self.target_documents),
                }
            )
            for item in packets
        ]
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
        state["project_root"] = str(self.project_root)
        state["target_documents"] = list(
            state.get("target_documents", self.target_documents)
        )
        state["project_documents"] = list(self.project_documents)
        if self.document_path is not None:
            state.setdefault("document_path", str(self.document_path))
        state["updated_at"] = time.time()
        _atomic_json_write(self.path, state)

    def steer(
        self,
        note: str,
        *,
        rewind_to: str | None = None,
    ) -> dict[str, Any]:
        constraint = sanitize_untrusted_text(
            note,
            field_name="steering note",
            max_length=2_000,
        )
        state = self.load()
        packets: list[dict[str, Any]] = []
        if state.get("pending_packet") is not None:
            packets.append(dict(state["pending_packet"]))
        packets.extend(dict(item) for item in state["packet_queue"])
        if rewind_to is None and not packets:
            raise StateConflictError("No pending swarm route is available to steer")

        if rewind_to is not None:
            from .roles import get_role

            get_role(rewind_to)
            matches = [
                index
                for index, record in enumerate(state["history"])
                if record["packet"]["role"] == rewind_to
            ]
            if not matches:
                raise StateConflictError(
                    f"No completed swarm stage is available for role {rewind_to}"
                )
            rewind_index = matches[-1]
            prior_packet = dict(state["history"][rewind_index]["packet"])
            prior_packet["expected_state"] = state["expected_state"]
            packets = [
                prior_packet,
                *[
                    dict(record["packet"])
                    for record in state["history"][rewind_index + 1 :]
                ],
                *packets,
            ]
            state["history"] = state["history"][:rewind_index]
            state["last_verdict"] = (
                dict(state["history"][-1]["verdict"]) if state["history"] else None
            )
            state["fix_order"] = None
            state["rework_cycles"] = {}
            state.pop("escalation", None)

        normalized: list[dict[str, Any]] = []
        for raw_packet in packets:
            ledger = list(raw_packet["constraints_ledger"])
            if constraint not in ledger:
                if len(ledger) >= MAX_CONSTRAINTS:
                    raise StateConflictError(
                        "Steering would exceed the 15-entry constraints ledger"
                    )
                ledger.append(constraint)
            raw_packet["constraints_ledger"] = ledger
            normalized.append(TaskPacket.from_dict(raw_packet).to_dict())
        state["pending_packet"] = normalized[0]
        state["packet_queue"] = normalized[1:]
        state["next_role"] = normalized[0]["role"]
        state["pending_stage"] = stage_id(TaskPacket.from_dict(normalized[0]))
        state["expected_state"] = normalized[0]["expected_state"]
        state["status"] = "READY"
        self.save(state)
        return state

    def checkpoint(
        self,
        packet: TaskPacket,
        verdict: WorkerVerdict,
        *,
        stage: str = "default",
    ) -> dict[str, Any]:
        state = self.load()
        packet = TaskPacket.from_dict(
            {
                **packet.to_dict(),
                "project_documents": list(state["project_documents"]),
                "target_documents": list(state["target_documents"]),
            }
        )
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
