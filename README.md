# W.A.L.T.E.R.

**Workbench Assistant for Live Topology, Engineering & Review**

W.A.L.T.E.R. connects an AI MCP client to the **live FreeCAD document** so an
engineer and an AI assistant can edit the same native parametric model without
reloading files or regenerating geometry from external scripts.

The active FreeCAD document is the source of truth. Writes run on FreeCAD's Qt
main thread, use native transactions, update the live viewport, and can be
reverted with one normal FreeCAD `Ctrl+Z`.

## User documentation

Step-by-step installation, prompt-only modeling, live editing, and
troubleshooting are available in the
[user guide](docs/user-guide/README.md).

## What it provides

- Native PartDesign bodies, `App::VarSet` parameters, fully constrained sketches,
  DatumPlanes, pads, pockets, revolutions, patterns, fillets and chamfers.
- Native countersunk hole patterns, Assembly components/joints, and optional
  SheetMetal base walls, bends and unfold operations.
- Live DAG inspection, selection provenance and multi-view viewport capture.
- Read-only geometry validation, interference classification and exact
  `FaceN`/`EdgeN` highlighting.
- FDM, SheetMetal and CNC DFM audits, including oriented and tapered CNC cutter
  envelopes for explicit stationary or straight-segment lateral checks.
- Native static and modal FEM through Gmsh and CalculiX, with structured metrics
  and optional stress heatmaps.
- Round-trip-verified STEP, 3MF, STL and face-normal DXF exports.
- Native TechDraw pages and deterministic semantic document snapshots.
- Searchable, hot-reloadable and AST-gated reusable FreeCAD tools.
- Transferable project engineering memory in `.walter/project-memory.md`.

W.A.L.T.E.R. is native-first: primary geometry is created with FreeCAD
parametric objects. It does not use a second copy of the model as an external
source of truth.

## Project memory

W.A.L.T.E.R. stores durable, project-specific engineering decisions in
`.walter/project-memory.md` below the AI process working directory. The
**Connect AI** flow starts the AI in the saved FCStd's directory, so the memory
file travels with the CAD project and remains readable by engineers and
different AI agents/models.

Use `get_project_memory` at the beginning of resumed or multi-step work and
`append_project_memory` only after the engineer confirms a durable decision,
constraint, preference, or workflow. Project memory must not contain secrets,
credentials, transient conversation history, or geometry. The live FreeCAD DAG
remains the sole source of truth for model state; project memory is context,
not a second model. If `.walter/project-memory.md` is absent in an existing
project, the first read creates it with the standard template.

Set `WALTER_PROJECT_ROOT` before launching W.A.L.T.E.R. MCP when the project
directory must be selected explicitly. The host-local MCP audit log is
separate and remains under XDG state by default.

## How the pieces connect

```text
AI / MCP client
      |
      | stdio MCP
      v
walter-mcp
      |
      | loopback NDJSON JSON-RPC on 127.0.0.1:43871
      v
W.A.L.T.E.R. FreeCAD workbench
      |
      v
live FreeCAD document DAG
```

The bridge binds only to localhost. Keep both FreeCAD and the MCP client on the
same machine unless you provide a separately secured transport; no remote
transport is included.

## Requirements

Required:

