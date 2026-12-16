# Engineering Roadmap: W.A.L.T.E.R. Phases 6–9 — Market-Leading FreeCAD AI Platform

This roadmap extends W.A.L.T.E.R. beyond both script-first `text-to-cad` pipelines and existing FreeCAD MCP wrappers by layering zero-friction onboarding, production fabrication bridges, native CAM, and multi-domain engineering (ECAD, robotics, assembly FEM) on top of W.A.L.T.E.R.’s live co-editing foundation (`DocumentObserver`, `state_revision` locking, `BUSY_IN_EDIT_MODE`, atomic `Ctrl+Z`, and round-trip verified exports).

### Non-Negotiable Repository Invariants (All Phases)

- **Local-Only Verification:** Zero `.github/workflows/` or cloud CI; all checks run via `.githooks/` and `./scripts/verify_local.sh`.
- **Strict Append-Only ADRs:** Never modify existing lines in committed ADRs; add new monotonic ADRs (`ADR-0035+`) and update `docs/adr/README.md` in the same commit.
- **Qt Main-Thread & Headless Safety:** All GUI/document mutations marshal through `queue.Queue` + `QTimer`; all Qt imports remain guarded behind `FreeCAD.GuiUp`.
- **Native-First & 100% Local:** Preserve native `PartDesign::Body`, `App::VarSet`, `DoF = 0` sketches, and loopback-only local execution with zero cloud dependencies or telemetry.

---

## Phase 6: Zero-Friction Onboarding, Bridge Security, Toolsets & FreeCAD 26.3 Readiness

**Goal:** Eliminate setup friction, harden local loopback security, cut LLM prompt token usage by 50–70%, and guarantee compatibility with FreeCAD 1.1.4 and 26.3 RC.

### Detailed Requirements

| ID          | Workstream                                          | Target Modules                                                               | Technical Specification                                                                                                                                                                                                                                                                                                                                                     |
| ----------- | --------------------------------------------------- | ---------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------- | ------------------ |
| **REQ-6.1** | **PyPI & `uvx` Distribution**                       | `pyproject.toml`, `walter_mcp/cli.py`                                        | Publish `walter-mcp` with clean console entrypoints (`uvx walter-mcp`, `walter-mcp install-addon`, `walter-mcp doctor`, `walter-mcp configure <client>`). Bundle `WalterBridge` addon assets cleanly inside the wheel so users never need `git clone`.                                                                                                                      |
| **REQ-6.2** | **Diagnostic CLI (`walter-mcp doctor`)**            | `walter_mcp/doctor.py`                                                       | Run deterministic read-only checks and output pass/warn/fail with exact remediation: FreeCAD binary & version, `Mod/WalterBridge` symlink/install status, bridge port `127.0.0.1:43871` reachability, pairing token status, `gmsh`/`ccx`/`orcaslicer`/`kicad-cli`/`blender` availability, and installed FreeCAD workbenches (`Assembly`, `SheetMetal`, `CAM`, `Fasteners`). |
| **REQ-6.3** | **Multi-Agent Configurator & Addon Manager**        | `walter_mcp/cli.py`, `package.xml`, `scripts/installers/`                    | Generate exact MCP configs for Claude Code, Gemini CLI, Codex, Cursor, Windsurf, Cline, Roo Code, OpenCode, and Goose. Finalize FreeCAD `package.xml` metadata for official FreeCAD Addon Manager submission and provide one-line installers (`curl                                                                                                                         | sh`for Linux/macOS,`irm | iex` for Windows). |
| **REQ-6.4** | **Bridge Pairing Authentication (`--pair-bridge`)** | `walter_bridge/server.py`, `walter_mcp/client.py`, `walter_bridge/panel.py`  | Generate a 256-bit cryptographically random shared token stored with `0600` permissions in `~/.config/walter-cad/bridge.token` (or `%APPDATA%\walter-cad\bridge.token`). Require token validation during `walter.hello` handshake and reject unauthenticated local requests with `UNAUTHORIZED_BRIDGE_CLIENT`. Add a "Rotate Token" action in the Dock Panel.               |
| **REQ-6.5** | **Dynamic Toolset Profiles (`WALTER_TOOLSETS`)**    | `walter_mcp/server.py`, `walter_mcp/toolsets.py`                             | Group MCP tools into selectable profiles: `core`, `modeling`, `dfm`, `fem`, `cam`, `export`, `ecad`, `robotics`, `all` (default: `core,modeling,dfm,export` or `all` via env/CLI flag `--toolsets`). Expose a lightweight `list_toolsets` / metadata summary so agents only load schemas relevant to the active task.                                                       |
| **REQ-6.6** | **FreeCAD 1.1.4 & 26.3 RC Compatibility**           | `walter_tools/sdk.py`, `scripts/install_addon.py`, `scripts/verify_local.sh` | Extend `Mod/` auto-detection for FreeCAD `v1-1/` and `26.3/` user directories. Audit and shim any PySide6, `PartDesign`, `Assembly`, `FEM`, or `TechDraw` API changes between 1.1.1, 1.1.4, and 26.3 RC.                                                                                                                                                                    |

