# ADR-0043: Zero-Friction Onboarding and Bridge Pairing

- **Status:** Proposed
- **Date:** 2026-12-12
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `walter_tools`, `scripts`, `tests`, `docs`

## Context

W.A.L.T.E.R. needs a publishable CLI, deterministic local diagnostics, exact agent
configuration, strong loopback bridge pairing, selectable MCP toolsets, and
compatibility across supported FreeCAD installation layouts. Existing setup was
repository-oriented and did not provide a wheel-safe addon installation path or
a stable pairing error contract.

## Decision

- Publish `walter-mcp` through `walter_mcp.cli:main`, with `stdio`, `doctor`,
  `install-addon`, `configure`, and `--pair-bridge` operations.
- Bundle native bridge and MCP package assets in the Python wheel.
- Require a 256-bit shared token for bridge clients and report mismatches as
  `UNAUTHORIZED_BRIDGE_CLIENT`.
- Store the token outside the repository, with POSIX mode `0600`; on Windows,
  rely on per-user profile isolation and explicitly avoid repository-local secrets.
- Support named MCP toolsets and filter registered tools in-process. Default to
  `core,modeling,dfm,export`; `all` enables every registered tool.
- Detect FreeCAD `v1-1`, `v26-3`, legacy, AppImage, Flatpak, system, and Windows
  addon roots. Provide CAM/Path and PySide6/PySide compatibility shims.

## Alternatives Considered

- **Repository-only CLI:** Rejected because wheel and `uvx` installations cannot
  assume a source checkout.
- **No bridge authentication:** Rejected because loopback clients can still bind
  to or attempt to pair with the wrong local process.
- **Cloud or certificate pairing:** Rejected because it violates the local-only
  loopback design.

## Consequences

- **Positive:** Faster installation, repeatable agent setup, smaller tool schemas,
  clearer diagnostics, and explicit FreeCAD version compatibility.
- **Negative / Trade-offs:** CLI and configuration variants add maintenance
  surface; users must rotate or repair local tokens after upgrades.
- **Mitigations:** Centralize toolset and token helpers, use deterministic tests,
  and keep mutation/Qt behavior unchanged.

## Verification & Acceptance Checks

- `pytest -q tests/unit/`
- `python3 scripts/check_adr_append_only.py`
- `ruff check walter_bridge walter_mcp walter_tools tests scripts`
- `python3 -m walter_mcp --help`
