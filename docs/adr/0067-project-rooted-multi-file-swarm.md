# ADR-0067: Project-Rooted Multi-File Swarm

- **Status:** Proposed
- **Date:** 2026-12-24
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge`, `walter_swarm`, `skills`, `tests`, `docs`

## Context

The swarm previously anchored state and orchestration to one selected
`.FCStd` file. This produced `SWARM_AMBIGUOUS_DOCUMENT` when a valid CAD
project contained multiple documents and made nested project operation depend
on rediscovering a single file. It also prevented `TaskPacket` consumers from
knowing the complete project layout without guessing from the worker prompt.

W.A.L.T.E.R. projects can span nested `00_master`, parts, subassemblies,
assemblies, drawings, FEM, and library directories. Swarm concurrency,
state, and worker leases therefore need one canonical project root while
retaining compatibility with existing single-document automation and states.

## Decision

1. `walter swarm` uses the shared `resolve_project_root()` contract. Resolution
   accepts a directory or document path, searches upward for `walter_docs/`,
   `.git`, or a standard CAD subfolder, stops at `$HOME` or the filesystem
   root, and otherwise falls back to the original directory.
2. `status`, `init`, `step`, `run`, and `release-lease` resolve from `cwd` or an
   explicit `--project-root`. A project with zero, one, or many `.FCStd` files
   is valid; multi-file projects are never rejected as ambiguous.
3. `discover_project_documents()` recursively returns sorted project-relative
   POSIX paths. It prunes hidden directories, `.git`, and `walter_docs`,
   accepts only exact `*.FCStd` names, and enforces bounded depth and count.
4. `swarm_state.json` remains schema version 1. New states persist canonical
   `project_root`, `project_documents`, `target_documents`, and optional
   `goal`. Existing states that only contain `document_path` load by
   normalizing the legacy document into `target_documents`.
5. `target_documents=[]` means project-wide or not yet narrowed. `--documents`
   sets one or more relative targets. `--document-path` remains a one-target
   compatibility shorthand, and `document_path` is retained when one primary
   legacy document exists.
6. Every generated `TaskPacket` includes `project_documents` and
   `target_documents`. Legacy packet JSON without these fields remains valid;
   the runner injects the authoritative project binding before persistence or
   worker execution.
7. There is exactly one worker lease at
   `<project_root>/walter_docs/swarm.lock`, regardless of document count.

## Alternatives Considered

- **Require one document selection:** Rejected because valid assembly projects
  are intentionally multi-file and the document boundary is not the project
  boundary.
- **Store one swarm state beside each `.FCStd`:** Rejected because it permits
  concurrent workers inside one project and fragments orchestration history.
- **Replace the schema with version 2:** Rejected because strict additive
  normalization can preserve all existing schema-version-1 states and packet
  inputs without a migration transaction.
- **Scan without bounds:** Rejected because repository-scale directories,
  generated trees, and hidden metadata could make status and init
  unpredictable.

## Consequences

- **Positive:** `walter swarm` works consistently from project roots and
  nested CAD folders with deterministic multi-file inventory.
- **Positive:** Workers receive exact project and target scope in the
  immutable TaskPacket instead of inferring it from prompts.
- **Positive:** Existing `--document-path`, single-file state files, and
  five-field TaskPacket JSON continue to work.
- **Negative / Trade-offs:** The project-wide scanner and state normalization
  add path validation and bounded traversal complexity.
- **Mitigations:** Limits, deterministic ordering, containment validation,
  strict contracts, and focused unit coverage keep behavior predictable.

## Verification & Acceptance Checks

- `PYTHONPATH=. pytest tests/unit/test_swarm.py -v` covers root and nested
  multi-file init/status/step, scanner exclusions, HOME-bounded resolution,
  legacy state loading, explicit document selection, and the 16-tool local MCP
  toolset.
- `./scripts/verify_local.sh` remains the repository-wide acceptance check.
- No `.github/workflows` files are added or modified, and no existing ADR
  content is edited.

## Append-Only Log

- **2026-12-27:** Superseded by [ADR-0071](0071-native-antigravity-custom-agents-and-domain-profiles.md). Replaced standalone `walter_swarm/` orchestration with native Gemini Antigravity custom agents and on-demand `knowledge/domains/` profiles while preserving the defense-in-depth read-only MCP/Bridge lock.