### Corner Cases

- **Token Missing or Corrupted on Upgrade:** Auto-generate a fresh token on first launch of `WalterBridge` and print an explicit remediation message in `walter-mcp` if the client cannot read it.
- **Windows File Permissions:** `chmod 0600` does not apply on Windows; use `os.chmod` on POSIX and standard user-profile ACL isolation on `win32`.
- **Multiple FreeCAD Versions Installed:** `walter-mcp install-addon` must detect all installed FreeCAD `Mod/` directories and allow `--target all` or explicit selection.

### Verification & Acceptance Criteria

- **Unit Tests:** Token generation/validation, unauthorized RPC rejection, `WALTER_TOOLSETS` filtering (exact tool counts per profile), `doctor` output formatting with mocked missing binaries, multi-agent JSON config generation.
- **Integration / Smoke Tests:** Install into a clean venv via `uvx` / wheel; run `walter-mcp doctor` against FreeCAD 1.1.4 and 26.3 RC; confirm `./scripts/verify_local.sh` passes 100%.
- **ADR:** Add `docs/adr/0035-bridge-pairing-toolsets-and-cli-doctor.md`.

---

## Phase 7: Production TechDraw PDFs, OrcaSlicer Bridge & Fabrication Service Profiles

**Goal:** Match and surpass `texttocad.dev`’s end-to-end "CAD to factory" pipeline while keeping every drawing and print check anchored to the live parametric `.FCStd` model.

### Detailed Requirements

| ID          | Workstream                                    | Target Modules                                                                                     | Technical Specification                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| ----------- | --------------------------------------------- | -------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **REQ-7.1** | **Production-Grade `TechDraw` PDF Generator** | `walter_bridge/drawing.py`, `walter_mcp/server.py`                                                 | Upgrade `create_techdraw_page` (and add `export_techdraw_pdf`): enable hidden lines (`HardHidden`), center marks and centerlines for cylindrical features, automatic hole callouts (diameter, through/blind depth, countersink/counterbore, thread spec from `VarSet`/feature provenance), section/detail view support, automated title block population (part name, material, scale, revision, projection angle from `VarSet`), and native PDF export.               |
| **REQ-7.2** | **Drawing Layout Self-Check**                 | `walter_bridge/drawing.py`                                                                         | Compute 2D view bounding boxes on the TechDraw page before export to detect view overlap, page-margin clipping, or unreadable scales; auto-adjust scale/spacing inside the atomic transaction and capture a PNG preview of the sheet for visual QA.                                                                                                                                                                                                                   |
| **REQ-7.3** | **OrcaSlicer CLI Printability Bridge**        | `walter_bridge/slicer.py`, `walter_tools/tools/export/orca_slice_check.py`, `walter_mcp/server.py` | Add `slice_for_3d_printing` MCP tool (and reusable tool): export verified `3MF`, invoke headless `orca-slicer` CLI with printer/filament/process profiles (e.g., Bambu P1S/X1C, Prusa MK4, Klipper generic), parse G-code/3MF metadata, and return real print time, filament weight/length, support volume ratio, and slicer warnings (floating cantilevers, unprintable bridges). Optionally save `.gcode.3mf` ready for Bambu Studio / Bambu Connect / PrusaSlicer. |
| **REQ-7.4** | **Fabrication Service DFM Profiles**          | `walter_bridge/dfm_profiles/`, `walter_bridge/analysis.py`                                         | Add declarative YAML/JSON rule profiles to `audit_dfm(process=..., vendor_profile=...)` for **SendCutSend** (laser/waterjet/sheet metal min feature size, kerf, bend relief, min flange length, closed-contour DXF check), **JLCPCB** (CNC, Sheet Metal, SLA/MJF/FDM), and **PCBWay**. Highlight vendor-specific violations directly on `FaceN`/`EdgeN` in the FreeCAD viewport.                                                                                      |

