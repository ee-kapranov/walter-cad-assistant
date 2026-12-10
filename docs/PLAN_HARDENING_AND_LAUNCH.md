# Phase 5: Production Hardening & Native FreeCAD Launch

## 1. Objective

Make W.A.L.T.E.R. installable and controllable from a normal FreeCAD GUI
session, harden reusable-tool promotion and timeout recovery, and verify native
Assembly solving and dress-up structural rebasing without changing the live-DAG,
native-parametric, Qt main-thread, or atomic-Undo architecture.

All implementation remains local-only. This phase adds no GitHub Actions,
external web viewer, `build123d`, or CadQuery dependency. Existing ADRs remain
append-only and immutable.

## 2. Baseline

The Phase 4 baseline already provides:

- a loopback NDJSON JSON-RPC bridge marshaled onto FreeCAD's Qt main thread;
- atomic write transactions, optimistic revision checks, and edit-mode blocking;
- native modeling, workbench, analysis, export, FEM, and snapshot operations;
- a thin MCP proxy and schema-validated reusable-tool registry.

Phase 5 gaps are addon packaging/UX, trusted promotion evidence, deterministic
request timeout reconciliation, and two native-modeling stability gaps.

## 3. Workstream A - Native FreeCAD Launch & Addon UX

### Requirements

1. Add `package.xml` for FreeCAD addon metadata and `Init.py`/`InitGui.py`
   discovery.
2. Add `scripts/install_addon.py` with `--status`, install, and `--uninstall`
   behavior. Install a `WalterBridge` symlink in standard AppImage and Flatpak
   user `Mod/` layouts.
3. Resolve the repository, `walter_tools`, `registry.json`, and MCP entrypoint
   relative to `walter_bridge`'s `__file__`; permit an explicit workspace and
   command override in `~/.config/walter-cad/config.json`.
4. Persist `auto_start`, `port`, `ai_cli_command`, and `terminal_command` in
   `FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/WalterBridge")`.
5. Add `walter_bridge/panel.py`, guarded by `FreeCAD.GuiUp`, with a PySide6/2
   `QDockWidget` showing:
   - Bridge Start/Stop;
   - recent user-meaningful AI changes with applied/not-applied status and
     one-step Undo guidance;
   - one **Connect AI** action that registers or refreshes MCP and launches the
     fresh AI CLI session.
6. Add **AI Connection Settings...** to the W.A.L.T.E.R. menu. Keep bridge port
   and AI CLI selection there, including the one-time action that registers
   MCP, verifies it, and restarts into a fresh CLI session.
7. Launch the configured terminal/AI command with `QProcess.startDetached`.
   Use an isolated `QProcessEnvironment` that strips AppImage-injected
   `LD_LIBRARY_PATH`, `PYTHONHOME`, `PYTHONPATH`, and unsafe `QT_*` variables
   while preserving host `PATH` and `HOME`.
8. Use the active `.FCStd` directory as the launch working directory, falling
   back to the configured workspace/repository for unsaved documents.
9. Keep `InitGui.py` and `panel.py` safe for headless imports and never perform
   GUI or document operations from the TCP thread.

### Verification

- Unit tests for platform path detection, config precedence, environment
  sanitization, auto-start settings, and MCP config rendering.
- Headless imports of `InitGui.py`/`panel.py` with no `Gui` or Qt object access.
- GUI smoke coverage for workbench registration, dock visibility, start/stop,
  status refresh, clipboard action, detached-launch arguments, and edit-mode
  status.
- `python3 scripts/install_addon.py --status` verifies symlink targets.
- Start FreeCAD and `walter-mcp` from `/tmp` to prove CWD independence.

## 4. Workstream B - Verified Tool Promotion & Registry Locking

### Requirements

1. Replace caller-trusted promotion evidence with local verification in
   `ToolLoader`: hash the source, run the AST gate, and execute the matching
   headless test with the configured `freecadcmd`/AppImage runner.
2. Record and enforce `source_sha256`; pin verification metadata such as
   `verified_at` and `verified_freecad_version` after a real pass.
3. Reject a passing registry tool whose source hash differs or remains unsafe.
4. Serialize registry read/modify/write sections with Linux `fcntl.flock`,
   bounded lock acquisition, and atomic temp-file `os.replace()`. Protect
   registration, promotion, usage increments, and rollback.
5. Require and validate the top-level registry `schema_version`.
6. Include `walter_tools/tests/` in unified pytest discovery/configuration.
7. Return explicit `VERIFIER_UNAVAILABLE` and `REGISTRY_LOCK_TIMEOUT` errors;
   failed promotion leaves the candidate `untested`.

### Verification

- Unit tests reject caller-fabricated pass evidence, missing verifiers, hash
  drift, unsafe source, unsupported schema versions, and lock timeouts.
