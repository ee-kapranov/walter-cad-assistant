# ADR-0038: Hybrid Multi-File Parametric Project Architecture

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `skills`, `tests`, `docs`

## Context

W.A.L.T.E.R. has established native PartDesign, VarSet, TNP-resistant
referencing, and pre-mutation alignment rules, but it did not define when a
multi-part project should remain in one FCStd or use a hybrid multi-file
architecture. Without one shared standard, AI agents may introduce cyclic
links, duplicate master dimensions, attach sketches to generated topology, or
mix modeling, TechDraw, FEM, purchased components, and exports.

FreeCAD multi-file links also require stable path and recompute discipline.
Revision-safe live editing remains document-local, so a multi-file operation
must not be represented as one native Undo transaction.

## Decision

For projects expected to contain 5+ parts, design alignment explicitly asks
for a single-file or hybrid multi-file project structure and recommends the
hybrid form when parts have independent ownership, reuse, drawing, or
analysis lifecycles.

The hybrid dependency graph is unidirectional:

`00_master -> 01_parts -> 02_subassemblies -> 03_assemblies ->
04_drawings / 05_fem`

`90_library_cots/` supplies independently cleaned purchased geometry and
`99_exports/` holds generated deliverables without becoming modeling inputs.

The global interface belongs in the `App::VarSet` in
`00_master/00_params.FCStd`. Each part owns one local `App::VarSet` for
internal dimensions plus `Material`, `Process`, and `PartNumber` BOM fields.
`00_master/00_skeleton.FCStd` contains only lightweight stable interface
geometry consumed through `SubShapeBinder`.

The default unit is one file containing one `PartDesign::Body`, except for a
documented split-shell manufacturing case. TechDraw and FEM documents remain
isolated consumers. Link Arrays use expression-driven `Element Count` where
configuration changes occurrence count; Assembly joints use stable LCS
references. COTS STEP geometry is cleaned before placement in
`90_library_cots/`. Every external link records an explicit
`Link Copy On Change` policy for live synchronization or an isolated variant.

All source FCStd files are saved before external linking. External paths are
relative to their final project layout, and recompute proceeds upstream to
downstream. Broken or cyclic references block downstream work. A native
transaction and `Ctrl+Z` remain scoped to one active FCStd.

Generated `*.FCStd[0-9]*` backups are ignored. Source `.FCStd` files have
deterministic `.fcstd.snapshot.json` companions, and binary CAD assets use Git
LFS.

The architecture contract is owned by `walter-native-modeling`; the
single-file versus hybrid decision is owned by `walter-design-alignment`; and
link lifecycle, recompute, transaction scope, and Git hygiene are owned by
`walter-live-workflow`.

## Alternatives Considered

- **One FCStd for every project:** Rejected because unrelated parts, drawings,
  analyses, and ownership lifecycles become coupled and harder to reuse.
- **Fully independent files without master interfaces:** Rejected because
  global dimensions, clearances, and configurations drift.
- **Bidirectional external links:** Rejected because cyclic recompute and
  unstable update order undermine auditability.
- **Generated topology as cross-file interface:** Rejected because it creates
  avoidable TNP failures.

## Consequences

- **Positive:** Multi-part work has explicit interfaces, reviewable
  dependencies, and portable engineering context.
- **Positive:** Drawings and FEM do not contaminate the parametric source DAG.
- **Positive:** Link variants, COTS ownership, BOM metadata, and Git behavior
  become predictable across AI agents and engineers.
- **Negative / Trade-offs:** More files require disciplined save, recompute,
  path, and ownership management.
- **Mitigations:** Early alignment, one Body per file, unidirectional links,
  stable skeleton/LCS references, project memory, snapshots, Git LFS, and
  focused skill-isolation tests.

## Verification & Acceptance Checks

- `uv run pytest tests/unit/test_skill_isolation.py` verifies ownership,
  completeness, routing isolation, and zero forbidden legacy references.
- `./scripts/verify_local.sh` verifies the complete repository, generated
  documentation assets, unit suite, and available headless checks.