### Corner Cases

- **Missing `orca-slicer` Binary:** Fail gracefully with `SLICER_UNAVAILABLE` and exact install instructions (`walter-mcp doctor` reports status); never crash the bridge.
- **TechDraw Recomputation Lag:** TechDraw HLR (Hidden Line Removal) projections can be slow on high-poly fillets. Enforce `deadline_ms` timeout, disable unnecessary cosmetic threads during HLR, and verify `page.State` before PDF export.
- **SendCutSend Open Contours / Duplicate Lines in DXF:** Run automated 2D DXF topology verification (closed outer loop, zero duplicate overlapping edges, bend lines on separate layer) inside the existing round-trip verifier.

### Verification & Acceptance Criteria

- **Headless & GUI Tests:**
- Generate a TechDraw sheet for a bracket with 4 countersunk M4 holes -> assert hidden lines enabled, hole callouts present, title block populated, zero view overlaps, and non-empty valid PDF generated.
- Run `audit_dfm(vendor_profile="sendcutsend")` on a sheet metal part with a deliberately undersized flange and an unclosed DXF -> assert exact face/edge violation reported and highlighted.
- Run `slice_for_3d_printing` (mocked unit test + real headless OrcaSlicer test when binary present) -> assert structured print time, filament grams, and `.gcode.3mf` output.

- **ADR:** Add `docs/adr/0036-production-techdraw-slicer-and-vendor-dfm.md`.

---

## Phase 8: Full CNC Cycle (DFM → Native CAM → G-Code) & Fasteners Workbench

**Goal:** Combine W.A.L.T.E.R.’s industry-leading 8-ADR CNC DFM with native FreeCAD `CAM` toolpaths and `Fasteners` hardware to close the loop from parametric CAD directly to machine-ready G-code.

### Detailed Requirements

| ID          | Workstream                                   | Target Modules                                                | Technical Specification                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| ----------- | -------------------------------------------- | ------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **REQ-8.1** | **Native FreeCAD `CAM` Workbench Wrapper**   | `walter_bridge/cam.py`, `walter_mcp/server.py`                | Add `cam` toolset: `get_cam_capabilities`, `create_cam_job` (stock box/cylinder, WCS origin, setup sheet), `add_cam_toolbit` (endmill, ballnose, drill, chamfer bit from native ToolBit library), `add_cam_operation` (`Profile`, `PocketShape`, `Drilling`, `Face`, `Adaptive`), `inspect_cam_job` (estimated cycle time, rapid/feed lengths, Z-min clearance checks), and `export_gcode` (post-processors: `grbl`, `linuxcnc`, `fanuc`, `haas`, `mach3_mach4`). |
| **REQ-8.2** | **DFM-to-CAM Closed Loop**                   | `walter_bridge/cam.py`, `skills/walter-analysis-dfm/SKILL.md` | Automatically pre-flight `create_cam_job` / `add_cam_operation` against W.A.L.T.E.R.’s CNC DFM checks (min internal corner radius vs selected toolbit diameter, Z-axis tool reach vs pocket depth, stock containment) and refuse or warn when a toolbit cannot physically reach a feature.                                                                                                                                                                        |
| **REQ-8.3** | **Native `Fasteners` Workbench Integration** | `walter_bridge/workbenches.py`, `walter_mcp/server.py`        | Expose `add_fastener` and `add_fastener_to_holes` (wrapping FreeCAD’s `Fasteners` addon when installed): insert ISO/DIN hex bolts, socket head cap screws (`ISO4762`), countersunk screws (`ISO10642`), nuts, washers, and threaded inserts aligned automatically to circular hole edges/axes, linked via `App::Link` for repeated instances.                                                                                                                     |

### Corner Cases

