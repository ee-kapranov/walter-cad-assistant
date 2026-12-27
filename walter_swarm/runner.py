"""Lease-bound one-turn and autonomous swarm execution."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from walter_bridge.runtime import sanitize_launch_environment

from .backends import WorkerBackend, create_backend
from .config import BackendSpec, SwarmConfig
from .contracts import TaskPacket, WorkerVerdict
from .errors import BackendError, ContractError, StateConflictError
from .lock import WorkerLease
from .permissions import restrict_private
from .roles import get_role, role_card
from .state import AtomicStateStore

BackendFactory = Callable[[str], WorkerBackend]


class SwarmRunner:
    def __init__(
        self,
        document_path: str | Path | None,
        *,
        project_root: str | Path | None = None,
        target_documents: Sequence[str] | None = None,
        project_documents: Sequence[str] | None = None,
        goal: str | None = None,
        config: SwarmConfig | None = None,
        backend_factory: BackendFactory = create_backend,
        lease_ttl_seconds: float = 600.0,
    ) -> None:
        self.document_path = (
            Path(document_path) if document_path is not None else None
        )
        self.store = AtomicStateStore(
            self.document_path,
            project_root=project_root,
            target_documents=target_documents,
            project_documents=project_documents,
            goal=goal,
        )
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
        *,
        goal: str | None = None,
    ) -> dict[str, Any]:
        route = self._normalize_route(packet)
        if isinstance(route, list):
            route = [self._bind_project(item) for item in route]
        elif isinstance(route, TaskPacket):
            route = self._bind_project(route)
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
            return self.store.initialize(route, goal=goal)

    def _bind_project(self, packet: TaskPacket) -> TaskPacket:
        return TaskPacket.from_dict(
            {
                **packet.to_dict(),
                "project_documents": list(self.store.project_documents),
                "target_documents": list(self.store.target_documents),
            }
        )

    def _mcp_config_directory(
        self,
        role_id: str,
        backend_name: str,
    ) -> tuple[Path, Path | None]:
        directory = self.store.path.parent / f".swarm-{uuid.uuid4().hex}"
        directory.mkdir(mode=0o700)
        restrict_private(directory, directory=True)
        role = get_role(role_id)
        if backend_name == "lmstudio_api":
            return directory, None
        server_entry: dict[str, Any] = {
            "command": "walter",
            "args": ["mcp", "--role", role.mcp_role_id],
        }
        env_passthrough = {
            name: os.environ[name]
            for name in ("WALTER_BRIDGE_TOKEN_FILE", "WALTER_BRIDGE_PORT")
            if os.environ.get(name)
        }
        if env_passthrough:
            server_entry["env"] = env_passthrough
        config: dict[str, Any] = {
            "mcpServers": {"walter": server_entry}
            if role.access_mode != "none"
            else {}
        }
        if backend_name == "gemini_cli":
            config_path = directory / "settings.json"
            config["mcp"] = {
                "allowed": ["walter"] if role.access_mode != "none" else []
            }
        elif role.access_mode == "none" and backend_name != "copilot_cli":
            return directory, None
        else:
            config_path = directory / "mcp.json"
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
        packet = self._bind_project(packet)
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
                temporary_directory, mcp_config = self._mcp_config_directory(
                    packet.role,
                    spec.backend,
                )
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
                if "last_error" in checkpoint:
                    checkpoint.pop("last_error")
                    self.store.save(checkpoint)
                return {"verdict": verdict.to_dict(), "state": checkpoint}
            except BackendError as exc:
                state = self.store.load()
                state["last_error"] = exc.as_dict()
                self.store.save(state)
                raise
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
        state["swarm_initialized"] = True
        state["project_root"] = str(self.store.project_root)
        state["project_document_count"] = len(self.store.project_documents)
        state["project_documents"] = list(self.store.project_documents)
        state["target_documents"] = list(self.store.target_documents)
        state["document_path"] = (
            str(self.document_path)
            if self.document_path is not None
            else state.get("document_path")
        )
        return state

    def steer(
        self,
        note: str,
        *,
        rewind_to: str | None = None,
    ) -> dict[str, Any]:
        with WorkerLease(self.lease_path, "orchestrator"):
            return self.store.steer(note, rewind_to=rewind_to)


def doctor(config: SwarmConfig | None = None) -> dict[str, Any]:
    selected = config or SwarmConfig.load()
    report: dict[str, Any] = {
        "python": sys.version.split()[0],
        "backends": {},
    }
    commands = {
        "agy_cli": "agy",
        "claude_cli": "claude",
        "codex_cli": "codex",
        "copilot_cli": "copilot",
        "gemini_cli": "gemini",
    }
    for name, command in commands.items():
        report["backends"][name] = bool(shutil.which(command))
    report["backends"]["mock"] = True
    endpoint = selected.default.endpoint
    models_url = f"{endpoint}/models"
    lms_path = shutil.which("lms")
    lms_status: dict[str, Any] = {
        "available": lms_path is not None,
        "running": None,
        "detail": "lms CLI not found",
    }
    if lms_path is not None:
        try:
            completed = subprocess.run(
                [lms_path, "server", "status"],
                env=sanitize_launch_environment(os.environ),
                input="",
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            detail = (completed.stdout or completed.stderr).strip()
            lms_status["running"] = (
                completed.returncode == 0 and "not running" not in detail.lower()
            )
            lms_status["detail"] = detail
        except (OSError, subprocess.TimeoutExpired) as exc:
            lms_status["detail"] = f"lms server status failed: {type(exc).__name__}"
    http_reachable = False
    loaded_models = 0
    http_detail = "LM Studio HTTP endpoint did not respond"
    try:
        with urllib.request.urlopen(models_url, timeout=2) as response:
            http_reachable = 200 <= response.status < 300
            http_detail = f"HTTP {response.status}"
            if http_reachable:
                payload = json.loads(response.read().decode("utf-8"))
                models = payload.get("data")
                if not isinstance(models, list):
                    raise ValueError("models response has no data array")
                loaded_models = len(models)
    except (OSError, TimeoutError, urllib.error.URLError) as exc:
        http_detail = f"{type(exc).__name__}: {exc}"
    except (json.JSONDecodeError, UnicodeError, ValueError, TypeError) as exc:
        http_reachable = False
        loaded_models = 0
        http_detail = f"Invalid models response: {exc}"
    report["backends"]["lmstudio_api"] = {
        "lmstudio_api_mode": "stdio MCP tool-call loop over loopback HTTP API",
        "configured_endpoint": endpoint,
        "models_url": models_url,
        "reachable": http_reachable,
        "loaded_models": loaded_models,
        "lms_available": lms_path is not None,
        "http_reachable": http_reachable,
        "http_detail": http_detail,
        "server_status": lms_status,
        "execution_mode": "stdio MCP tool-call loop over loopback HTTP API",
        "stdio_mcp_tool_loop": True,
        "terminal_chat_command": "lms chat [model_key]",
        "server_start_command": (
            "lms server start --bind 127.0.0.1 --port 1234"
        ),
        "hint": (
            None
            if http_reachable
            else "lms server start --bind 127.0.0.1 --port 1234"
        ),
    }
    return report