- FreeCAD **1.0 or newer**
- Python **3.10 or newer**
- [`uv`](https://docs.astral.sh/uv/) for the recommended Python environment

Optional:

- FreeCAD Assembly workbench for Assembly joint operations
- SheetMetal workbench for SheetMetal modeling and unfold
- Gmsh and CalculiX for FEM analysis
- Xvfb, a FreeCAD AppImage and Flatpak FreeCAD for the complete local test
  matrix

The repository has been verified locally with FreeCAD 1.1.1.

## Install W.A.L.T.E.R.

### 1. Clone the repository

```bash
git clone https://github.com/ee-kapranov/walter-cad-assistant.git
cd walter-cad-assistant
```

### 2. Create the MCP Python environment

```bash
uv sync
```

For development and tests:

```bash
uv sync --extra dev
```

The `walter-mcp` executable will be available at:

```text
<repository>/.venv/bin/walter-mcp
```

### 3. Install the FreeCAD workbench

W.A.L.T.E.R. installs as a FreeCAD addon symlink so the running FreeCAD session
always uses the current repository code.

```bash
python3 scripts/install_addon.py --status
python3 scripts/install_addon.py
```

The installer detects standard/AppImage and Flatpak user `Mod/` directories.
Typical targets use the addon name `WalterBridge` below the versioned FreeCAD
`Mod/` directory.

Restart FreeCAD after installing the workbench.

### One-shot bundle installers

The standalone installers can use an unpacked bundle passed as their first
argument, or download `walter-cad-assistant-bundle.zip` when no argument is
provided. Remote downloads are version-pinned, require the published SHA-256,
and are rejected before extraction when verification fails. `uv` is required
for the frozen dependency install.

Linux AppImage/System and Flatpak:

```bash
./scripts/installers/install-walter-linux.sh /path/to/unpacked/bundle

WALTER_BUNDLE_SHA256="<published-sha256>" \
  ./scripts/installers/install-walter-linux.sh
```

Windows 10/11 (currently experimental until verified on native Windows):

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass `
  -File .\scripts\installers\install-walter-windows.ps1 `
  -BundlePath C:\path\to\unpacked\bundle

powershell.exe -NoProfile -ExecutionPolicy Bypass `
  -File .\scripts\installers\install-walter-windows.ps1 `
  -BundleSha256 "<published-sha256>"
```

Release maintainers build the ZIP and checksum only from a clean commit tagged
with the exact `pyproject.toml` version:

```bash
python3 scripts/build_release_bundle.py
```

To bump W.A.L.T.E.R. and the sibling `oscar-cad-vision` independently using
only local Python:

```bash
python3 scripts/bump_versions.py --walter-bump minor --oscar-bump patch
python3 scripts/bump_versions.py --walter-set 1.2.3 --oscar-set 0.8.0
python3 scripts/bump_versions.py --from-changes
```

Every bump also creates or updates a repository-local `CHANGELOG.md` entry for
the target version. Entries are grouped from local Conventional Commits and
current uncommitted file changes; repeat bump runs do not duplicate the entry.

### 4. Start the bridge in FreeCAD

1. Open FreeCAD.
2. Create or open a document.
3. Select the **W.A.L.T.E.R.** workbench.
4. The workbench activation starts the bridge automatically.
5. Confirm the FreeCAD status bar reports:

   ```text
   W.A.L.T.E.R. bridge listening on 127.0.0.1:43871
   ```

The workbench also provides:

- **Start W.A.L.T.E.R. Bridge**
- **Stop W.A.L.T.E.R. Bridge**

FreeCAD's Python console reports structured startup failures. The default port
can be changed for both sides with `WALTER_BRIDGE_PORT`.

### 5. Configure the AI connection

In the W.A.L.T.E.R. dock panel:

1. Click **Connect AI** once.

The button starts the bridge if needed, detects the installed AI CLI, registers
or refreshes the `walter` stdio MCP server without prompting for JSON, and
opens a fresh interactive CLI session. Repeating the button is safe. Advanced
port and command overrides remain in **W.A.L.T.E.R. → AI Connection
Settings...**.

If `oscar-mcp` is discovered (via `oscar_mcp_command`, `oscar_workspace_path`,
`../oscar-cad-vision/.venv/bin/oscar-mcp`, or `oscar-mcp` in `PATH`), the same
button also registers or refreshes MCP server `oscar` next to `walter`
automatically.

Do not invoke `walter-mcp` separately in a terminal during normal use; the MCP
client launches it over stdio.

To smoke-test the process and its installed entry point:

```bash
.venv/bin/walter-mcp
```

It waits for MCP messages on standard input. A blank terminal with no immediate
output is normal. Stop it with `Ctrl+C`, then let the MCP client launch it.

For an already-open AI CLI session, close that old session and use **Launch AI
CLI** from the dock panel for subsequent sessions.

## First live session

### 1. Open a model

Open an existing `.FCStd` file or create a new document in FreeCAD. Save the
document normally if you want a persistent file.

Unsaved documents are supported, but snapshots and exports need explicit output
paths.

### 2. Confirm connectivity

In the AI client, ask:

> Connect to W.A.L.T.E.R., inspect the active FreeCAD document, and tell me its
> internal object names, labels and current revision.

The assistant should call `bridge_hello` and `inspect_document`.

### 3. Make a safe native edit

For example:

> Create a native PartDesign body with a VarSet named `Width` set to 40 mm.
> Keep the change atomic and report the revision. Then inspect the result.

Writes must include the latest `expected_revision`. If you edit the document in
FreeCAD between assistant turns, the assistant must re-inspect it instead of
using a stale revision.

If a Sketch or Task Panel is open, W.A.L.T.E.R. refuses mutations with
`BUSY_IN_EDIT_MODE`. Close the modal editor, then retry after inspecting the
document again.

### 4. Refer to selected geometry

Select a face, edge or object in FreeCAD, then ask:

> Inspect my current selection, create a fully constrained sketch on a
> TNP-resistant datum plane, and add four countersunk M4 holes with a 10 mm
> edge margin.

Use this workflow for phrases such as "this face" or "the selected hole."
Selection results include internal `Name`, display `Label`, sub-element,
geometry and feature provenance.

### 5. Review before accepting changes

Every native mutation is an atomic FreeCAD transaction. Inspect the result and:

- press `Ctrl+Z` once to revert the complete assistant operation;
- press `Ctrl+Y` once to restore it;
- or continue with another inspected, revision-bound edit.

Do not save merely to make W.A.L.T.E.R. refresh its state; it works in memory.

## Common user workflows

### Native parametric modeling

> Inspect the active document. Add a VarSet parameter `Thickness = 6 mm`, create
> a fully constrained profile on the XY plane, pad it, and use `Thickness` in the
> feature expression. Audit the solid when finished.

Available MCP operations include:

- `create_body`, `create_varset`, `set_parameter`
- `create_sketch`, `add_sketch_geometry_and_constraints`
- `add_datum_plane`, `add_pad`, `add_pocket`, `add_revolution`
- `add_pattern`, `add_dressup`, `add_countersunk_hole_pattern`

Generated sketches must report zero degrees of freedom. Structural features are
kept before dress-ups where the tree order requires it.

### Modify an existing model

> Inspect the live document and preserve every human edit. Change parameter
> `HoleSpacing` to 28 mm, audit the affected solid, and show the state revision
> before and after.

If the expected revision is stale, the operation must stop with a structured
conflict. The assistant should inspect again and ask for confirmation when the
human edit changes the intended target.

### Geometry and collision audit

> Audit `Body`, `PCB` and `Fixture` for invalid geometry and interference above
> 0.05 mm³. Highlight exact offending sub-elements without changing the model.

`audit_geometry` is read-only. It reports BOP validity, bounding dimensions,
volume, center of mass and volume-thresholded pairwise interference.

### FDM review

> Run an FDM audit on the enclosure with 0.8 mm minimum wall thickness and a
> 45° maximum overhang. Highlight every violation.

`audit_dfm` returns exact object/sub-element findings and does not mutate the
live model. DFM highlighting changes native FreeCAD selection, not geometry.

### SheetMetal review

> Check the selected SheetMetal objects for bend-radius, bend-to-hole clearance
> and K-factor violations.

Install and activate the SheetMetal workbench in FreeCAD first. Missing or
incompatible capabilities return a structured error.

### CNC accessibility review

For a stationary tool:

> Audit this pocket for CNC internal-corner radii, tool reach and fixture
> collision. Use a 2 mm cutter, 6 mm holder, 5 mm stickout, 15° cutter taper and
> tool axis (0.2, 0, 1).

For an explicit straight toolpath:

> Sweep the supplied absolute-XY path [(10, 10), (16, 10)] at each detected
> pocket floor using the same tool and axis.

CNC checks currently use explicit geometry and engineer-supplied straight
segments. They do **not** infer CAM toolpaths, stock allowance, undercuts,
controller motion, or multi-setup planning. `tool_taper_angle` describes the
straight-sided cutter half-angle; the holder remains cylindrical.

### Visual QA

> Capture isometric, front, top and right views, then add a world-space section
> normal to X at 35 mm. Restore the original camera and clip state.

`capture_viewport` returns images while preserving the engineer's camera. It
also refuses to replace an engineer-owned active clip plane.

### Static or modal FEM

First ask for capabilities:

> Check FEM capabilities and report Gmsh and CalculiX availability.

Then provide exact native references:

> Run static FEM on `Bracket`, fix `Face1`, apply 0.05 MPa pressure to `Face6`,
> use steel properties, 2 mm mesh size and a 250 MPa yield strength. Return max
> von Mises stress, displacement and safety factor with a heatmap.

FEM operations preflight geometry and run as one undoable transaction. Treat the
reported structured values as engineering data; the heatmap alone is not proof
of structural safety.

### Verified export

> Export `Bracket` to `/absolute/path/bracket.step` with round-trip verification.
> Refuse to report success unless dimensional validation passes.

Supported formats:

- STEP
- 3MF
- STL
- DXF from an explicitly selected face and exact face-normal projection

The output is not published as verified if re-import validation fails.

### Semantic snapshot

For a saved document:

> Export a semantic snapshot next to the FCStd file.

For an unsaved document, supply a path ending in `.fcstd.snapshot.json`. The
snapshot is deterministic and is intended for human-readable Git diffs; it is
not proof of geometric validity.

### Save As and open document

To preserve the current live DAG under another name:

> Save the active document as `/absolute/path/bracket-v2.FCStd`. Refuse
> overwrite unless I explicitly approve it.

To open another native document without restarting FreeCAD:

> Open `/absolute/path/reference.FCStd` in W.A.L.T.E.R. and make it the active
> document.

Relative filenames are resolved next to the active document, and an already
open document can be switched to by internal `Name` without reopening it:

> Activate the already open `MountImproved` document.

These operations are typed MCP calls executed inside the FreeCAD bridge. The
controlled Python escape hatch still blocks direct `saveAs`, `saveCopy`,
`openDocument`, `App`, and `FreeCAD` access.

### TechDraw

> Create a linked first-angle TechDraw page for `Bracket` with front, top and
> right projections and overall dimensions.

TechDraw creation is a native transaction and can be undone in one step.

### Reusable tools

Always ask the assistant to search before creating one-off Python:

> Search stable reusable tools for a bolt circle, then run the matching tool if
> it is suitable.

Only stable, schema-valid, AST-checked and tested tools are exposed as reusable.
Promotion requires source-hash-bound headless-test evidence.

## Safety and co-editing rules

W.A.L.T.E.R. is designed for live collaboration:

- Read the live DAG before structural edits.
- Resolve objects by internal `Name`; display `Label` is informational.
- Pass the latest `state_revision` for every write.
- Stop on `BUSY_IN_EDIT_MODE`, `REVISION_MISMATCH` or uncertain timeouts.
- Never retry an uncertain mutating request automatically.
- Keep primary geometry native and parametric.
- Audit after structural changes.
- Preserve the user's camera, visibility and selection unless highlighting was
  explicitly requested.

The Python escape hatch is restricted and transactional. It is for uncovered
gaps, not a replacement for native MCP modeling tools.

## Troubleshooting

### "Cannot connect to W.A.L.T.E.R. bridge"

1. Open FreeCAD and select the **W.A.L.T.E.R.** workbench.
2. Use **Start W.A.L.T.E.R. Bridge**.
3. Confirm the status bar shows `127.0.0.1:43871`.
4. Verify FreeCAD and `walter-mcp` use the same `WALTER_BRIDGE_PORT`.
5. Restart the MCP client if it started the process with stale configuration.

### The W.A.L.T.E.R. workbench does not appear

1. Confirm `walter_bridge` is linked/copied into the `Mod` directory reported by
   `App.getUserAppDataDir()`.
2. Confirm that the installed directory contains `Init.py` and `InitGui.py`.
3. Restart FreeCAD.
4. Inspect FreeCAD's Report View or Python console for addon import errors.

### `BUSY_IN_EDIT_MODE`

Close the active Sketch editor or Task Panel in FreeCAD, inspect the document
again, then retry with a fresh revision.

### `REVISION_MISMATCH`

A human or another client changed the model. Re-run `inspect_document`, verify
that the intended object still exists, and apply the operation with the new
revision.

### FEM capability is unavailable

Ask `get_fem_capabilities` for exact diagnostics. Install/configure Gmsh and
CalculiX for the FreeCAD installation, then restart FreeCAD and recheck.

### SheetMetal operation is unavailable

Install a compatible SheetMetal workbench, restart FreeCAD, and check
`get_workbench_capabilities`. The base project does not silently replace missing
SheetMetal features with non-native geometry.

### Export reports verification failure

Check the returned round-trip diagnostics. Confirm the target directory exists,
the path is writable, the source object is valid, and the selected DXF face is a
valid explicit planar support.

## Developer workflow

Read the binding project rules before changing code:

- [AGENTS.md](AGENTS.md)
- [Engineering plan](docs/PLAN.md)
- [ADR index](docs/adr/README.md)

Install development dependencies:

```bash
uv sync --extra dev
```

Run the complete local verification matrix:

```bash
scripts/verify_local.sh
```

It runs:

- pure Python unit tests;
- Ruff;
- strict ADR append-only enforcement and the staged local hook;
- native headless FreeCAD and `walter_tools` tests;
- phase GUI smoke tests;
- E2E-1 through E2E-4.

It uses local Flatpak/AppImage installations and Xvfb. It does not require or
invoke GitHub Actions.

The installed Flatpak FreeCAD may not include pytest. Provision ignored test
dependencies with:

```bash
uv pip install --target .freecad-test-deps --python 3.13 'pytest>=8,<10'
```

Run pure Python unit tests directly with:

```bash
.venv/bin/pytest -q tests/unit/
```

Run lint directly with:

```bash
.venv/bin/ruff check walter_bridge walter_mcp walter_tools tests scripts
```

## Project layout

```text
walter_bridge/   FreeCAD workbench and in-process live bridge
walter_mcp/      Thin stdio MCP proxy and loopback client
walter_tools/    Reusable tools, AST gate, registry and native tests
skills/          Agent workflow and manufacturing skills
tests/unit/      Python unit tests
tests/headless/  Native FreeCAD headless tests
tests/gui/       Live GUI smoke and E2E harnesses
docs/PLAN.md     Engineering roadmap and acceptance criteria
docs/adr/        Append-only architecture decisions
```

## Current scope limits

The current CNC DFM implementation supports explicit corners, tool reach,
top-down obstruction, stationary fixtures, straight-segment lateral paths,
arbitrary positive-Z axes and straight-sided tapered cutters. It does not infer
CAM toolpaths, stock allowance, undercuts or multi-setup behavior.
