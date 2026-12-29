# Testing & Verification Standards

Moved verbatim from `AGENTS.md` (§4). Read this file when running or adding tests and verification checks.

Do not consider a task complete until relevant automated checks pass:

**Pure Python Unit Tests (no GUI required):**

```bash
pytest tests/unit/
```

Covers JSON-RPC framing, queue marshaling, optimistic locking (`state_revision`), `registry.json` schema validation, and the AST safety gate.

**Headless FreeCAD Tests (freecadcmd):**

```bash
freecadcmd -c "import pytest, sys; sys.exit(pytest.main(['tests/headless/', 'walter_tools/tests/']))"
```

Covers parametric feature creation, DoF == 0 enforcement, VarSet stress sweeps (±30% parameter permutations with zero recompute errors and valid BOPCheck), interference detection thresholds (> 0.05 mm³), DXF/STEP round-trip accuracy (< 0.005 mm), and the FEM Euler-Bernoulli cantilever beam benchmark (< 5% analytical error).

**Live GUI Integration Tests:**

Verify 50 consecutive rapid mutations without Qt crashes, `BUSY_IN_EDIT_MODE` blocking, single-step `Std_Undo` rollback, `get_selection()` provenance accuracy, camera restoration after `capture_viewport()`, and live hot-reload of `walter_tools/`.
