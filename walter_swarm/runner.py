"""Lease-bound one-turn and autonomous swarm execution."""

from __future__ import annotations

import json
import shutil
import sys
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from .backends import WorkerBackend, create_backend
from .config import BackendSpec, SwarmConfig
from .contracts import TaskPacket, WorkerVerdict
from .errors import ContractError, StateConflictError
from .lock import WorkerLease
from .permissions import restrict_private
from .roles import get_role, role_card
from .state import AtomicStateStore

BackendFactory = Callable[[str], WorkerBackend]


class SwarmRunner:
    def __init__(
        self,
        document_path: str | Path,
        *,
        config: SwarmConfig | None = None,
        backend_factory: BackendFactory = create_backend,
        lease_ttl_seconds: float = 600.0,
    ) -> None:
        self.document_path = Path(document_path)
        self.store = AtomicStateStore(self.document_path)
        self.config = config or SwarmConfig.load()
        self.backend_factory = backend_factory
        self.lease_path = self.store.path.parent / "swarm.lock"
        self.lease_ttl_seconds = lease_ttl_seconds

    @staticmethod
    def _normalize_route(
        packet: TaskPacket
        | Mapping[str, Any]
        | list[TaskPacket | Mapping[str, Any]]
        | None,
    ) -> TaskPacket | list[TaskPacket] | None:
        if packet is None or isinstance(packet, TaskPacket):
            return packet
        if isinstance(packet, Mapping):
            return TaskPacket.from_dict(packet)
        if not isinstance(packet, list) or not packet:
            raise StateConflictError("Swarm route must be a non-empty packet array")
        normalized: list[TaskPacket] = []
        for item in packet:
            normalized.append(
                item if isinstance(item, TaskPacket) else TaskPacket.from_dict(item)
            )
        return normalized

    def init(
        self,
        packet: TaskPacket
        | Mapping[str, Any]
        | list[TaskPacket | Mapping[str, Any]]
        | None = None,
    ) -> dict[str, Any]:
        route = self._normalize_route(packet)
        with WorkerLease(self.lease_path, "orchestrator"):
            current = self.store.load()
            if current["status"] not in {
                "IDLE",
                "DONE",
                "BLOCKED",
                "ESCALATE_TO_ENGINEER",
            }:
                raise StateConflictError(
                    "Cannot initialize over an active or resumable swarm stage"
                )
            return self.store.initialize(route)

    def _mcp_config_directory(self, role_id: str) -> tuple[Path, Path | None]:
        directory = self.store.path.parent / f".swarm-{uuid.uuid4().hex}"
        directory.mkdir(mode=0o700)
        restrict_private(directory, directory=True)
        role = get_role(role_id)
        if role.access_mode == "none":
            return directory, None
        config_path = directory / "mcp.json"
        config = {
            "mcpServers": {
                "walter": {
                    "command": "walter",
                    "args": ["mcp", "--role", role.mcp_role_id],
                }
            }
        }
        config_path.write_text(
            json.dumps(config, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        restrict_private(config_path)
        return directory, config_path

    def step(
        self,
        packet: TaskPacket | Mapping[str, Any] | None = None,
        *,
        stage: str = "default",
        backend_override: WorkerBackend | None = None,
        spec_override: BackendSpec | None = None,
    ) -> dict[str, Any]:
        explicit_packet = packet is not None
        if packet is None:
            state = self.store.load()
            raw_packet = state.get("pending_packet")
            if not isinstance(raw_packet, Mapping):
                raise StateConflictError("No pending TaskPacket is available")
            packet = TaskPacket.from_dict(raw_packet)
        elif isinstance(packet, Mapping):
            packet = TaskPacket.from_dict(packet)
        if not isinstance(packet, TaskPacket):
            raise ContractError("packet must be a TaskPacket or strict JSON object")
        state = self.store.load()
        pending_raw = state.get("pending_packet")
        if explicit_packet and pending_raw is not None:
            pending = TaskPacket.from_dict(pending_raw)
            if pending.to_dict() != packet.to_dict():
                raise StateConflictError(
                    "TaskPacket does not match the approved pending route"
                )
        elif explicit_packet and state.get("status") != "IDLE":
            raise StateConflictError(
                "Initialize a new route before supplying an explicit TaskPacket"
            )
        checkpoint_stage = (
            packet.role
            + (
                f":{packet.process_profile}"
                if packet.process_profile is not None
                else ""
            )
            if stage == "default"
            else stage
        )
        if (
            state.get("pending_stage") is not None
            and state["pending_stage"] != checkpoint_stage
        ):
            raise StateConflictError(
                "Worker stage does not match the approved pending route",
                details={
                    "expected": state["pending_stage"],
                    "received": checkpoint_stage,
                },
            )
        get_role(packet.role)
        spec = spec_override or self.config.for_role(packet.role)
        backend = backend_override or self.backend_factory(spec.backend)
        temporary_directory: Path | None = None
        with WorkerLease(
            self.lease_path,
            packet.role,
            ttl_seconds=min(self.lease_ttl_seconds, spec.timeout_seconds + 30),
        ):
            try:
                temporary_directory, mcp_config = self._mcp_config_directory(packet.role)
                verdict = backend.execute(
                    packet,
                    role_prompt=role_card(
                        packet.role,
                        packet.process_profile,
                    ),
                    spec=spec,
                    mcp_config=mcp_config,
                    cwd=self.store.project_root,
                )
                if not isinstance(verdict, WorkerVerdict):
                    verdict = WorkerVerdict.from_dict(verdict)
                checkpoint = self.store.checkpoint(
                    packet,
                    verdict,
                    stage=checkpoint_stage,
                )
                return {"verdict": verdict.to_dict(), "state": checkpoint}
            finally:
                if temporary_directory is not None:
                    shutil.rmtree(temporary_directory)

    def run(
        self,
        packet: TaskPacket
        | Mapping[str, Any]
        | list[TaskPacket | Mapping[str, Any]]
        | None = None,
        *,
        stages: int = 100,
        backend_factory: BackendFactory | None = None,
    ) -> dict[str, Any]:
        if isinstance(stages, bool) or not isinstance(stages, int) or stages <= 0:
            raise ContractError("stages must be a positive integer")
        completed: list[dict[str, Any]] = []
        route = self._normalize_route(packet)
        if isinstance(route, list):
            self.init(route)
            first = None
        elif route is not None:
            state = self.store.load()
            if state.get("pending_packet") is None:
                self.init(route)
                first = None
            else:
                first = route
        else:
            first = route
        for _ in range(stages):
            state = self.store.load()
            status = state.get("status")
            if status in {"ESCALATE_TO_ENGINEER", "BLOCKED", "DONE"}:
                break
            pending = first is not None or state.get("pending_packet") is not None
            if not pending:
                break
            original_factory = self.backend_factory
            try:
                if backend_factory is not None:
                    self.backend_factory = backend_factory
                completed.append(self.step(first))
            finally:
                self.backend_factory = original_factory
                first = None
            if completed[-1]["state"].get("pending_packet") is None:
                break
        if not completed:
            return {"turns": [], "state": self.store.load()}
        return {"turns": completed, "state": completed[-1]["state"]}

    def status(self) -> dict[str, Any]:
        state = self.store.load()
        state["lease_active"] = self.lease_path.exists()
        return state


def doctor(config: SwarmConfig | None = None) -> dict[str, Any]:
    selected = config or SwarmConfig.load()
    report: dict[str, Any] = {
        "python": sys.version.split()[0],
        "backends": {},
    }
    commands = {
        "claude_cli": "claude",
        "gemini_cli": "gemini",
        "codex_cli": "codex",
    }
    for name, command in commands.items():
        report["backends"][name] = bool(shutil.which(command))
    report["backends"]["mock"] = True
    report["backends"]["lmstudio_api"] = selected.default.endpoint
    return report