- **CAM Workbench Naming Across FreeCAD Versions:** FreeCAD renamed `Path` to `CAM` in 1.0+. Resolve both `Path` and `CAM` module paths cleanly in `walter_tools/sdk.py`.
- **G-Code Safety Disclaimer & Sanity Checks:** Never emit G-code with negative stock crashes, missing safe-Z retracts, or zero spindle RPM/feedrate. Run a static G-code sanity parser (`G0`/`G1` bounds vs stock bounding box) before returning the file path.
- **`Fasteners` Addon Not Installed:** Report cleanly in `get_workbench_capabilities` and `walter-mcp doctor` without breaking core modeling tools.

### Verification & Acceptance Criteria

- **Headless & GUI Tests:**
- Create a parameterized CNC pocketed plate -> run CNC DFM -> create CAM Job + 6 mm endmill + Pocket + Profile operations -> export GRBL G-code -> assert valid G-code syntax, zero stock-crash bounds violations, and single `Ctrl+Z` rollback of CAM objects.
- Insert 4x `ISO4762` M4 screws onto a 4-hole pattern via `add_fastener_to_holes` -> assert exact axis alignment and `audit_geometry` zero-interference check with clearance holes.

- **ADR:** Add `docs/adr/0037-native-cam-and-fasteners-integration.md`.

---

## Phase 9: Multi-Domain Engineering (Assembly FEM, Injection Molding, Robotics, KiCad & Presentation Renders)

**Goal:** Close every remaining specialized domain gap versus `texttocad.dev` while leveraging FreeCAD’s native assembly, FEM, and B-Rep advantages.

### Detailed Requirements

