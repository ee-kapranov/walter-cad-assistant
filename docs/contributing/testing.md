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

**Local CAD Benchmark (`BM-01`..`BM-08`):**

```bash
python3 scripts/run_cad_evals.py --freecad auto --profile default,local
```

Runs 8 end-to-end headless CAD scenarios (parametric patterns, conical countersinks, FDM insert bosses/captive nuts, printed helix threads, loft + 3MF slice QA, snap-fit clearances, 3-file skeleton assemblies, and live component swaps) and verifies `DoF == 0`, `BOPCheck == 0`, `stl_slice_inspector`, and the `--toolsets local` budget (`<= 16` tools). See `docs/PLAN_V1_0.md` for case criteria.
