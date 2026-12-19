"""W.A.L.T.E.R. role-isolated engineering swarm core."""

from .contracts import TaskPacket, WorkerVerdict
from .roles import ROLE_REGISTRY, get_role, resolve_role
from .runner import SwarmRunner
from .state import AtomicStateStore

__all__ = [
    "AtomicStateStore",
    "ROLE_REGISTRY",
    "SwarmRunner",
    "TaskPacket",
    "WorkerVerdict",
    "get_role",
    "resolve_role",
]