| ID          | Workstream                                          | Target Modules                                                                   | Technical Specification                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| ----------- | --------------------------------------------------- | -------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **REQ-9.1** | **Bonded Assembly FEM**                             | `walter_bridge/fem.py`, `walter_mcp/server.py`                                   | Extend `run_fem_analysis` to accept multiple bodies/assembly components using native `BooleanFragments` (`CompSolid` mode) or `Fem::ConstraintTie` bonded contacts in CalculiX. Return per-part peak Von Mises stress, safety factor, max displacement, and assembly stress heatmap screenshot.                                                                                                                                                                                                                                                               |
| **REQ-9.2** | **Injection Molding DFM**                           | `walter_bridge/analysis.py`                                                      | Add `process="injection_molding"` to `audit_dfm`: specify pull direction (default `+Z`/`-Z`), check draft angles (flag faces `< min_draft_angle`, e.g., `1.0°–2.0°`), detect undercuts (faces occluded along pull axis), and flag wall-thickness non-uniformity ratios (`max/min > 1.5x`). Highlight offending faces live in the viewport.                                                                                                                                                                                                                    |
| **REQ-9.3** | **Robotics Simulation Export (URDF / SRDF / MJCF)** | `walter_bridge/robotics.py`, `walter_mcp/server.py`                              | Add `export_robotics_model(format="urdf"                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **REQ-9.4** | **Bi-Directional MCAD ↔ ECAD (KiCad)**              | `walter_bridge/ecad.py`, `walter_tools/tools/ecad/`, `skills/walter-ecad-kicad/` | Implement live enclosure-to-PCB workflows: (1) `import_kicad_pcb` (parse `.kicad_pcb` board outline, mounting holes, and component keepout/STEP footprints into a clean native FreeCAD sub-component); (2) `generate_pcb_mounting_features` (auto-generate `VarSet`-driven standoffs and enclosure connector cutouts for USB/buttons/LEDs with configurable clearance); (3) `export_kicad_board_outline` (verified 1:1 DXF/edge-cuts sync back to KiCad); (4) optional `kicad-cli` wrapper (`run_kicad_checks`) for headless ERC/DRC, Gerber, and BOM export. |
| **REQ-9.5** | **GLB Export & Headless Blender Studio Renders**    | `walter_bridge/exporter.py`, `walter_tools/tools/export/blender_render.py`       | Add `GLB` format to `export_manufacturing` (preserving material colors/part names for web viewers). Add an optional `walter_tools/` routine invoking headless `blender --background` (Cycles GPU/CPU) on exported `GLB`/`STEP` to generate studio still renders and turntable `.mp4` animations with a fast low-sample draft mode.                                                                                                                                                                                                                            |

### Corner Cases

- **Non-Touching Bodies in Bonded Assembly FEM:** Pre-flight check pairwise distance between assembly components before meshing; if a gap exceeds tie tolerance, abort cleanly with `DISJOINT_ASSEMBLY_FEM` instead of letting CalculiX diverge with a singular stiffness matrix.
- **Robotics Inertia Frame Alignment:** URDF/MJCF require inertia tensors expressed at the link's center of mass in link-local coordinates (`kg·m²`, meters, radians), whereas FreeCAD uses `mm` and `g/mm³`. Enforce strict unit conversion (`mm -> m`, `mm⁵ -> m⁵`) and validate positive-definite inertia matrices (`Ixx + Iyy > Izz`, etc.) before writing XML.
- **KiCad Coordinate System Flip:** KiCad PCB uses top-left Y-down coordinates while FreeCAD uses right-handed Y-up. Enforce explicit coordinate transform and round-trip hole-center verification (`< 0.01 mm`) on import and export.

### Verification & Acceptance Criteria

- **Headless & GUI Tests:**
- **Bonded Assembly FEM Benchmark:** Two bonded steel plates (100 × 10 × 5 mm each) loaded as a single 100 × 10 × 10 mm cantilever -> assert CalculiX deflection matches analytical Euler-Bernoulli beam within `< 5%`.
- **Injection Molding DFM:** Box with 0° vertical walls and an internal undercut boss -> assert both draft violation and undercut face are flagged and highlighted.
- **URDF/MJCF Export:** 2-DOF Revolute robot arm assembly -> export URDF + MJCF -> validate XML schema, positive-definite inertia tensors, and exact joint axis/origin transforms.
- **KiCad Round-Trip:** Import sample `.kicad_pcb` with 4 mounting holes -> generate standoffs -> verify 0 collisions via `audit_geometry` and `< 0.01 mm` hole-center alignment.
- **GLB Export:** Export multi-body assembly to `.glb` -> verify valid glTF 2.0 binary header and bounding-box parity.

- **ADRs:** Add `docs/adr/0038-assembly-fem-and-molding-dfm.md`, `docs/adr/0039-robotics-urdf-mjcf-export.md`, and `docs/adr/0040-bidirectional-kicad-ecad-bridge.md`.

---

## Master Execution Sequence & Milestones

1. **Sprint 6 (Phase 6 — Distribution, Security & Toolsets):** `uvx walter-mcp` + `doctor` + `--pair-bridge` + `WALTER_TOOLSETS` + FreeCAD 1.1.4 / 26.3 RC verification. _(Highest immediate adoption & token-efficiency ROI.)_
2. **Sprint 7 (Phase 7 — Production Drawings & Print/Fab Bridge):** Production `TechDraw` PDF + `OrcaSlicer` CLI bridge + SendCutSend/JLCPCB DFM profiles. _(Closes `texttocad.dev`’s biggest fabrication UX gap.)_
3. **Sprint 8 (Phase 8 — Native CAM & Fasteners):** `CAM` workbench G-code pipeline linked to CNC DFM + `Fasteners` workbench integration. _(Surpasses `FreeCAD Robust MCP` and `GenCAD`.)_
4. **Sprint 9 (Phase 9 — Multi-Domain Engineering):** Bonded Assembly FEM + Injection Molding DFM -> Robotics URDF/MJCF -> Bi-directional KiCad MCAD↔ECAD -> GLB + Blender Cycles render tool. _(Complete feature supremacy across every mechanical & mechatronics workflow.)_

### Final Sign-Off Gate (Every Sprint)

Before closing any sprint:

1. Update affected skills in `skills/` and verify `tests/unit/test_skill_isolation.py` passes with zero overlapping rules or legacy references.
2. Append the sprint’s ADR(s) to `docs/adr/` and `docs/adr/README.md` (passing `scripts/check_adr_append_only.py`).
3. Run `./scripts/verify_local.sh` (unit + headless + `walter_tools/tests` + GUI/E2E + ruff) with 100% pass rate.
4. Sync `walter-cad-assistant-site` (`scripts/build_site.py && scripts/verify_site.py`) to reflect new capabilities and updated installers.
