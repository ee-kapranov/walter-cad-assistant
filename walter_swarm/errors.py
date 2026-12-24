"""Structured errors used by the swarm command line and Python API."""

from __future__ import annotations

from typing import Any


class SwarmError(RuntimeError):
    """An operational error with a stable machine-readable code."""

    code = "SWARM_ERROR"

    def __init__(self, message: str, *, details: Any | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details

    def as_dict(self) -> dict[str, Any]:
        error: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details is not None:
            error["details"] = self.details
        return error


class ContractError(SwarmError):
    code = "SWARM_CONTRACT_INVALID"


class ConfigError(SwarmError):
    code = "SWARM_CONFIG_INVALID"


class LeaseError(SwarmError):
    code = "SWARM_CONCURRENT_WORKER_BLOCKED"


class BackendError(SwarmError):
    code = "SWARM_BACKEND_FAILED"


class StateConflictError(SwarmError):
    code = "SWARM_STATE_CONFLICT"


class CircuitBreakerError(SwarmError):
    code = "ESCALATE_TO_ENGINEER"


class SwarmNotInitializedError(SwarmError):
    code = "SWARM_NOT_INITIALIZED"


class SwarmDocumentRequiredError(SwarmError):
    code = "SWARM_DOCUMENT_REQUIRED"


class SwarmAmbiguousDocumentError(SwarmError):
    code = "SWARM_AMBIGUOUS_DOCUMENT"
