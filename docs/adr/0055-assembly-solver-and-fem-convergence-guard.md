# ADR-0055: Assembly Solver and FEM Convergence Guard

- **Status:** Accepted
- **Date:** 2026-12-16
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** _(None)_
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `scripts`, `docs`

## Context

Native FEM work must remain off the FreeCAD Qt main thread, while solved native
objects and heatmap captures must still become part of the engineer's live
document. A one-mesh result cannot distinguish normal numerical stabilization
from sharp-corner stress singularity. Assembly joint creation also needs
evidence that the native solver actually moved components into a solved state.

## Decision

`run_fem_analysis` keeps a backwards-compatible one-mesh default. When
`check_convergence` is true, the isolated `freecadcmd` worker runs coarse and
fine meshes at `h` and `h / 1.5`. The response reports displacement and peak
von Mises deltas, converges only when both are below five percent, and raises a
singularity warning when displacement converges below five percent while
stress rises by more than twenty percent.

The worker persists a solved FCStd artifact. Successful artifacts remain in
their bounded job workspace only until the QTimer dispatcher consumes them on
the Qt main thread. Completion rechecks optimistic revision and edit-mode
guards, imports the native FEM objects in one `WALTER:` transaction, captures
the heatmap when requested in a running GUI, restores camera and visibility,
and releases the workspace. Failed, cancelled, and timed-out jobs keep
immediate cleanup. Headless capture requests report that visualization was
skipped while preserving solver results.

Multi-body FEM pre-flight rejects component pairs whose common volume is
absent and whose distance exceeds `tie_tolerance` with
`DISJOINT_ASSEMBLY_FEM`. Native Assembly joint creation invokes the available
Assembly solver and reports solver state, available degrees of freedom,
placement changes, and connector alignment.

## Alternatives Considered

- **Solve FEM on the Qt main thread:** Rejected because Gmsh and CalculiX can
  block GUI event processing and violate the Qt thread boundary.
- **Use coarse-only results with a heuristic warning:** Rejected because it
  cannot establish mesh sensitivity or distinguish displacement convergence
  from a stress singularity.
- **Report joint creation as solver success:** Rejected because it does not
  prove that native placements moved into constrained alignment.

## Consequences

- **Positive:** FEM results become reproducible, trustworthy, and live-document
  persistent while retaining a responsive FreeCAD GUI.
- **Positive:** Assembly calls expose auditable native-solver outcomes.
- **Negative / Trade-offs:** Convergence checks spend additional worker time and
  temporary disk space; completed artifact import must account for object-name
  collisions.
- **Mitigations:** Worker deadlines remain bounded, artifacts are retained only
  until main-thread consumption, and collision dependencies are remapped to
  existing live objects before duplicate source geometry is removed.

## Verification & Acceptance Checks

- `uv run pytest tests/unit/test_fem.py tests/unit/test_stage1_status_worker.py tests/unit/test_dispatcher.py tests/unit/test_workbenches.py tests/unit/test_client_server.py`
- `freecadcmd -c "import pytest, sys; sys.exit(pytest.main(['tests/headless/test_fem.py', 'tests/headless/test_workbenches.py']))"`
- `PYTEST_ADDOPTS='--ignore=tests/unit/test_build_site.py' ./scripts/verify_local.sh`
