# ADR-0060: Semantic Modal Edit-Mode Guard

- **Status:** Accepted
- **Date:** 2026-12-18
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge`, `tests`, `docs`

## Context

FreeCAD reports an active native Assembly through
`Gui.ActiveDocument.getInEdit()` even when the engineer has no modal Task
Dialog open. Treating every non-null edit provider as modal therefore rejects
safe mutations during normal Assembly editing. At the same time, Sketch editing
and Assembly Joint Task Dialogs must retain strict co-editing protection.

FreeCAD 1.1.x runtime verification showed:

- passive Assembly activity can report no edit provider and no Task Dialog;
- Assembly edit mode reports `AssemblyGui::ViewProviderAssembly` while
  `Gui.Control.activeDialog()` remains false;
- Sketch edit mode reports `SketcherGui::ViewProviderSketch` and an active
  Task Dialog;
- Assembly Joint creation reports an Assembly view provider together with an
  active Task Dialog.

## Decision

1. Dispatcher mutation guards and document inspection use one shared
   `is_edit_mode_active()` helper.
2. The helper reads Qt/Gui state only when `FreeCAD.GuiUp` is true.
3. `Gui.Control.activeDialog()` takes precedence and any active Task Dialog
   blocks the mutation with `BUSY_IN_EDIT_MODE`.
4. A known `AssemblyGui::ViewProviderAssembly` without an active Task Dialog is
   passive and does not block.
5. Active Sketcher editors and unrecognized non-null edit providers remain
   blocking by default.
6. `inspect_document()["in_edit_mode"]` reports the same semantic state used by
   mutation guards.

## Alternatives Considered

- **Continue treating every non-null `getInEdit()` as modal:** Rejected because
  it falsely blocks native Assembly workflows.
- **Rely only on `activeDialog()`:** Rejected because Sketcher/editor safety
  must not depend on Task Dialog behavior remaining identical across FreeCAD
  versions.
- **Inspect Assembly object labels or selection:** Rejected because labels,
  selection state, and active-object views are mutable and do not identify a
  modal interaction reliably.

## Consequences

- **Positive:** Native Assembly co-editing is not blocked, while Sketch and
  Task Dialog protection remains conservative.
- **Negative / Trade-offs:** The guard recognizes one FreeCAD view-provider
  type explicitly and must be version-tested.
- **Mitigations:** Unknown edit providers fail closed, and unit plus live-GUI
  tests cover passive Assembly, Sketch edit, and active Task Dialog behavior.

## Verification & Acceptance Checks

- `uv run pytest -q tests/unit/test_dispatcher.py tests/unit/test_metadata_guard.py`
- FreeCAD GUI smoke coverage for passive Assembly activation and Sketch edit.
- `./scripts/verify_local.sh`.
