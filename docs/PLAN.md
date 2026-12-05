# Engineering Plan: Transitioning from Text-to-CAD to the "FreeCAD — AI — Engineer" Triangle

## 1. System Architecture & Core Invariants

The original Text-to-CAD workflow relies on an external Python script (`build123d`) as the source of truth, a custom MCP viewer for topology selection, and a headless rebuild loop. Refactoring this for a mature, collaborative CAD environment shifts the single source of truth to the **live FreeCAD document graph (DAG)** in memory.

### Architectural Layers

1. **FreeCAD In-Process Live Bridge (Addon/Workbench):** A lightweight local RPC server running inside the active FreeCAD GUI process. All mutations execute on the Qt main thread via a thread-safe queue, guaranteeing zero-restart live updates.
2. **External MCP Server (Thin Proxy):** Translates AI client tool calls into structured RPC payloads, manages session state, handles image streaming, and enforces schema validation.
3. **Native-First Modeling & Analysis Engine:** High-level primitives backed by native FreeCAD workbenches (`PartDesign`, `Sketcher`, `VarSet`, `Assembly`, `FEM`, `TechDraw`, `SheetMetal`).
4. **Python Reinforcement & Tool Registry (`freecad_ai_tools/`):** A versioned, searchable local library of reusable Python utilities that extends native capabilities when standard GUI operations are insufficient.
5. **Refactored Skill Suite:** Modular Markdown skills governing live co-editing, parametric hygiene, QA loops, DFM validation, and tool promotion.

### Non-Negotiable System Invariants

* **Zero-Restart Sync:** Every AI operation reflects immediately in the open FreeCAD viewport via `doc.recompute()` and `Gui.updateGui()`.
* **Bi-Directional Co-Editing:** The engineer may edit any sketch, parameter, or feature manually between AI turns. The AI must never assume its internal memory matches the document state; it must read the live DAG before mutating.
* **Native Undo/Redo Safety:** Every AI action is wrapped in a FreeCAD transaction (`openTransaction` / `commitTransaction` / `abortTransaction`) so the engineer can revert any AI turn with a single `Ctrl+Z`.
* **Native-First Geometry:** Dumb solids (`Part.show()`) are forbidden for primary design geometry. All features must be parametric, inspectable, and editable by a human engineer.

---

## 2. Phase 1: Live-Bridge & State Awareness (MVP)

### Detailed Requirements

