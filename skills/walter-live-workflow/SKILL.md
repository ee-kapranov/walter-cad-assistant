---
name: walter-live-workflow
description: Inspect or safely edit the live FreeCAD document, resolve selected-face references, preserve revisions, handle modal edit state, and keep native writes atomic and undoable.
---

# Live FreeCAD workflow

1. Call `bridge_hello` and `inspect_document` before every write. Resolve the engineer's references with `get_selection`; never rely on cached geometry or labels.
2. Use `Name` for every mutation and preserve the latest `state_revision` as `expected_revision`.
3. Treat `BUSY_IN_EDIT_MODE` as a stop condition. Ask the engineer to finish or close the task panel; never force-close it.
4. Treat `REVISION_MISMATCH` as a required re-inspection, not permission to retry the stale operation.
5. Prefer one atomic MCP operation for one engineering intent. Report the transaction and revision so one native Undo can revert the operation.
6. After structural work, inspect the recomputed live DAG and use native viewport capture for visual verification.
7. Never reload a saved file, restart FreeCAD, or use a headless replacement document to apply an accepted live edit.

This skill does not define geometry-construction strategy, sketch constraint policy, analysis, exports, or reusable-tool promotion.