- Concurrent unit tests preserve exact registry counts and valid JSON.
- A headless promotion smoke test executes the candidate's actual FreeCAD test
  and verifies stable search only after recording a source hash.

## 5. Workstream C - Protocol Hardening & Timeout Recovery

### Requirements

1. Mutating MCP calls carry an opaque `request_id` plus absolute `deadline_ms`.
   The network thread only queues work; the dispatcher checks expiry before
   opening a transaction and records `expired`.
2. Maintain a bounded in-memory request journal keyed by request ID with
   `queued`, `running`, `committed`, `aborted`, and `expired` states, bridge
   instance identity, revision, and structured error code.
3. Expose `walter.get_request_status` as a read method. Unknown IDs report
   `unknown` plus the current bridge instance ID.
4. Reconcile uncertain mutating timeouts by polling status, without retrying a
   write whose outcome is indeterminate.
5. Enforce `PROTOCOL_VERSION` compatibility during the client `walter.hello`
   handshake.
6. Add strict top-level MCP input schemas (`additionalProperties: false`) and
   typed/validated response envelopes for core bridge responses.
7. Keep timeout/deadline handling outside the FreeCAD transaction: if expiry
   is detected after execution starts, the journal continues to track the
   transaction until commit/abort.

### Verification

- Unit tests prove expired queued writes never open a transaction.
- Unit tests prove queued/running/committed/aborted/expired journal transitions
  and bridge-restart `unknown` behavior.
- Client tests cover protocol mismatch and timeout reconciliation without
  blind retries.
- MCP schema tests reject unknown top-level fields and validate envelopes.

## 6. Workstream D - Assembly Solver & Dress-Up Stability

### Requirements

1. Extend `add_assembly_joint` with optional `solve_assembly`.
   Invoke FreeCAD's verified native solver on the Qt main thread and return
   `solver_invoked: true`, solved status, residual/DoF diagnostics where
   exposed, and before/after component placements.
2. If the installed FreeCAD Assembly API lacks a callable solver, return
   `solver_invoked: false` with explicit structured capability diagnostics.
3. Remove transient `Invalid edge link` warnings during dress-up rebasing by
   sequencing detachment, structural recompute, geometric sub-element mapping,
   and reattachment without leaving a structurally invalid intermediate tip.
4. Preserve captured console diagnostics; an unsafe map aborts the transaction
   rather than committing a broken dress-up.

### Verification

- Headless/GUI Assembly tests assert solver invocation and constrained
  placement alignment for a Fixed or Revolute joint.
- GUI dress-up rebasing tests assert valid single-solid geometry, clean
  BOPCheck, successful one-step Undo, and zero `Invalid edge link` warnings.

## 7. Planned File Changes

### Workstream A

- Add `package.xml`.
- Add `scripts/install_addon.py`.
- Add `walter_bridge/panel.py`.
- Update `walter_bridge/Init.py`, `walter_bridge/InitGui.py`,
  `walter_bridge/server.py`, and packaging/config helpers.
- Add unit and GUI launcher/panel tests.
- Update installation/launch documentation.

### Workstream B

- Update `walter_tools/loader.py`, `walter_tools/sdk.py`,
  `walter_tools/registry.json`, and `pyproject.toml`.
- Add registry locking, promotion, hash-drift, and unified-discovery tests.
- Extend the Phase 4/GUI promotion smoke tests.

### Workstream C

- Update `walter_bridge/protocol.py`, `walter_bridge/server.py`,
  `walter_bridge/dispatcher.py`, `walter_mcp/client.py`, and
  `walter_mcp/server.py`.
- Add protocol, dispatcher-journal, MCP-schema, and timeout-recovery tests.

### Workstream D

- Update `walter_bridge/workbenches.py` and `walter_bridge/modeling.py`.
- Add native headless and GUI Assembly/dress-up tests.

## 8. Acceptance Criteria

- A symlinked addon installs into standard/AppImage or Flatpak user `Mod/` and
  launches from FreeCAD launched outside the repository.
- FreeCAD GUI provides Start/Stop, a concise AI-change history, and **Launch AI
  CLI**. Technical MCP connection controls live in the W.A.L.T.E.R. settings
  menu with a sanitized host environment.
- Promotion executes real FreeCAD tests, pins the tested source hash, and uses
  locked atomic registry writes.
- Expired writes do not mutate the document; uncertain timeout outcomes are
  resolved through request status.
- Assembly solving reports native solver diagnostics, and dress-up rebasing
  emits no `Invalid edge link` warning.
- `./scripts/verify_local.sh` passes unit, Ruff, ADR append-only, headless,
  reusable-tool, GUI, and E2E checks at 100%.

No implementation begins until the engineer reviews this plan and replies
`Go`.