| ID | Requirement | Technical Specification |
| --- | --- | --- |
| **REQ-1.1** | **Thread-Safe RPC Server** | Run an async TCP/JSON-RPC (or Unix Domain Socket) server on `127.0.0.1:<port>` in a background daemon thread. Incoming commands are pushed to a `queue.Queue`. A `PySide.QtCore.QTimer` (20–50 ms interval) on the main GUI thread dequeues, executes, and resolves a `concurrent.futures.Future` back to the RPC thread. |
| **REQ-1.2** | **Atomic Transactions & Rollback** | Wrap every write RPC in `doc.openTransaction(f"AI: {action_name}")`. On exception or failed recompute (any object entering `Error` state unless explicitly permitted), call `doc.abortTransaction()` and return the pre-mutation state alongside diagnostics. |
| **REQ-1.3** | **Compact DAG & State Serialization** | Implement `inspect_document(depth, filter)` returning JSON: document metadata, `DocumentModified` hash/counter, object tree (`Name`, `Label`, `TypeId`, `Parents`, `Children`, `State`, `Visibility`), active `Body`, and all `App::VarSet` / `Spreadsheet` variables with current evaluated values and expressions. |
| **REQ-1.4** | **Native Selection & Provenance** | Implement `get_selection()` reading `Gui.Selection.getSelectionEx()`. For each selected item, return: object name, sub-element (`Face7`, `Edge12`, `Vertex3`), bounding box, surface/curve type (plane, cylinder, circle), center/axis/normal/radius/area, and upstream provenance (the generating `Feature` and parent `Sketch` / constraint names). |
| **REQ-1.5** | **Multi-View Viewport Snapshotting** | Implement `capture_viewport(views, display_mode, clip_plane, resolution)` using `Gui.ActiveDocument.ActiveView.saveImage()` (or offscreen `Coin3D` camera clone so the engineer's camera angle is restored immediately after capture). Support `iso`, `front`, `top`, `right`, `wireframe`, and cross-section clipping planes. |
| **REQ-1.6** | **Structured Error Diagnostics** | OpenCASCADE kernel errors are frequently opaque. Capture `FreeCAD.Console` observer output during execution, `obj.State`, `obj.getStatusString()`, sketch solver `DoF` and conflicting/redundant constraint indices, and return a unified JSON error schema.

 |
| **REQ-1.7** | **Document Change Detection** | Attach a `DocumentObserver` (`slotChangedObject`, `slotCreatedObject`, `slotDeletedObject`) incrementing a monotonic `state_revision` integer. Every write call accepts an optional `expected_revision`; mismatches trigger an optimistic-lock warning so the AI re-reads human edits before applying changes. |

### Corner Cases

* **Engineer inside Modal Dialog / Task Panel:** If the engineer currently has a Sketch open in edit mode (`Gui.ActiveDocument.getInEdit() is not None`) or a Pad/Fillet task dialog active, mutating the document can corrupt state or crash Qt. The bridge must detect active edit modes and return a structured `BUSY_IN_EDIT_MODE` error (with option to target the open sketch read-only or ask the engineer to close the task panel).
* **No Active Document / Multiple Open Documents:** RPC calls must explicitly target `doc_name` (defaulting to `App.ActiveDocument.Name`) and fail gracefully with `NO_ACTIVE_DOCUMENT` instead of throwing `AttributeError`.
* **Unsaved Document / Dirty State:** Operations must work on in-memory unsaved documents (`doc.FileName == ""`) without assuming a disk path exists.
* **Long-Running Recomputes / GUI Freeze:** Heavy booleans or patterns can block the Qt event loop. Enforce configurable execution timeouts and watchdog logging; return `TIMEOUT_EXCEEDED` cleanly.
* **Camera Jitter During Snapshotting:** Capturing 4 orthogonal views must not leave the engineer staring at the bottom of their model. Camera state (`view.getCameraNode()` or `getCamera()`) must be saved in a `try...finally` block and restored identically.

### Checks & Verification Tests

* **Unit Tests:** Queue marshaling, JSON-RPC serialization, optimistic locking revision mismatch detection, `ConsoleObserver` log capture.
* **Integration Tests (FreeCAD GUI Harness):**
1. Execute 50 rapid consecutive RPC mutations (`create_box`, `resize`, `recompute`) — verify zero Qt segfaults and UI responsiveness.
2. Trigger a deliberately invalid operation (e.g., Pad length = 0 or self-intersecting sketch) — verify `abortTransaction()` leaves the document at the exact prior `state_revision` and geometry hash.
3. Trigger `Gui.runCommand('Std_Undo')` after an AI multi-step tool call — verify all sub-operations undo in a single click.
4. Open `Sketch` in edit mode manually, issue a write RPC — verify `BUSY_IN_EDIT_MODE` is returned without crashing.
5. Select a cylindrical hole face in GUI, call `get_selection()` — verify returned radius, axis vector, and owning `Pocket`/`Hole` feature name match ground truth within `1e-4 mm`.



### Acceptance Criteria

* [x] AI edits appear in the active FreeCAD viewport in `< 500 ms` for standard parametric models without restarting or reloading files.
* [x] Single `Ctrl+Z` cleanly reverts any atomic AI tool call.
* [x] `capture_viewport()` returns crisp PNGs across 4 standard views and restores the user's exact camera pose in `< 1.5 s`.
* [x] Manual edits made by the engineer between turns are detected via `state_revision` and accurately reflected in `inspect_document()`.

---

## 3. Phase 2: Native-First Modeling Layer & Parametric Hygiene

### Detailed Requirements

| ID | Requirement | Technical Specification |
| --- | --- | --- |
| **REQ-2.1** | **Parametric Tree Enforcement** | Provide high-level MCP tools mapped strictly to native objects: `create_body`, `create_varset`, `set_parameter`, `create_sketch`, `add_sketch_geometry_and_constraints`, `add_pad`, `add_pocket`, `add_revolution`, `add_pattern`, `add_dressup` (Fillet/Chamfer), `add_datum_plane`. |
| **REQ-2.2** | **Centralized Parameter Management** | Enforce `App::VarSet` (FreeCAD 1.0+ native standard) as the default parameter container, with read/write fallback support for legacy `Spreadsheet::Sheet` if already present in an engineer's file. All key dimensions must bind via `setExpression()`. |
| **REQ-2.3** | **Zero-DoF Sketch Verification** | `add_sketch_geometry_and_constraints` must run `sketch.solve()` and return exact `DoF` count, list of unconstrained vertices/edges, and redundant/conflicting constraint IDs. Support named constraints (`sketch.renameConstraint(idx, "hole_dia")`) for stable expression references. |
| **REQ-2.4** | **TNP (Topological Naming Problem) Mitigation** | Default sketch attachment (`Support`) must target Origin planes (`XY_Plane`, `XZ_Plane`, `YZ_Plane`) or parameterized `PartDesign::DatumPlane` / `DatumLine` using `AttachmentOffset` expressions referencing `VarSet`. Attaching sketches to generated `FaceN` requires explicit override and logs a TNP warning. |
| **REQ-2.5** | **Feature Ordering Discipline** | Dress-up features (`Fillet`, `Chamfer`, `Draft`) must be placed at the tail of the `PartDesign::Body` tree. When inserting a structural feature before existing dress-ups, support `Body.Tip` switching or explicit reordering with post-recompute verification. |
| **REQ-2.6** | **Workbench Breadth** | Expose native wrappers for `Assembly` (FreeCAD 1.0 built-in Ondsel/native solver joints: Fixed, Revolute, Cylindrical, Slider) and `SheetMetal` (base wall, bend, unfold) when those workbenches are installed. |
| **REQ-2.7** | **Controlled Python Escape Hatch** | Provide `execute_freecad_python(code, reason, expected_revision)` strictly for operations not yet covered by native MCP primitives. Every call requires a non-empty `reason` field (used in Phase 4 to detect missing reusable tools) and executes inside the same atomic transaction wrapper. |

### Corner Cases

* **Multi-Solid Violation in `PartDesign::Body`:** Creating a Pad/Pocket that splits a Body into two disjoint solids triggers an invalid state (unless FreeCAD 1.0 `AllowCompound` is explicitly intended). The tool must detect `len(body.Shape.Solids) != 1` and report it immediately.
* **Fillet/Chamfer Radius Overflow:** Applying a fillet larger than an adjacent edge/face causes OpenCASCADE to fail silently or produce corrupted faces. Validate maximum feasible radius or abort transaction cleanly with failing edge IDs.
* **Engineer-Renamed Labels vs Internal Names:** Engineers rename `Label` (e.g., `"Mounting Plate"`) while FreeCAD internal `Name` remains `"Pad003"`. All tools must resolve objects by `Name` unambiguously while exposing both `Name` and `Label` to the AI.
* **Expression Syntax & Unit Mismatches:** FreeCAD's `ExpressionEngine` enforces dimensional analysis (e.g., adding `mm` to a dimensionless integer fails). Validate expressions via `doc.recompute()` and surface exact parser errors.
* **External Geometry References (`addExternal`) Breaking:** If an engineer modifies an upstream sketch and breaks an external edge projection, detect broken links (`Sketch` status) and flag them for re-anchoring.

### Checks & Verification Tests

* **Parametric Robustness Test (Stress Sweep):** Build a reference bracket with `VarSet` parameters (`width`, `thickness`, `hole_dia`, `flange_angle`). Programmatically vary each parameter by $\pm 30\%$ across 10 permutations — assert `0` recompute errors, `0` broken sketches, and `BOPCheck` valid across all 10 states.
* **Sketch Constraint Hygiene Check:** Assert every AI-generated sketch reaches `DoF == 0` with zero redundant constraints.
* **Human Co-Editing Test:** AI creates a parameterized housing -> Engineer manually edits a `VarSet` thickness and adds a pocket in GUI -> AI inspects document, adds mounting bosses referencing the updated `VarSet` -> Assert engineer's pocket remains intact and uncorrupted.
* **TNP Resilience Test:** AI adds a sketch on a DatumPlane offset by `VarSet.Height`, then modifies the base sketch topology (adding a cutout that changes face numbering) — assert downstream features remain intact without face-flipping.

### Acceptance Criteria

* [x] 100% of primary AI-created geometry resides inside clean `PartDesign::Body` / `App::Part` hierarchies with zero dumb solids.
* [x] All AI-created sketches pass `DoF == 0` validation without conflicting constraints.
* [x] Modifying any `VarSet` parameter manually in FreeCAD updates the 3D geometry cleanly without breaking downstream features.
* [x] Feature tree naming is human-readable (meaningful `Label`s for sketches, features, and constraints).

---

## 4. Phase 3: Native Engineering Analysis, QA & Manufacturing Pipeline

### Detailed Requirements

| ID | Requirement | Technical Specification |
| --- | --- | --- |
| **REQ-3.1** | **Automated Geometry & Assembly Audit** | Implement `audit_geometry(objects)`: runs `Part.BOPCheck` (`shape.check(True)`), verifies closed manifold solids (`isValid()`, `isClosed()`), computes volume, bounding box, center of mass, and runs pairwise assembly interference checks (`s1.common(s2).Volume > tolerance`). |
| **REQ-3.2** | **Structured Visual QA Loop** | Port the Text-to-CAD visual self-review concept to FreeCAD: after every structural milestone, capture standardized views (Isometric + 3 Orthographic + optional section cut) alongside dimensional annotations/bounding box overlay, verifying visual intent against requirements before presenting to the engineer.

 |
| **REQ-3.3** | **Native FEM / CalculiX Integration** | Implement MCP wrappers over FreeCAD's native `FEM` workbench: create `Analysis`, assign material, apply `ConstraintFixed` / `ConstraintForce` / `ConstraintPressure` (by selection or geometric query), generate mesh (`Gmsh` or `Netgen`), run `CalculiX` (static stress and modal frequency analysis), and return structured results (max Von Mises stress, safety factor, max displacement, lowest natural frequencies + screenshot of stress heatmap).

 |
| **REQ-3.4** | **DFM & Fabrication Validation** | Integrate modular DFM checklists (FDM 3D printing: overhang angles, min wall thickness, clearance tolerances; Sheet Metal: bend radius, bend-to-hole distance, K-factor; CNC: internal corner radii, tool accessibility). Report violations mapped directly to specific `FaceN`/`EdgeN` IDs so they can be highlighted in the FreeCAD viewport (`Gui.Selection.addSelection`).

 |
| **REQ-3.5** | **Verified Manufacturing Exports** | Implement `export_manufacturing(format, objects, options)` for `STEP`, `3MF`, `STL`, and `DXF` (including flat-pattern unfold for SheetMetal). Mandatory post-export validation: re-import exported file in a temporary hidden document and verify bounding box, volume (for 3D), or outer contour & hole diameters (for 2D DXF) within `0.01 mm` to prevent scale/projection hallucinations.

 |
| **REQ-3.6** | **TechDraw Automation** | Provide basic native `TechDraw` page generation (standard template, 3-view projection group, key overall and feature dimensions driven by model geometry). |
| **REQ-3.7** | **Git-Friendly Model Snapshots** | Because `.FCStd` is a ZIP archive of XML and B-Rep blobs, implement `export_semantic_snapshot()` writing a deterministic `.fcstd.snapshot.json` (feature tree, expressions, `VarSet` values, sketch constraints, bounding boxes) next to the `.FCStd` file for human-readable Git diffs between engineer and AI commits. |

### Corner Cases

* **Missing External Solvers (`gmsh`, `ccx`):** FreeCAD FEM depends on external binaries. Detect binary availability at startup (`Fem.FemToolsCcx`) and return actionable installation/path diagnostics instead of raw subprocess crashes.
* **Non-Manifold / Zero-Thickness Geometry Entering Mesher:** Thin slivers or tangent faces cause Gmsh to hang or fail. Pre-flight every FEM call with `audit_geometry()` (`BOPCheck`) and enforce a solver timeout.
* **DXF Export Projection Distortion:** Exporting a 3D face to DXF from an active non-normal camera view can stretch holes or scale dimensions. Enforce explicit projection along the face normal (`Draft.make_shape2dview` / `TechDraw` / `importDXF` with explicit 1:1 scale and Z-normal alignment) plus re-import verification.


* **Floating-Point Noise in Collision Checks:** Touching mated faces can report micro-intersections (`Volume ~ 1e-9 mm³`). Enforce a configurable interference threshold (e.g., `> 0.05 mm³` or `> 0.01 mm` penetration depth).

### Checks & Verification Tests

* **Interference Detection Test:** Create two parts with (a) `0.2 mm` clearance, (b) exact flush contact (`0.0 mm`), and (c) `0.5 mm` overlap — assert `audit_geometry` flags collision *only* for (c).
* **DXF Round-Trip Accuracy Test:** Export a bracket with a `10.00 mm` diameter hole to DXF -> re-import into temporary FreeCAD document -> measure circular edge diameter -> assert `abs(measured - 10.00) < 0.005 mm`.
* **FEM Cantilever Benchmark Test:** Generate a standard steel cantilever beam (`100 x 10 x 10 mm`, fixed at one end, `100 N` tip load) -> run native FEM pipeline -> compare CalculiX max deflection and bending stress against analytical Euler-Bernoulli beam formula ($\delta = \frac{FL^3}{3EI}$, $\sigma = \frac{My}{I}$) -> assert error `< 5%`.
* **Viewport Highlighting Check:** Run a DFM check that flags a thin wall (`< 0.8 mm`) — verify the offending face is programmatically highlighted in the live FreeCAD viewport for the engineer.
* **CNC Internal-Corner Test:** Audit a native square pocket. Report each
  Z-accessible concave vertical corner as an exact `EdgeN` with zero measured
  radius, report undersized partial concave cylindrical fillets as exact
  `FaceN` findings, preserve the live shape/revision, and ignore convex exterior
  edges and full circular holes.
* **CNC Fixture Sweep Test:** Identify an upward-facing pocket floor, declare
  cutter/holder diameters and fixture objects, and assert the native headless
  audit reports only the colliding cylindrical envelope while preserving the
  document geometry and `state_revision`.
* **CNC Lateral Sweep Test:** Declare explicit absolute-XY straight path
  segments at a native pocket floor and assert the audit reports the cutter or
  holder's volume-thresholded workpiece collision while preserving the live
  geometry and `state_revision`.
* **CNC Stock Allowance Test:** Declare an explicit native stock solid and
  assert full-solid containment plus the minimum six-sided axis-aligned
  allowance. Insufficient margin or outside-stock volume must be reported while
  preserving live geometry, object count, and `state_revision`.

### Current DFM Scope

* [x] FDM planar minimum-wall, overhang, and interference checks.
* [x] SheetMetal bend radius, bend-to-hole clearance, and K-factor checks.
* [x] CNC Z-axis internal-corner radius checks for sharp planar and partial
  cylindrical concave corners.
* [x] CNC Z-axis pocket-floor tool reach, depth, and top-down obstruction
  screening.
* [x] CNC global Z cutter/holder swept-envelope versus named fixture collision
  screening.
* [x] Bounded CNC straight-segment lateral swept-path screening for explicit
  absolute-XY paths with cylindrical cutter and holder envelopes.
* [x] Explicit arbitrary tool-axis center-line reach, obstruction, and
  stationary cutter/holder fixture-envelope screening.
* [x] Exact straight-segment arbitrary-axis lateral cutter/holder sweep
  screening for explicit axis-normal XY-projected paths.
* [x] Explicit tapered cutter envelopes for stationary and lateral screening.
* [x] Explicit native stock containment and bounded axis-aligned allowance
  checks for CNC.
* [ ] CAM toolpath inference, undercut, and multi-setup analysis.

### Acceptance Criteria

* [x] Every exported `STEP`/`3MF`/`DXF` passes automated round-trip dimensional verification.
* [x] Native FEM static and modal analyses execute end-to-end on the live model and return structured engineering metrics + heatmap screenshot.
* [x] DFM violations pinpoint exact sub-elements and highlight them live in FreeCAD.
* [x] Semantic JSON snapshots produce clean, deterministic Git diffs across consecutive AI and human edits.

---

## 5. Phase 4: Python Reinforcement & Self-Evolving Tool Ecosystem

### Detailed Requirements

| ID | Requirement | Technical Specification |
| --- | --- | --- |
| **REQ-4.1** | **Local Tool Repository Structure** | Create `freecad_ai_tools/` with strict layout: `registry.json`, `tools/<category>/<tool_name>.py`, `tests/test_<tool_name>.py`, and a shared `sdk.py` helper library. |
| **REQ-4.2** | **Machine-Readable Registry Schema** | Each entry in `registry.json` defines: `id`, `version`, `category` (`modeling`, `analysis`, `dfm`, `export`, `inspection`), `description`, `tags`, `min_freecad_version`, `parameters` (JSON Schema), `returns` (JSON Schema), `native_objects_created`, `usage_count`, and `test_status`. |
| **REQ-4.3** | **Search-First MCP Interface** | Expose `search_reusable_tools(query, category)` and `run_reusable_tool(tool_id, params)` directly through MCP. Hot-reload Python modules (`importlib.reload`) inside FreeCAD so newly created tools work immediately without restarting FreeCAD. |
| **REQ-4.4** | **Tool Promotion Protocol ("Search → Execute → Promote")** | Track calls to `execute_freecad_python(code, reason)`. Whenever the AI writes custom Python logic that solves a recurring or generalizable engineering problem (e.g., heat-set insert bosses, countersunk bolt circles, enclosure snap-fit lips, clearance sweeps), trigger a promotion workflow: parameterize the script, add type hints/docstrings, write a smoke test, register it in `registry.json`, and execute it via `run_reusable_tool`. |
| **REQ-4.5** | **Safety & Isolation Policy** | Newly promoted tools must pass AST static checks (blocking unsafe calls like `subprocess.Popen` unless whitelisted, raw file deletion outside project workspace, or GUI thread blocking loops) and must operate strictly through FreeCAD's transaction wrapper. |
| **REQ-4.6** | **Initial Seed Library** | Pre-populate the registry with 5 high-value native-generating tools: `bolt_pattern_holes` (ISO M2–M10 clearance/tapped/heat-set), `wall_thickness_analyzer`, `assembly_clearance_matrix`, `enclosure_lip_and_groove`, and `verified_dxf_sheet_export`. |

### Corner Cases

* **Module Caching & Stale State:** Python caches imported modules in `sys.modules`. Editing a tool on disk while FreeCAD is running will execute stale code unless the bridge explicitly invalidates/reloads the module and its local submodules before invocation.
* **Duplicate / Fragmented Tools:** Without semantic deduplication, the AI might create `make_m3_hole.py`, `create_m3_boss.py`, and `add_screw_hole.py`. Require `search_reusable_tools()` before any promotion; prefer extending an existing tool with optional parameters over creating a near-duplicate.
* **FreeCAD Version Drift:** APIs differ between FreeCAD 0.21, 1.0, and 1.1 (e.g., `VarSet`, `Assembly`, `PartDesign` attachment property names). Tools must declare `min_freecad_version` and use compatibility shims in `sdk.py`.
* **Broken Promoted Tool:** A newly promoted tool must never pollute `registry.json` if it fails its own headless smoke test. Only tools with `test_status == "passing"` are exposed as `stable`.

### Checks & Verification Tests

* **Hot-Reload Test:** Run a tool returning version `"1.0"`, modify its Python source on disk to return `"1.1"`, invoke `run_reusable_tool` without restarting FreeCAD — assert `"1.1"` is returned.
* **AST Security Gate Test:** Attempt to register a tool containing `os.remove("/tmp/x")` or `eval(...)` — assert registration is rejected with a specific policy violation.
* **Automated Tool Test Suite:** Run `freecadcmd -c "pytest freecad_ai_tools/tests"` — assert 100% pass rate for all registered tools, verifying each tool leaves zero orphan objects and passes `BOPCheck`.
* **Deduplication Check:** Prompt the AI twice across separate sessions to build a parameterized M3 bolt circle — verify Session 2 discovers and invokes the existing registered tool instead of rewriting raw Python.

### Acceptance Criteria

* [x] New Python tools become callable inside the running FreeCAD session immediately after creation (zero restart).
* [x] Every promoted tool includes JSON Schema metadata, passes AST safety checks, and passes an automated FreeCAD headless test.
* [x] Tool reuse rate increases measurably across repeated tasks, reducing raw `execute_freecad_python` calls over time.

---

## 6. Phase 5: Skill Suite Refactoring Specification

Replace the legacy `text-to-CAD` skills (centered on `build123d` and external viewers) with five modular, non-overlapping skills tailored to the FreeCAD — AI — Engineer triangle:

| Skill Name | Replaces | Primary Responsibilities & Hard Rules |
| --- | --- | --- |
| **`freecad-live-workflow`** | `build123d` edit loop & MCP viewer skill | Mandatory pre-edit `inspect_document()` check; handling `state_revision` conflicts gracefully; using `get_selection()` to resolve engineer references ("this face", "selected hole"); respecting active edit modes; narrating concise transaction summaries for `Ctrl+Z` transparency. |
| **`freecad-native-modeling`** | `build123d` syntax & modeling skill | Native-first hierarchy (`PartDesign::Body`, `VarSet`, `Sketcher` DoF=0); TNP avoidance rules (Origin/Datum planes); dress-ups last; naming conventions for features and constraints; `Assembly` & `SheetMetal` best practices. |
| **`freecad-qa-visual-review`** | Snapshot & critic review loop

 | Trigger criteria for `capture_viewport()`; multi-angle + section-cut inspection protocol; mandatory `audit_geometry()` (`BOPCheck` + collisions) after structural changes; objective dimensional cross-checks against user specs. |
| **`freecad-analysis-dfm`** | Standalone CalculiX & fabrication skills

 | Native `FEM` setup workflow (mesh refinement, boundary condition sanity checks, interpreting Von Mises & modal modes); process-specific DFM rules (FDM, Sheet Metal, CNC); highlighting defects in viewport; mandatory round-trip verification on `STEP`/`3MF`/`DXF` exports. |
| **`freecad-tool-evolution`** | *(New)* | Strict "Search → Reuse → Promote" loop; querying `registry.json` before writing raw Python; criteria for promoting custom scripts to `freecad_ai_tools/`; writing tests and keeping tool documentation concise and accurate. |

### Skill Quality Checks

* **Zero Legacy Contamination:** Grep all refactored skills for `build123d`, `CadQuery`, `Excalidraw`, or external viewer references — assert `0` unintended leftovers.
* **Trigger Isolation Test:** Test 15 representative user prompts (modeling, DFM review, FEM vibration analysis, manual selection edit, custom script creation) — assert the correct skill subset activates with zero contradictory instructions.

---

## 7. Master End-to-End Verification Matrix

To sign off the complete refactoring, the system must pass four end-to-end benchmark scenarios running against a live FreeCAD GUI instance:

| Benchmark | Scenario | Automated & Manual Checks | Pass Criteria |
| --- | --- | --- | --- |
| **E2E-1: Collaborative Bracket Co-Design** | AI creates a parametric L-bracket with `VarSet`. Engineer manually opens FreeCAD, changes `Thickness` in `VarSet`, selects one flange face, and prompts: *"Add 4 countersunk M4 holes with 10 mm edge margin on this face."* | Verify `get_selection()` resolves the face; AI re-reads updated `Thickness`; creates DoF=0 sketch on DatumPlane/face; `BOPCheck` valid; engineer presses `Ctrl+Z` once to verify clean rollback, then `Ctrl+Y` to restore. | Zero restart; human edit preserved; `DoF == 0`; valid solid; single-step Undo/Redo works. |
| **E2E-2: Assembly Interference & DFM Loop** | Load a 3-part enclosure + PCB assembly with an intentional screw boss collision and a `0.5 mm` thin wall. Ask AI to audit and fix for FDM 3D printing. | Verify `audit_geometry()` detects exact collision volume and thin wall; highlights offending faces in viewport; AI adjusts `VarSet` clearances; re-audits; exports `3MF` and verifies bounding box/manifold integrity. | 0 collisions post-fix; all walls $\ge$ min spec; valid manifold `3MF` export. |
| **E2E-3: Structural Vibration / Stress Fix (FEM)** | Model a servo mounting bracket that deflects excessively under load (mirroring the robot shoulder use case). Ask AI to diagnose and reinforce.

 | AI runs native `FEM` (Gmsh + CalculiX), reports baseline max displacement & 1st modal frequency, adds parametric gussets/collar in `PartDesign`, re-runs `FEM`, and reports quantitative improvement with before/after snapshots. | Measurable stress/deflection reduction verified by CalculiX; parametric tree remains clean. |
| **E2E-4: Tool Discovery & Promotion** | Ask AI to generate a custom parametric snap-fit cantilever clip (not yet in registry), then in a new session ask for a different enclosure using snap-fit clips. | Session 1 writes Python, promotes it to `freecad_ai_tools/`, passes headless test, hot-reloads, and executes. Session 2 queries `search_reusable_tools()` and invokes the promoted tool directly. | Tool hot-reloads without restart; passes AST & pytest checks; reused cleanly in Session 2. |

### Recommended Implementation Order

1. **Sprint 1 (Foundation):** Build Phase 1 Live-Bridge Addon + Thin MCP proxy + Phase 1 automated GUI test suite.
2. **Sprint 2 (Modeling Core):** Implement Phase 2 native modeling MCP primitives + `freecad-live-workflow` and `freecad-native-modeling` skills. Run **E2E-1**.
3. **Sprint 3 (QA, Export & Analysis):** Implement Phase 3 `audit_geometry`, verified exports, DFM highlighting, and native `FEM` wrappers + `freecad-qa-visual-review` and `freecad-analysis-dfm` skills. Run **E2E-2** and **E2E-3**.
4. **Sprint 4 (Self-Evolving Ecosystem):** Implement Phase 4 `freecad_ai_tools/` registry, hot-reloader, AST safety gate, seed tools, and `freecad-tool-evolution` skill. Run **E2E-4**.

### Local Sign-Off

On 2026-12-05, `scripts/verify_local.sh` passed the complete local verification
matrix: unit tests, Ruff, append-only ADR enforcement, headless native FreeCAD
tests, all phase smoke harnesses, and E2E-1 through E2E-4. This sign-off uses local
Flatpak/AppImage installations only; it does not require GitHub Actions.
