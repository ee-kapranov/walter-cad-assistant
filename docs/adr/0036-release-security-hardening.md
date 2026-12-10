# ADR-0036: Authenticated RPC and Release Security Hardening

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `walter_tools`, `scripts`, `tests`, `docs`

## Context

Release review found that loopback binding did not authenticate local RPC peers, the reusable-tool AST policy accepted dunder-based access to interpreter internals, and installers extracted mutable artifacts before integrity verification. The repository also lacked a release gate that tied a bundle to a clean, tagged, locked commit.

## Decision

1. Bridge protocol version 2 requires every request to carry a bearer token in the top-level JSON-RPC `auth` field. The token is generated once per user installation, stored in a symlink-rejected file with mode `0600`, compared with `hmac.compare_digest`, and validated before dispatch to the main-thread queue. Tokens are never placed in tool parameters or audit records.
2. The MCP process receives only the token-file path through `WALTER_BRIDGE_TOKEN_FILE`. It reads the token lazily so startup remains compatible with bridge restart, and reports `AUTHENTICATION_FAILED` when the protected credential is unavailable or invalid.
3. Reusable-tool source rejects dunder names and attributes before loading. Candidate promotion runs its headless verifier in a child process with audit hooks that deny process creation, network sockets, dynamic library loading, destructive file operations, and writes outside a dedicated temporary directory.
4. Remote installers reject `/releases/latest/`, require an independently supplied 64-hex SHA-256 digest, verify the archive before extraction or copy, and install Python dependencies only with `uv sync --frozen`.
5. `scripts/build_release_bundle.py` builds only from a clean worktree at a commit carrying the exact `v{pyproject.version}` tag, verifies the frozen lock, uses `git archive`, and emits a SHA-256 manifest. Maintainer-specific paths and secret-bearing local files remain outside portable/release state.

## Alternatives Considered

- **Unix socket or named pipe:** Rejected because the existing cross-platform loopback contract is already deployed and authentication closes the local-peer gap without changing FreeCAD sandbox discovery.
- **AST denylist as a complete sandbox:** Rejected because static Python analysis cannot establish runtime isolation. The AST policy remains a fast gate, while verifier audit hooks provide process-level enforcement.
- **Mutable latest release plus optional checksum:** Rejected because a missing verification value would preserve the exploit path. Integrity verification is mandatory.
- **Unsigned checksum fetched from the same mutable release:** Rejected as self-defeating. Installers require the expected digest from trusted release metadata or an operator-controlled channel.

## Consequences

- **Positive:** Local processes cannot dispatch bridge methods without the user credential; tool promotion bypasses fail closed; downloaded code cannot execute before integrity verification; release artifacts become commit- and lock-bound.
- **Negative / Trade-offs:** MCP registration must be refreshed when the token file path changes; installers require an external SHA-256 and `uv`; promotion tests have restricted filesystem, network, and process capabilities.
- **Mitigations:** The FreeCAD panel refreshes MCP registration with the token-file environment, bridge startup creates the token automatically, and release tooling emits the required digest.

## Verification & Acceptance Checks

- `uv run pytest -q tests/unit/test_protocol.py tests/unit/test_client_server.py tests/unit/test_runtime.py` verifies missing/wrong-token rejection, 0600 token persistence, and MCP token-file registration.
- `uv run pytest -q tests/unit/test_tools.py` verifies dunder bypass rejection and promotion audit events.
- `uv run pytest -q tests/unit/test_installer.py` proves checksum mismatch prevents extraction and installation and that successful installation is frozen.
- `uv run pytest -q tests/unit/test_release.py` proves tagged releases are deterministic and dirty trees fail closed.
- `python scripts/check_adr_append_only.py` verifies append-only ADR history.
