# ADR-0001: Live FreeCAD Document DAG as Single Source of Truth

- **Status:** Accepted
- **Date:** 2026-12-02
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `walter_tools`, `skills`

## Context

Legacy `text-to-CAD` workflows treat an external Python script (`build123d`) as the single source of truth, rebuild B-Rep geometry headlessly, and display results in a custom web viewer. While effective for one-way script generation, this breaks down in collaborative mechanical engineering where a human engineer actively inspects, measures, and edits parametric features inside FreeCAD.

## Decision

The **live FreeCAD document object graph (DAG)** in memory is the sole source of truth for W.A.L.T.E.R.

1. Both the human engineer and the AI operate on the same active `.FCStd` document without restarts or file reloads.
2. Topology selection and provenance resolve natively via `Gui.Selection.getSelectionEx()` rather than external viewer IDs or line-of-code mapping.
3. All legacy `build123d`, `CadQuery`, `Excalidraw`, and external web-viewer dependencies are strictly excluded from the repository.
4. Git-friendly text diffs are preserved by exporting deterministic `.fcstd.snapshot.json` metadata alongside `.FCStd` files rather than replacing the CAD file with a generator script.

## Alternatives Considered

- **Code-First Script + File Reload:** Regenerate `.STEP`/`.FCStd` from Python and reload in FreeCAD — rejected because manual engineer edits in FreeCAD are overwritten on every regeneration cycle.
- **Hybrid Two-Way Code Sync:** Parse `.FCStd` back into Python code — rejected due to extreme fragility and loss of human intent/constraints.

## Consequences

- **Positive:** True real-time co-editing; engineers retain full FreeCAD GUI power, native `Ctrl+Z`, and native workbenches (`PartDesign`, `FEM`, `TechDraw`, `Assembly`).
- **Negative / Trade-offs:** Requires optimistic locking (`state_revision`) and modal-dialog detection (`getInEdit()`) to prevent race conditions with human edits.
- **Mitigations:** Enforce pre-edit `inspect_document()` in `walter-live-workflow` and atomic `openTransaction`/`abortTransaction` wrappers in `walter_bridge`.

## Verification & Acceptance Checks

- `E2E-1: Collaborative Bracket Co-Design` (human edits `VarSet` + selects face -> AI inspects & mutates -> zero restart, human edit preserved).
- CI grep check confirming zero `build123d` / `CadQuery` / `Excalidraw` references in `walter_bridge/`, `walter_mcp/`, and `skills/`.
