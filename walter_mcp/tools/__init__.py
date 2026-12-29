"""Register all W.A.L.T.E.R. MCP tool modules on walter_mcp.server.server."""

from walter_mcp.tools import (
    analysis,
    cam_fem,
    core,
    export,
    memory_audit,
    modeling,
    modeling_workbenches,
    query,
)

__all__ = [
    "analysis",
    "cam_fem",
    "core",
    "export",
    "memory_audit",
    "modeling",
    "modeling_workbenches",
    "query",
]
