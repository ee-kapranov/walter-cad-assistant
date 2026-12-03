# ADR-0002: In-Process QTimer Bridge + Thin MCP Proxy with Atomic Transactions

- **Status:** Accepted
- **Date:** 2026-12-02
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge`, `walter_mcp`

## Context

FreeCAD's GUI (Qt and Coin3D) is strictly single-threaded: mutating the document graph, selection state, or 3D scene from a background network thread causes race conditions and segmentation faults. At the same time, the AI client communicates via MCP (typically over `stdio` or HTTP) in a separate process, while the engineer actively edits the open model in FreeCAD, opens modal task panels (such as Sketch edit mode), and relies on standard `Ctrl+Z` Undo/Redo. OpenCASCADE kernel failures also tend to surface as opaque exceptions unless full console and object diagnostics are captured.

## Decision

Split connectivity into two decoupled layers with strict main-thread marshaling and transactional safety:

1. **In-Process Bridge (`walter_bridge`):** A FreeCAD Addon/Workbench running a background daemon thread hosting a local TCP JSON-RPC server on `127.0.0.1:<port>`. Incoming commands are enqueued onto a thread-safe `queue.Queue`. A `PySide.QtCore.QTimer` (20–50 ms interval) running on the Qt main thread dequeues commands, executes them against `App.ActiveDocument`, calls `doc.recompute()` + `Gui.updateGui()`, and resolves a `concurrent.futures.Future` back to the RPC thread.
2. **Thin MCP Proxy (`walter_mcp`):** An external stateless MCP server that validates input/output JSON Schemas, handles timeouts/reconnection, streams viewport images, and forwards all CAD logic to `walter_bridge`.
3. **Atomic Transactions:** Every write RPC executes inside `doc.openTransaction(f"WALTER: {action_summary}")` -> mutation -> `doc.recompute()` -> `doc.commitTransaction()`. Any unhandled exception or unexpected object `Error` state triggers `doc.abortTransaction()` so the document reverts cleanly and a single `Ctrl+Z` undoes any AI turn.
4. **Co-Editing Guards:**
   - A `DocumentObserver` increments a monotonic `state_revision` on every object change; write calls accept `expected_revision` and return `REVISION_MISMATCH` on conflict.
   - Before mutating, the dispatcher checks `Gui.ActiveDocument.getInEdit()`; if a modal dialog or sketch editor is active, it aborts with `BUSY_IN_EDIT_MODE`.
5. **Structured Diagnostics & Camera Hygiene:** Attach a `ConsoleObserver` during command execution to return structured JSON errors (`error_code`, failing object `State`/`getStatusString()`, sketch `DoF`, console logs). Viewport snapshot tools must save and restore the engineer's exact camera pose and visibility inside a `try...finally` block.

## Alternatives Considered

- **Embed MCP Server Directly Inside FreeCAD:** Rejected because FreeCAD's embedded Python environment conflicts with MCP `stdio` transport lifecycles and ties external AI client stability directly to FreeCAD GUI restarts.
- **Headless `freecadcmd` Worker + File Watcher Reload:** Rejected because reloading `.FCStd` files from disk breaks zero-restart UX, destroys the engineer's Undo stack, and risks overwriting unsaved manual edits.
- **Direct Mutation from Background Socket Thread:** Rejected because unsynchronized Qt/Coin3D access causes immediate GUI freezes and crashes.

## Consequences

- **Positive:** Sub-500 ms live viewport updates with zero restarts; crash-free Qt threading; single-click `Ctrl+Z` rollback for AI turns; safe coexistence with human edits and modal task panels.
- **Negative / Trade-offs:** Long-running synchronous operations (heavy booleans, meshing) still briefly occupy the Qt main thread; adds a two-process setup (`walter_bridge` + `walter_mcp`).
- **Mitigations:** Enforce strict RPC timeouts with watchdog diagnostics; provide a one-click FreeCAD toolbar status indicator in `InitGui.py` and clear reconnection messages in `walter_mcp`.

## Verification & Acceptance Checks

- `pytest tests/unit/` (JSON-RPC framing, queue marshaling, `state_revision` optimistic locking, `ConsoleObserver` capture).
- Live GUI stress test: 50 rapid consecutive RPC mutations with zero Qt crashes and `< 500 ms` update latency on standard models.
- Live GUI safety tests: single `Std_Undo` rollback, `abortTransaction()` on invalid Pad/Sketch, `BUSY_IN_EDIT_MODE` when Sketch is open, exact camera pose restoration after `capture_viewport()`.
