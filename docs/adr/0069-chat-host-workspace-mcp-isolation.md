# ADR-0069: Chat Host Workspace MCP Isolation

- **Status:** Proposed
- **Date:** 2026-12-25
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_swarm`, `tests`, `docs`

## Context

ADR-0068 established that interactive chat hosts use private configuration
directories and receive no direct FreeCAD MCP servers. A private
`COPILOT_HOME` alone is insufficient because the verified Copilot CLI also
discovers `.mcp.json` and `.github/mcp.json` from the workspace and repository
tree. A project could therefore supply a differently named W.A.L.T.E.R. server
that is outside the isolated user-profile configuration.

Claude Code provides a distinct, verified isolation mechanism: `--bare` plus
`--strict-mcp-config` limits the session to an explicitly supplied empty MCP
configuration.

## Decision

1. Before launching Copilot chat, W.A.L.T.E.R. discovers MCP server names in
   `.mcp.json` and `.github/mcp.json` files from the resolved project through
   its repository root.
2. The launcher passes `--disable-mcp-server` once for every discovered
   workspace name, in addition to `walter`, and keeps Copilot built-in MCPs
   disabled. Invalid workspace MCP configuration fails closed with an
   actionable error before the interactive host starts.
3. The isolated user-profile `mcp-config.json` remains an empty
   `mcpServers` object, and the temporary profile remains `0700` and is deleted
   in `finally`.
4. Claude chat uses its verified `--bare` and `--strict-mcp-config` flags with
   the same empty temporary MCP configuration.
5. This isolation applies only to interactive chat hosts. Role-scoped
   `walter swarm` workers retain their existing MCP configurations.

## Alternatives Considered

- **Rely only on private HOME/COPILOT_HOME:** Rejected because verified Copilot
  behavior still loads workspace MCP files.
- **Disable only the server name `walter`:** Rejected because workspace
  configurations may expose the command under another name.
- **Temporarily rename project MCP files:** Rejected because it mutates the
  engineer's checkout and creates race and recovery risks.

## Consequences

- **Positive:** The chat host cannot load a project-provided FreeCAD MCP
  server under an unexpected name.
- **Positive:** Copilot and Claude isolation are based on flags verified on the
  installed host CLIs.
- **Negative / Trade-offs:** Chat startup must read and parse workspace MCP
  configuration before launching.
- **Mitigations:** Parsing is local, comments and trailing commas are accepted,
  malformed configuration fails closed, and no project file is modified.

## Verification & Acceptance Checks

- `PYTHONPATH=. pytest tests/unit/test_swarm.py -v`
- Copilot launcher coverage verifies empty private configuration, explicit
  disabling of `.mcp.json` and `.github/mcp.json` servers, and cleanup.
- Claude launcher coverage verifies `--bare`, `--strict-mcp-config`, and the
  explicitly empty MCP file.
- `./scripts/verify_local.sh`
- The `local` MCP toolset remains exactly 16 tools.

## Append-Only Log

- **2026-12-27:** Superseded by [ADR-0071](0071-native-antigravity-custom-agents-and-domain-profiles.md). Replaced standalone `walter_swarm/` orchestration with native Gemini Antigravity custom agents and on-demand `knowledge/domains/` profiles while preserving the defense-in-depth read-only MCP/Bridge lock.
