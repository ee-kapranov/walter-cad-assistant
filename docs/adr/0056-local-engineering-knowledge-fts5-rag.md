# ADR-0056: Local Engineering Knowledge and SQLite FTS5 Retrieval

- **Status:** Accepted
- **Date:** 2026-12-16
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `knowledge`, `walter_mcp`, `skills`, `tests`, `docs`

## Context

Design alignment needs repeatable manufacturing defaults and durable
lessons learned without requiring cloud retrieval, third-party vector stores,
or lossy prose chunking. The `local` MCP profile is intentionally limited to
16 tools, and Stage 3 anti-pattern records already form one deterministic
engineering knowledge source.

## Decision

- Store versioned manufacturing profiles in standard JSON with exact fields:
  `id`, `process`, `vendor_or_printer`, `category`, `title`, `values`, `notes`,
  and `version`.
- Strictly validate profile enums, unique IDs, positive integer versions, and
  nested finite numeric values before indexing.
- Build a headless-safe, in-memory SQLite FTS5 index from anti-patterns,
  manufacturing profiles, and the user-local
  `~/.config/walter-cad/lessons_learned.json` store.
- Use BM25 ordering and return complete structured entries with exact
  `source_file`, `entry_id`, `version`, and `kind` provenance. Do not chunk or
  summarize the source records during indexing.
- Persist lessons through a validated standard-library API. Create the store
  lazily, reject unsafe paths and symlinks, write through a same-directory
  temporary file, flush and atomically replace, and apply POSIX `0600` file
  permissions.
- Expose read-only search and local lesson recording as MCP tools. Both belong
  to `core`; in `local`, replace the two background-job controls so the
  profile remains exactly 16 tools and every registered tool retains a
  profile.
- Have design alignment consult retrieved manufacturing knowledge before
  proposing process defaults, while retaining the Step 2b anti-pattern
  pushback boundary and the engineer's explicit veto authority.

## Alternatives Considered

- **External vector database or cloud RAG:** Rejected because engineering
  defaults and private lessons must work offline and remain user-local.
- **Lossy text chunking:** Rejected because dimensions, nested tolerances, and
  exact provenance must survive retrieval.
- **A persistent custom index format:** Rejected because SQLite FTS5 is
  deterministic, standard-library accessible, and rebuildable from validated
  JSON.
- **Growing the `local` profile above 16 tools:** Rejected because compact
  prompt-time operation is an explicit Stage 1 architectural constraint.

## Consequences

- **Positive:** Manufacturing defaults and lessons are searchable
  deterministically with auditable provenance and no network dependency.
- **Positive:** The JSON sources remain inspectable and portable, while the
  index is rebuilt on each operation to avoid stale search state.
- **Negative / Trade-offs:** Vendor values are conservative baselines rather
  than substitutes for current vendor specifications or calibrated fit
  coupons.
- **Negative / Trade-offs:** Rebuilding the small in-memory index adds work
  per search but avoids cache invalidation and persistent-index migration
  complexity.
- **Mitigations:** Entries carry versions and notes, all writes are validated
  and atomic, and design reasoning must continue to use native DFM, FEM, and
  geometric audits for final verification.

## Verification & Acceptance Checks

- `uv run pytest tests/unit/test_engineering_knowledge.py tests/unit/test_skill_isolation.py`
- `uv run ruff check`
- `uv run python scripts/check_adr_append_only.py`
- `PYTEST_ADDOPTS='--ignore=tests/unit/test_build_site.py' ./scripts/verify_local.sh`
