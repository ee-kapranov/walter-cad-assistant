[English](README.md) | [Українська](README.uk.md)

<div align="center">

# W.A.L.T.E.R.

**Workbench Assistant for Live Topology, Engineering & Review**

**Engineer-first · AI Assistant · Live FreeCAD**

[![Made in Ukraine](https://img.shields.io/badge/Made%20in-Ukraine-0057b7)](#license-and-restrictions)
[![FreeCAD](https://img.shields.io/badge/FreeCAD-1.1%2B-5c9dbe)](#7-current-scope-and-tested-baseline)
[![Version](https://img.shields.io/badge/Release-v1.0.0-blue)](#7-current-scope-and-tested-baseline)
[![Local](https://img.shields.io/badge/100%25-Local-2f7d32)](#8-security-model)
[![Source-Available](https://img.shields.io/badge/Source--Available-License-795548)](#license-and-restrictions)

</div>

## 1. Overview

W.A.L.T.E.R. connects an AI MCP client to the live FreeCAD document. The engineer controls the model and manufacturing intent; the AI assistant proposes, inspects and applies changes; the in-memory FreeCAD DAG remains the source of truth.

Every structural change is native and parametric, executed on FreeCAD's Qt main thread, committed as an atomic transaction and visibly reflected in the live viewport.

### Demo

<!-- Replace this placeholder with a real, locally hosted GIF or MP4 of a live W.A.L.T.E.R. session. -->

> A real co-editing demo is coming here: AI inspects the live DAG, the engineer makes a human edit, then the next AI operation is revision-bound and undoable.

## 2. Capabilities

- **Live co-editing:** Read, modify and re-inspect the active native FreeCAD document without restarting or regenerating it externally.
- **Native undo safety:** Atomic `WALTER:` transactions support one-step `Ctrl+Z`; `BUSY_IN_EDIT_MODE` protects an open Sketch or Task Panel.
- **Native parametric modeling:** `PartDesign::Body`, `App::VarSet`, `Sketcher::SketchObject`, DatumPlanes, pads, pockets, revolutions, patterns, fillets and chamfers with `DoF = 0`.
- **Geometry and DFM audits:** BOP validity, volume-thresholded interference, FDM, SheetMetal and explicit-geometry CNC checks with exact `FaceN`/`EdgeN` highlighting.
- **Native FEM:** Linear static stress and modal analysis through Gmsh and CalculiX, with structured metrics and optional stress heatmaps.
- **Verified exports:** Round-trip checks for STEP, 3MF, STL and face-normal DXF; native TechDraw pages; deterministic `.fcstd.snapshot.json` files.
- **Assembly and SheetMetal:** Native Assembly components and joints, plus optional SheetMetal base walls, bends and unfold operations.
- **Reusable tools:** Searchable, hot-reloadable `walter_tools/`, protected by JSON Schemas, an AST gate and native headless tests.

## 3. Quick Start

### Requirements

- FreeCAD **1.1+** is recommended; the repository's documented baseline is FreeCAD 1.1.1.
- Python **3.10+**
- [`uv`](https://docs.astral.sh/uv/) for the MCP environment
- One supported local AI CLI

### 1. Clone and prepare the environment

```bash
git clone https://github.com/ee-kapranov/walter-cad-assistant.git
cd walter-cad-assistant
uv sync
```

Use `uv sync --extra dev` for development and test dependencies.

### 2. Install the FreeCAD workbench

```bash
python3 scripts/install_addon.py --status
python3 scripts/install_addon.py
```

Restart FreeCAD after installing `WalterBridge`.

<details>
<summary>Standalone Linux installer</summary>

```bash
./scripts/installers/install-walter-linux.sh /path/to/unpacked/bundle
```

If no bundle is supplied, the installer downloads a pinned `walter-cad-assistant-bundle.zip` and verifies the published SHA-256.

```bash
WALTER_BUNDLE_SHA256="<published-sha256>" \
  ./scripts/installers/install-walter-linux.sh
```

</details>

<details>
<summary>Windows installer (experimental)</summary>

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass `
  -File .\scripts\installers\install-walter-windows.ps1 `
  -BundlePath C:\path\to\unpacked\bundle
```

For a pinned download:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass `
  -File .\scripts\installers\install-walter-windows.ps1 `
  -BundleSha256 "<published-sha256>"
```

</details>

### 3. Start the bridge

1. Open or create a `.FCStd` document in FreeCAD.
2. Activate the **W.A.L.T.E.R.** workbench.
3. Confirm the status bar reports:

   ```text
   W.A.L.T.E.R. bridge listening on 127.0.0.1:43871
   ```

The dock panel provides **Start W.A.L.T.E.R. Bridge**, **Stop W.A.L.T.E.R. Bridge**, **Launch AI CLI** and **Connect AI**.
It is opened automatically on FreeCAD startup so W.A.L.T.E.R. controls stay visible across workbench switches.

### 4. Connect an AI client

**Connect AI** detects an installed local AI CLI, registers or refreshes the `walter` stdio MCP server and opens a fresh interactive session.

<details>
<summary>Supported AI CLI clients</summary>

The workbench currently detects `copilot`, `agy`, `claude`, `gemini` and `codex`. Advanced command and port overrides are available in **W.A.L.T.E.R. → AI Connection Settings...**.

```text
walter mcp launches over stdio
WALTER_BRIDGE_PORT may override the default 43871 port
```

Do not run `walter mcp` separately during normal use; the AI client launches it.

</details>

#### LM Studio (100% Offline / Local LLM)

LM Studio 0.4+ can launch W.A.L.T.E.R. entirely on-device. Use the
[one-click LM Studio MCP link](lmstudio://add_mcp?name=walter&config=eyJjb21tYW5kIjoidXZ4IiwiYXJncyI6WyItLWZyb20iLCJ3YWx0ZXItY2FkLWFzc2lzdGFudCIsIndhbHRlciIsIm1jcCIsIi0tdG9vbHNldHMiLCJsb2NhbCJdLCJlbnYiOnsiV0FMVEVSX0JSSURHRV9QT1JUIjoiNDM4NzEifX0%3D)
to register `uvx --from walter-cad-assistant walter mcp --toolsets local`, or configure it from the terminal:

```bash
walter mcp configure lmstudio
```

For the best tool-calling reliability, choose a model with **Native Tool Use**
support and at least a 16K–32K context window. If LM Studio's `lms` CLI is on
`PATH`, `lms chat` also works directly in FreeCAD's embedded PTY terminal.

See the [installation and connection guide](docs/user-guide/01-install-and-connect.md) for details.

### Refresh and diagnose an existing installation

After updating this checkout, refresh the editable MCP tool, skill mirror,
FreeCAD addon links and detected AI CLI registrations in one deterministic step:

```bash
walter update
```

To verify the installed assets, `walter_tools/registry.json` (`source_sha256`),
FTS5 knowledge index, and `--toolsets local` budget without changing files:

```bash
walter update --check
walter doctor
```

`walter update` preserves existing `uvx` and custom `--toolsets` settings in
`~/.lmstudio/mcp.json`. For `uvx`-only LM Studio 0.4+ installs, refresh with
`uvx --refresh --from walter-cad-assistant walter mcp`.
## 4. Engineering Workflow

The normal workflow keeps FreeCAD, the AI client and the engineer in one live loop:

1. Open or save a native document and inspect the live DAG.
2. Select the object, face or edge that defines engineering intent.
3. Use the in-workbench PTY terminal or a dock workflow prompt.
4. Pass the live `state_revision` to each mutating MCP call.
5. Inspect or audit the result; use ordinary FreeCAD `Ctrl+Z` for atomic rollback.
6. Copy or continue with a 3-line handoff to avoid stale context.

Before structural edits, the `walter-design-alignment` skill requires a concise alignment gate: goal, selected geometry, constraints and verification method. For multi-file projects, W.A.L.T.E.R. follows the `00_master → 01_parts → 03_assemblies` pattern.

- [Live editing workflow](docs/user-guide/03-live-edit-workflows.md)
- [Workflow prompts and handoff](docs/user-guide/README.md)
- [Multi-file project architecture](docs/adr/0038-hybrid-multi-file-parametric-projects.md)

## 5. Architecture

```mermaid
flowchart LR
    E[Engineer] --> C[AI MCP Client]
    C -->|stdio MCP| M[walter_mcp]
    M -->|127.0.0.1:43871\nNDJSON JSON-RPC| B[walter_bridge]
    B -->|QTimer + atomic WALTER transaction| D[Live FreeCAD DAG]
    D --> V[Native FreeCAD viewport]
    V --> E
```

The bridge is stateless at the protocol layer and delegates mutations to FreeCAD's main Qt thread. It binds only to the loopback interface.

```text
walter_bridge/   FreeCAD workbench and in-process QTimer bridge
walter_mcp/      Thin stdio MCP proxy and loopback client
walter_tools/    Reusable native tools, AST gate, registry and tests
skills/          Engineering workflow and manufacturing skills
tests/           Unit, headless, GUI and E2E verification
docs/adr/        Append-only architecture decisions
```

## 6. MCP Tools and walter_tools/

| Category | Representative operations |
| --- | --- |
| Modeling | `create_body`, `create_varset`, `create_sketch`, `add_pad`, `add_pocket`, `add_revolution`, `add_pattern`, `add_dressup` |
| Inspection | `inspect_document`, `query_document`, `query_sub_elements`, `get_selection`, `capture_viewport` |
| Audit and DFM | `audit_geometry`, `audit_dfm`, `get_workbench_capabilities`, `get_fem_capabilities` |
| FEM | `run_fem_analysis` |
| Assembly and SheetMetal | `create_assembly`, `add_assembly_component`, `add_assembly_joint`, `add_sheetmetal_base_wall`, `add_sheetmetal_bend`, `unfold_sheetmetal` |
| Export | `export_manufacturing`, `export_semantic_snapshot`, `create_techdraw_page`, `save_document_as`, `open_document`, `activate_document` |
| Tools and memory | `search_reusable_tools`, `run_reusable_tool`, `get_project_memory`, `append_project_memory`, `query_project_memory` |

<details>
<summary>Full MCP catalog</summary>

```text
save_document_as, open_document, activate_document
get_request_status, get_mcp_audit_summary, query_mcp_audit, get_mcp_result
get_project_memory, query_project_memory, append_project_memory
get_workbench_capabilities, get_fem_capabilities
inspect_document, query_document, query_sub_elements
run_fem_analysis, audit_geometry, audit_dfm
export_manufacturing, export_semantic_snapshot, create_techdraw_page
get_selection, capture_viewport
create_box, resize_box, create_body, attach_reference_image
create_varset, set_parameter, set_object_property
create_sketch, add_sketch_geometry_and_constraints, add_datum_plane
add_pad, add_pocket, add_revolution, add_pattern, add_dressup
add_countersunk_hole_pattern
create_assembly, add_assembly_component, add_assembly_joint
add_sheetmetal_base_wall, add_sheetmetal_bend, unfold_sheetmetal
execute_freecad_python
cleanup_model_tree
search_reusable_tools, run_reusable_tool
```

</details>

W.A.L.T.E.R. **v1.0.0** exposes **77 MCP tools** (**16 tools** in the compact
`--toolsets local` profile for LM Studio 0.4+) and the current registry contains
**15 passing reusable `walter_tools/`** across modeling, analysis and export.
Search reusable tools before adding one-off `execute_freecad_python` code. Hot
reload takes effect in the running FreeCAD process. Promotion requires valid
JSON Schemas, AST validation and a passing native `freecadcmd` or Flatpak
FreeCAD test bound to the source hash.

| Category | Reusable `walter_tools/` modules |
| --- | --- |
| Modeling (6) | `cantilever_snap_fit`, `bolt_pattern_holes`, `enclosure_lip_and_groove`, `fdm_insert_boss`, `captive_nut_pocket`, `parametric_helix_thread` |
| Analysis (6) | `wall_thickness_analyzer`, `assembly_clearance_matrix`, `assembly_skeleton_audit`, `mesh_section_inspector`, `mesh_to_brep_deviation`, `stl_slice_inspector` |
| Export (3) | `verified_dxf_sheet_export`, `orca_slice_check`, `blender_render` |

## 7. Current Scope and Tested Baseline

W.A.L.T.E.R. **v1.0.0** is verified locally against FreeCAD 26.3.0 (revision
49480) via `./scripts/verify_local.sh --summary` and the local CAD benchmark
harness (`scripts/run_cad_evals.py`, `BM-01`..`BM-08` 8/8 PASS). The verified
baseline includes:

- pure Python unit tests, Ruff and append-only ADR enforcement;
- native headless FreeCAD and `walter_tools/` tests;
- 13 live GUI smoke and E2E scenarios (including isolated `qa_ortho` / `qa_assembly_section` viewport restoration);
- deterministic diagnostics via `walter doctor` and `walter update --check`;
- opt-in privacy-scrubbed trajectory export (`walter trajectory export --verified-only`, disabled by default).

Scope boundaries:

- FEM is limited to linear static stress and modal analysis; nonlinear contact, thermal and fatigue studies are not implemented.
- FDM, SheetMetal and CNC DFM are engineering heuristics, not CAM simulation or certification.
- CNC support uses explicit geometry and straight-segment sweeps; it does not infer arbitrary toolpaths, controller motion or multi-setup planning.
- Windows packaging and native verification are currently experimental.

### Heuristic Limitations

- **`stl_slice_inspector`:** measures 2D wall thickness in the horizontal slice plane — walls tilted at angle θ from the Z axis appear $1/\cos\theta$ thicker. It does not replace `BOPCheck`, `audit_dfm`, or real G-code slicing in OrcaSlicer.
- **`audit_dfm` (FDM):** thin-wall checks operate on opposing planar faces and do not cover arbitrary B-Spline or organic surfaces. Combine with `stl_slice_inspector` and OrcaSlicer for curved parts.
- **Printed threads (`parametric_helix_thread`):** reliable for FDM at pitch ≥ 1.25 mm with a 0.4 mm nozzle. For M2–M5 functional fasteners, Golden Recipes recommend heat-set inserts (`fdm_insert_boss`) or captive nut pockets (`captive_nut_pocket`).
- **Assembly component replacement (`replace_link_name`):** preserves `Joint` attachments only when reference face topology/names remain unchanged or when bound to skeleton `Datum`/LCS references. On radical shape changes, `strict_joints=True` cleanly rolls back the transaction and reports broken joints.

## 8. Security Model

W.A.L.T.E.R. is local-first:

- the FreeCAD bridge binds only to `127.0.0.1:43871`;
- FreeCAD and the MCP client are intended to run on the same host;
- no telemetry or cloud service is required;
- canonical project memory stays in `walter_docs/project_memory.json` beside the
  active CAD project, with decision/verification logs and a generated view; its
  path requires engineer confirmation before append, and MCP audit data remains
  host-local (`walter doctor` warns if a legacy `.walter/project_memory.json`
  file is detected);
- mutating calls require the latest `state_revision` and are blocked in modal edit mode;
- uncertain mutating requests are not retried automatically.

The AST gate in `walter_tools/` is a source policy that blocks unsafe constructs and requires native test evidence. It is not an OS sandbox or a substitute for process isolation.

The repository does not use GitHub Actions for release verification.

## 9. Engineering Workflow Verification

Run the complete local verification matrix:

```bash
uv sync --extra dev
./scripts/verify_local.sh
```

Run focused checks directly:

```bash
.venv/bin/pytest -q tests/unit/
.venv/bin/ruff check walter_bridge walter_mcp walter_tools tests scripts
```

The staged pre-commit hook is available at `.githooks/pre-commit`.

## 10. Development and ADRs

Read [AGENTS.md](AGENTS.md) before repository changes. The architecture and engineering invariants are recorded in:

- [Engineering plan](docs/PLAN.md)
- [Architecture Decision Records](docs/adr/README.md)

ADR files `0001` and later are append-only: new decisions supersede old ones rather than rewriting historical lines. Routine bug fixes do not require a new ADR.

The user guide is maintained in [docs/user-guide/README.md](docs/user-guide/README.md).

## 11. Engineering Notice and Disclaimer

W.A.L.T.E.R. is an assistive AI CAD workflow tool. Its probabilistic outputs, geometry, DFM heuristics, FEM results and exported files are not certified engineering deliverables.

An independent qualified engineer must verify the model and all manufacturing or safety-critical decisions before prototyping or production. W.A.L.T.E.R. is not intended for uncertified critical systems.

The software is provided **“AS IS”**, without warranties of fitness for a particular engineering, manufacturing or safety purpose.

## 12. License and Restrictions

W.A.L.T.E.R. is **Source-Available** and is distributed under the **W.A.L.T.E.R. Source-Available License 1.0 (Apache-2.0 Derived)**.

The license includes territorial and sanctions restrictions for the Russian Federation, the Republic of Belarus, the Islamic Republic of Iran, the Democratic People's Republic of Korea, and designated sanctioned persons or entities under the listed NSDC, OFAC, EU or UK frameworks.

- [LICENSE.md](LICENSE.md)
- [Copyright and source](https://github.com/ee-kapranov/walter-cad-assistant)

<div align="center">

**Engineered & Made in Ukraine**

</div>
