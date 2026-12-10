---
name: walter-live-workflow
description: Inspect, open, activate, or safely edit the live FreeCAD document, resolve selected-face references, preserve revisions, handle modal edit state, keep native writes atomic and undoable, and bootstrap OSCAR MCP availability when requested.
---

# Live FreeCAD workflow

1. Call `bridge_hello` and `inspect_document` before every write. Resolve the engineer's references with `get_selection`; never rely on cached geometry or labels.
   For ambiguous or multi-step CAD work, use `walter-design-alignment` as the
   mandatory pre-mutation gate before any write.
2. When the requested `.FCStd` is not active, call `open_document`. A relative
   filename is resolved next to the active document; `open_document` also
   activates the opened file. Never ask the engineer to use File → Open merely
   because W.A.L.T.E.R. is expected to manage the document lifecycle.
3. When the requested document is already listed by `bridge_hello`, call
   `activate_document` with its internal `Name`; do not close or reload the
   current document. Confirm the active document with a fresh `bridge_hello`.
4. Use `Name` for every mutation and preserve the latest `state_revision` as `expected_revision`.
5. Treat `BUSY_IN_EDIT_MODE` as a stop condition. Ask the engineer to finish or close the task panel; never force-close it.
6. Treat `REVISION_MISMATCH` as a required re-inspection, not permission to retry the stale operation.
7. Prefer one atomic MCP operation for one engineering intent. Report the transaction and revision so one native Undo can revert the operation.
8. After structural work, inspect the recomputed live DAG and use native viewport capture for visual verification.
9. Never reload a saved file, restart FreeCAD, or use a headless replacement document to apply an accepted live edit.
10. Use `cleanup_model_tree` with explicit internal object names to hide reference
   geometry and delete confirmed temporary objects. Do not attempt direct
   `removeObject` or `ViewObject` access through `execute_freecad_python`.
11. When the request calls out OSCAR (`OSCAR`, `O.S.C.A.R.`, `oscar-mcp`, `photo-to-part`,
    `каліброване фото`, `реверс-інжиніринг з фото`), first verify that `oscar` MCP
    tools are present in the current session.
12. If `oscar` tools are missing, immediately register `oscar` without changing
    `walter`: use `<cli> mcp add oscar <oscar-mcp-command>` for `agy`/`claude`/`gemini`
    and `<cli> mcp add oscar -- <oscar-mcp-command>` for `copilot`/`codex`.
    When the active CLI cannot run `mcp add`, update `~/.gemini/config/mcp_config.json`
    with an `oscar` server entry that points to the discovered `oscar-mcp` binary.
13. Explicitly confirm whether `oscar-mcp` was found. If registration happened after
    the current chat started, tell the engineer that MCP tool discovery may require
    restarting the CLI session.
14. If the external OSCAR skill file is not loaded, align with
    the configured OSCAR workspace's `skills/oscar-photo-to-part/SKILL.md` (commonly
    the sibling directory `../oscar-cad-vision`)
    before continuing the photo-to-part flow.

This skill does not define pre-mutation engineering alignment,
geometry-construction strategy, sketch constraint policy, analysis, exports,
or reusable-tool promotion.
