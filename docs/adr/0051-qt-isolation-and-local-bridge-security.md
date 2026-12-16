# ADR-0051: Qt Isolation, Agent Activity, and Local Bridge Security

- **Status:** Accepted
- **Date:** 2026-12-14
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `docs`

## Context

Native FreeCAD modeling and short transactions must remain observable and
undoable on the Qt main thread. Long Gmsh and CalculiX calls block that thread
when executed in-process, while local clients, GUI state, and imported CAD
metadata also need explicit trust boundaries. The live agent additionally needs
a compact state indication rather than a scrolling log as its primary status.

## Decision

- Keep fast DAG mutations on the FreeCAD Qt main thread through the existing
  QTimer and atomic `WALTER:` transaction path.
- Execute long FEM work in an isolated `freecadcmd` subprocess against a
  temporary `doc.saveCopy(...)` snapshot. Never pass the live unsaved document
  or replace it with the worker document.
- Track each worker with a bounded state of `running`, `completed`,
  `cancelled`, `timed_out`, or `failed`; enforce a hard deadline and terminate
  the complete process group on POSIX or the process tree on Windows.
- Remove worker files in a `finally` path and cancel active jobs when the bridge
  stops. Expose explicit `get_background_job_status` and
  `cancel_background_job` RPC/MCP operations.
- Keep activity state in a Qt-independent, thread-safe state machine. Automatic
  method inference drives `inspecting`, `modeling`, `auditing`, `solving`, and
  `exporting`; clients may set `thinking` or `proposing` with a finite TTL.
  `BUSY_IN_EDIT_MODE` becomes `paused_edit_mode`, and all expired states become
  `idle`.
- Render state as a compact color-coded HUD with stage label, elapsed timer,
  and inline cancellation action. A GUI transaction list may remain as optional
  audit context, but it is not the source of agent activity state.
- Require a 256-bit per-user pairing token for hello and every RPC. Store it at
  `~/.config/walter-cad/bridge.token` (or the platform-specific user config
  directory), mode `0600` on POSIX, with a restricted Windows ACL.
- Treat object labels, comments, imported names, expressions, status strings,
  filenames, and related external strings as untrusted. Strip control
  characters, bound their length, and tag inspection results with
  `untrusted_model_metadata`.
- Keep the server loopback-only on `127.0.0.1`; send no bridge, CAD, status, or
  authentication data to cloud services.

## Alternatives Considered

- **Python thread for FEM:** Rejected because FreeCAD document and FEM module
  operations remain unsafe off the Qt thread.
- **Blocking QTimer execution:** Rejected because the FreeCAD GUI becomes
  unresponsive and cancellation cannot be delivered.
- **Authentication without a token file:** Rejected because clients need
  persistent local pairing and actionable mismatch recovery.
- **Raw imported labels in model context:** Rejected because CAD metadata can
  contain indirect prompt-injection text and unbounded control data.

## Consequences

- **Positive:** Responsive FreeCAD co-editing, cancellable solves, visible agent
  activity, explicit local pairing, and safer model context.
- **Negative / Trade-offs:** Worker startup and snapshot serialization add
  latency, and a worker result is isolated from the live document by design.
- **Mitigations:** Preserve direct in-process execution for headless correctness
  tests, bound worker lifetime, return structured diagnostics, and keep live
  model integration on guarded main-thread transactions in later stages.

## Verification & Acceptance Checks

- `pytest -q tests/unit/`
- `ruff check walter_bridge walter_mcp walter_tools tests scripts`
- `python3 scripts/check_adr_append_only.py`
- `./scripts/verify_local.sh`
