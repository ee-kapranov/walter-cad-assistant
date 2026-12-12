# ADR-0046: Bonded Assembly FEM and Injection-Molding DFM

- **Status:** Accepted
- **Date:** 2026-12-12
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge/fem.py`, `walter_bridge/dfm.py`, `walter_mcp/server.py`, `tests`

## Context

Phase 9 requires assembly stress analysis and moldability checks without replacing the live FreeCAD B-Rep or native solver pipeline.

## Decision

`run_fem_analysis` accepts an assembly object list and validates pairwise bonding with a configurable tie tolerance. Disjoint pairs return `DISJOINT_ASSEMBLY_FEM`. Static assembly results include per-part result summaries and the existing structured stress/displacement payload.

`audit_dfm(process="injection_molding")` checks pull direction, face draft angle, undercuts, and wall-thickness ratio. Offending faces are eligible for exact live highlighting.

## Alternatives Considered

- **Option A:** Export assembly meshes to an external solver. Rejected because it breaks live native Undo and co-editing.
- **Option B:** Approximate undercuts only from bounding boxes. Rejected because it lacks face-level evidence.

## Consequences

- **Positive:** Assembly FEM and molding DFM remain native, revision-aware, and verifiable.
- **Negative / Trade-offs:** Per-part stress attribution is bounded by available native result topology.
- **Mitigations:** Return structured source and pair preflight data and keep the global solved metrics authoritative.

## Verification & Acceptance Checks

Run the assembly FEM benchmark, injection-molding DFM unit/headless tests, and `pytest tests/unit/test_skill_isolation.py`.
