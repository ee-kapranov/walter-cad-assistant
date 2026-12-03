# Sprint 1 Status and Resume Context

Last updated: 2026-12-03

## Current summary

Sprint 1 Phase 1 Live-Bridge MVP is implemented and all available acceptance
checks pass. No commit has been made.

Completed:

- ADR-0006 for the local JSON-RPC protocol.
- Local append-only ADR hook configuration.
- Python packaging and locked development environment.
- NDJSON/JSON-RPC framing and structured errors.
- Threaded loopback TCP server and reconnecting client.
- Main-thread `queue.Queue` + `PySide.QtCore.QTimer` dispatcher.
- Atomic native transactions and optimistic `state_revision`.
- `BUSY_IN_EDIT_MODE` protection.
- Native `PartDesign::AdditiveBox` create/resize methods.
- Compact DAG inspection.
- Native selection geometry/provenance inspection.
- MCP v2 tool registration, including PNG `Image` conversion.
- Unit and native headless tests.
- A real live-GUI smoke harness.
- Exact camera, visibility, display-mode, and animation restoration.
- MCP viewport metadata preservation and bridge frame-size enforcement.
- Bridge startup cleanup after bind/thread failures.
- Main-thread, reconnect, malformed-response, remote-error, and MCP-schema
  regression coverage.
- Verified FreeCAD addon/workbench discovery from the user `Mod/` directory.

Not complete:

- Final staging and commit (not requested).

## Repository state

- Branch: `master`, tracking `origin/master`.
- `core.hooksPath=.githooks`.
- Existing tracked baseline only contained `README.md`.
- Pre-existing specification inputs remain untracked: `AGENTS.md`, `CLAUDE.md`,
  `GEMINI.md`, and the original `docs/` files.
- `README.md` has 40 new lines documenting Sprint 1 checks.
- New files/directories are all untracked because no commit/staging has occurred.
- Generated ignored directories exist: `.venv/` and `.freecad-test-deps/`.
- `uv.lock` is new and should be retained.
- `__pycache__/`, pytest, Ruff, and egg-info artifacts are ignored by `.gitignore`.
- No `.github/workflows/` was created.

## Binding implementation decisions

The decision record is
`docs/adr/0006-local-json-rpc-bridge-protocol.md`:

- Loopback TCP only at `127.0.0.1`.
- Default port `43871`, override with `WALTER_BRIDGE_PORT`.
- UTF-8 NDJSON JSON-RPC 2.0, 16 MiB frame limit, no batches.
- `walter.hello` is the discovery/readiness handshake.
- Every write requires `expected_revision`.
- Structured application errors:
  `BRIDGE_UNAVAILABLE`, `NO_ACTIVE_DOCUMENT`, `BUSY_IN_EDIT_MODE`,
  `REVISION_MISMATCH`, `RECOMPUTE_FAILED`, `INVALID_REQUEST`, and
  `TIMEOUT_EXCEEDED`.
- Viewport PNGs are base64 in bridge responses and converted to MCP image
  content by the external server.
- Every FreeCAD/Qt operation is queued and executed from the QTimer callback.

Existing ADR-0001 through ADR-0005 remain untouched. ADR-0006 and the README
ADR index row are new.

## Files implemented

### Enforcement and packaging

- `.gitignore`
- `pyproject.toml`
- `uv.lock`
- `.githooks/pre-commit`
- `scripts/check_adr_append_only.py`

The checker enforces that the committed byte sequence of a numbered ADR is an
exact prefix of the staged/current file. New numbered ADR files are permitted.

### FreeCAD bridge

- `walter_bridge/__init__.py`
- `walter_bridge/Init.py`
- `walter_bridge/InitGui.py`
- `walter_bridge/protocol.py`
- `walter_bridge/server.py`
- `walter_bridge/dispatcher.py`
- `walter_bridge/observer.py`
- `walter_bridge/inspector.py`
- `walter_bridge/viewport.py`

Important behavior:

- `BridgeDispatcher.submit()` is the only production path from socket threads.
- `drain()` rejects calls whose thread ID differs from the thread on which its
  QTimer was started.
- A managed write suppresses per-object observer noise, commits one revision on
  success, and does not advance it after abort.
- `openTransaction("WALTER: ...")` / recompute / commit or abort is mandatory
  for both implemented write methods.
- Recompute object `Error` states produce `RECOMPUTE_FAILED`.
- FreeCAD 1.1.4's Python console does not expose observer registration, so the
  diagnostics explicitly report that kernel console capture is unavailable.
- This is explicit rather than silently claiming console capture.
- Native geometry uses `PartDesign::AdditiveBox`, not `Part.show()`.

### MCP proxy

- `walter_mcp/__init__.py`
- `walter_mcp/__main__.py`
- `walter_mcp/client.py`
- `walter_mcp/server.py`

MCP v2 is used (`MCPServer`, not v1 `FastMCP`). Six registered tools:

- `bridge_hello`
- `inspect_document`
- `get_selection`
- `capture_viewport`
- `create_box`
- `resize_box`

The client has a persistent socket, request-ID correlation, handshake,
10-second default timeout, one reconnect attempt, and actionable disconnect
errors.

### Tests

- `tests/unit/test_protocol.py`
- `tests/unit/test_dispatcher.py`
- `tests/unit/test_client_server.py`
- `tests/headless/test_native_bridge.py`
- `tests/gui/run_phase1_live_smoke.py`

## Environment facts

Canonical headless runtime:

- Flatpak `org.freecad.FreeCAD` 1.1.4.
- Revision 45039, commit
  `4fd3bf320d9566a27e60069fc8387448aaa3a094`.
- Embedded Python 3.13.16.
- PySide6/Qt 6.11.3 through the `PySide` shim.
- No PySide2.
- Flatpak Mod path:
  `/home/al4evec/.var/app/org.freecad.FreeCAD/data/FreeCAD/v1-1/Mod/`.
- `App::VarSet` is available.
- Gmsh 4.15.0-git and CalculiX 2.23 are bundled.
- Flatpak GUI launch currently fails with a `/snap/core20` `libpthread` /
  `GLIBC_PRIVATE` symbol error. Its `FreeCADCmd` runtime works.

Live GUI test runtime:

- AppImage:
  `/home/al4evec/Apps/FreeCAD_1.1.1-Linux-x86_64-py311.AppImage`.
- FreeCAD 1.1.1, Python 3.11 indicated by the package.
- Xvfb is available and the smoke test runs under it.
- Native Mod path:
  `/home/al4evec/.local/share/FreeCAD/v1-1/Mod/`.

## Verification state

### Passing

```bash
.venv/bin/pytest -q tests/unit/
```

Result: `16 passed`.

```bash
.venv/bin/ruff check walter_bridge walter_mcp tests scripts
```

Result: all checks passed.

```bash
python3 scripts/check_adr_append_only.py
.githooks/pre-commit
```

Result: pass.

```bash
uv pip install --target .freecad-test-deps --python 3.13 'pytest>=8,<10'
printf '%s\n' \
  "import sys; sys.path[:0] = [r'$PWD', r'$PWD/.freecad-test-deps']" \
  "import pytest; raise SystemExit(pytest.main(['-q', 'tests/headless/']))" \
  | flatpak run --filesystem=host \
      --command=/app/bin/FreeCADCmd org.freecad.FreeCAD -c
```

Result: `2 passed`.

The headless suite has validated native `PartDesign::AdditiveBox`, valid
geometry, revision progression, and protection of a human-added Body after
`REVISION_MISMATCH`.

### Live GUI: complete

Command:

```bash
timeout 180 xvfb-run -a \
  /home/al4evec/Apps/FreeCAD_1.1.1-Linux-x86_64-py311.AppImage \
  "$PWD/tests/gui/run_phase1_live_smoke.py"
```

Latest evidence:

- 50 rapid RPC mutations passed.
- Maximum mutation latency: `34.74 ms`.
- Single `Std_Undo` removed Body + AdditiveBox together.
- Single `Std_Redo` restored them.
- A Sketch in edit mode returned `BUSY_IN_EDIT_MODE`, without closing the edit.
- Selection resolved `SelectionCylinder/Face4` as native
  `PartDesign::AdditiveCylinder`.
- Cylindrical radius was exactly `5.0 mm`, within the `1e-4 mm` tolerance.
- Provenance correctly included parent `Body`.
- Four viewport PNGs were generated.
- The restored serialized camera exactly matched the pre-capture value.
- Capture completed in `176.52 ms`.

Camera restoration uses copied Coin3D field values and disables view animation
during capture so pending camera interpolation cannot move the restored view.
The image response is checked against the 16 MiB transport limit before return.

## Final verification

- Unit tests: `23 passed`.
- Flatpak FreeCAD headless tests: `2 passed`.
- Ruff: all checks passed.
- ADR append-only checker: pass.
- Configured pre-commit hook: pass.
- VS Code diagnostics: no errors.
- Forbidden-dependency scan: no matches.
- Temporary AppImage `Mod/walter_bridge` install discovered `WalterWorkbench`
  and `WalterStartBridge`; the temporary symlink was removed.

## Operational notes

- The camera investigation command (`shellId 331`) completed and only found
  Pivy/SoQt generic `getCamera`/`setCamera` definitions; it did not reveal a
  FreeCAD-specific restoration example.
- `/home/al4evec/Apps/squashfs-root` exists and contains the extracted AppImage
  libraries used during that search.
- Never edit or reformat ADR-0001 through ADR-0005. Only append at EOF under a
  dated append-only log if an old decision must be updated.
- No GitHub Actions may be added.
- No build123d, CadQuery, Excalidraw, external viewer, or `Part.show()` geometry
  may be introduced.
