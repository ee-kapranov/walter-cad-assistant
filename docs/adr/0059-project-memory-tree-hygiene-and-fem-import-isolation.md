# ADR-0059: Project Memory, Tree Hygiene, and FEM Import Isolation

- **Status:** Accepted
- **Date:** 2026-12-17
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `knowledge`, `skills`, `tests`, `docs`

## Context

Background FEM solves operate on a saved snapshot and previously returned the
entire solved `.FCStd` for `mergeProject()`. Because that artifact contains the
original parameter and geometry graph as well as FEM analysis nodes, the merge
could introduce numbered copies of `PartDesign::Body`,
`Sketcher::SketchObject`, and `App::VarSet` objects. Heuristic post-merge cleanup
was not a sufficient isolation boundary.

Multi-file CAD projects also need visible, transferable non-DAG engineering
intent. A memory file adjacent to every part fragments decisions, while a
repository-wide `.walter` location does not follow the active document into
subfolders and cannot distinguish project-wide from file-specific agreements.

## Decision

1. A background FEM worker records the exact names of objects added by the
   solver run. The main-thread importer validates this manifest, merges the
   solved artifact inside the standard atomic transaction, remaps retained FEM
   links to pre-existing source objects, removes every imported object outside
   the manifest, and fails if any declared FEM object is missing. Only FEM
   analysis/result objects may cross the Stage 4B import boundary.
2. Read-only tree hygiene computes deterministic warnings for:
   - Bodies with matching volumes within 0.1% and matching world bounding-box
     coordinates within 0.1 mm;
   - Empty and orphaned `PartDesign::Body` nodes;
   - `App::VarSet` objects with identical custom values and expressions.
   Warnings name the existing `cleanup_model_tree` RPC and never mutate the
   document.
3. `resolve_project_root(doc_path)` examines at most five path positions,
   respects the filesystem root and `$HOME` boundary, and checks for an existing
   `.walter/` or legacy `walter_docs/`, a `.git` marker, and the parent of the standard multi-file
   CAD subfolders. The resolved project owns one canonical `.walter/`
   directory, while legacy `walter_docs/*.md` notes remain readable.
4. `.walter/project_memory.json` is the canonical schema-versioned store.
   Entries contain only stable non-DAG intent: ID, timestamp, category, content,
   and `document_ref`. `document_ref` is `"*"` or a safe POSIX path relative to
   the project root. Geometry dimensions, feature trees, sketches, secrets, and
   transient chat are prohibited.
5. Every successful write atomically replaces the JSON store with POSIX `0600`
   permissions inside a POSIX `0700` `.walter/` directory and regenerates a
   visible `.walter/MEMORY.md` view. The Markdown groups project-wide and
   per-file entries. Other engineer-authored `walter_docs/*.md` files remain independent.
6. SQLite FTS5 project scope includes canonical memory entries and independent
   `walter_docs/*.md` files, excluding generated `MEMORY.md`. Project memory
   rows rank ahead of global-only matches. Results expose
   `kind`, `source_file`, `entry_id`, and `document_ref`; global scope retains
   bundled profiles and user-local lessons.
7. Existing knowledge and project-memory MCP tools are extended in place. The
   `local` toolset remains at no more than 16 tools.

## Alternatives Considered

- **Keep heuristic full-project merge cleanup:** Rejected because name, label,
  and type matching cannot prove that all duplicate source nodes were removed.
- **Serialize native FreeCAD geometry outside the DAG:** Rejected because it
  violates the live-document source-of-truth contract and would duplicate
  parametric state.
- **One memory directory per `.FCStd`:** Rejected because assemblies, parts,
  drawings, and FEM documents would receive divergent project decisions.

## Consequences

- **Positive:** Repeated FEM imports cannot accumulate source DAG duplicates;
  inspection exposes actionable hygiene warnings; project intent is visible,
  transferable, schema-validated, and searchable offline.
- **Negative / Trade-offs:** Project indexing must validate file boundaries and
  tolerate no malformed JSON or unsafe references; FEM import requires an
  explicit artifact manifest.
- **Mitigations:** Manifest mismatches and unsafe paths fail structured writes,
  `MEMORY.md` is generated rather than independently edited, and tests cover
  repeated imports, duplicate detection, root resolution, grouping, and FTS5
  provenance.

## Verification & Acceptance Checks

- `uv run pytest` targeted unit suites for FEM import, tree hygiene, project
  memory, and FTS5 retrieval.
- Native `freecadcmd` headless repeated-artifact import regression.
- `uv run ruff check`.
- `uv run python scripts/check_adr_append_only.py`.
- `./scripts/verify_local.sh`.

## Append-Only Log

- 2026-12-19: Clarified the project-memory location decision for deterministic
  saved-document scaffolding. New canonical `project_memory.json` and generated
  `MEMORY.md` files live together in `<project_root>/walter_docs/`. A legacy
  `.walter/` directory may still identify an existing project root but is not
  the canonical destination. The non-DAG intent schema and all entry safety
  constraints remain unchanged.

- 2026-12-27: Unified canonical decision and verification logs in
  `<project_root>/walter_docs/` (`decisions.json` + `DECISIONS.md` and
  `verification.json` + `VERIFICATION.md`) per ADR-0073, with transparent read
  fallback for legacy `.walter/project_memory.json`.
