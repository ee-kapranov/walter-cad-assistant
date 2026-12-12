# ADR-0045: Native CAM and Fasteners Integration

- **Status:** Proposed
- **Date:** 2026-12-12
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge/cam.py`, `walter_bridge/workbenches.py`, `walter_bridge/dispatcher.py`, `walter_mcp/server.py`, `walter_mcp/toolsets.py`, `skills/walter-analysis-dfm`, `tests`

## Context

Phase 8 requires a native FreeCAD CAM workflow and Fasteners-addon hardware integration without weakening the live-DAG, optimistic-locking, main-thread, or undo invariants. CAM module names differ across FreeCAD releases because the legacy `Path` module became `CAM`.

## Decision

Add capability-gated native CAM RPC methods for job, toolbit, operation, inspection, and G-code export. Resolve `CAM` before legacy `Path`. Add strict Pydantic schemas, `cam` toolset membership, and atomic W.A.L.T.E.R. writes for CAM objects and fasteners. Exported G-code must pass static stock-bounds, safe retract, spindle RPM, and feed-rate validation.

Add capability-gated Fasteners-addon detection and native aligned hardware insertion. Repeated instances use `App::Link` objects resolved against circular `EdgeN` hole geometry. Missing CAM or Fasteners capabilities return structured `WORKBENCH_UNAVAILABLE` diagnostics.

## Alternatives Considered

- **External script-generated G-code:** Rejected because it bypasses native live-DAG state and cannot provide deterministic Undo or revision locking.
- **Always-on CAM/fastener APIs:** Rejected because module and addon availability differs across supported FreeCAD versions.
- **Unvalidated generated G-code:** Rejected because negative stock crashes and missing spindle/feed or retract data are unsafe.

## Consequences

- **Positive:** Native CAM setup and Fasteners hardware participate in live revision tracking, atomic transactions, and structured capability reporting.
- **Negative / Trade-offs:** Native CAM versions expose different APIs and capability depth; generated native toolpaths still require FreeCAD CAM to provide authoritative post-processing.
- **Mitigations:** Resolve both module aliases, gate operations by capability, and keep G-code safety parsing independent of the CAM implementation.

## Verification & Acceptance Checks

- Unit tests for CAM capabilities, stock-bounds validation, G-code safety refusal, toolset membership, and Fasteners capability/errors.
- Headless test for native CAM objects and G-code export when a FreeCAD CAM workbench is available.
- `pytest tests/unit/test_next_gen.py tests/unit/test_workbenches.py tests/unit/test_skill_isolation.py`
- `freecadcmd -c "import pytest, sys; sys.exit(pytest.main(['tests/headless/', 'walter_tools/tests/']))"`
- `./scripts/verify_local.sh`
