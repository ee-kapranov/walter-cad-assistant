# AGENTS.md — W.A.L.T.E.R. (`walter-cad-assistant`)

**W.A.L.T.E.R.** (_Workbench Assistant for Live Topology, Engineering & Review_) is a live, bi-directional AI engineering partner built around the **FreeCAD — AI — Engineer** triangle.

Unlike script-first `text-to-CAD` pipelines that regenerate geometry from external Python scripts, W.A.L.T.E.R. treats the **live FreeCAD document DAG in memory** as the single source of truth. Both the human engineer and the AI co-edit the same native parametric model in real time with zero restarts and full native `Ctrl+Z` Undo/Redo support.

---

## 0. Execution Gate & Token-Efficiency Protocol (Mandatory)

### 0.1 Plan -> Confirm -> Execute (No Blind Mutations)

Before modifying ANY repository file or mutating the live FreeCAD document:

1. **Read minimally:** Inspect ONLY the files, `git diff`, or FreeCAD DAG nodes strictly required for the current goal. Never dump entire directories or unrelated ADRs into context.
2. **Output a concise Change Plan:**
   - **Goal:** 1 sentence.
   - **Exact Scope:** Files to edit/create (or FreeCAD objects/VarSet parameters to mutate) + whether a new append-only ADR is needed.
   - **Checks:** Exact verification command (`pytest`, `freecadcmd`, `./scripts/verify_local.sh`, or `audit_geometry`/`audit_dfm`).
   - **Risks / Invariants:** Confirm zero violations (Qt main-thread, atomic `WALTER:` undo, `BUSY_IN_EDIT_MODE`, no GitHub Actions, append-only ADRs).
3. **STOP and wait for explicit approval** ("Go" / "Ок") before running write tools.
   _(Exception: tiny 1–3 line read-only queries or single-line typo fixes explicitly approved upfront.)_

### 0.2 Git Branch Discipline (Mandatory)

- **Never commit to `master`.** Every repository change must be made and committed on a separate work branch.
- Before starting work, check the active branch. If it is `master`, create a descriptive branch from `master` (for example, `agents/git-branch-discipline`) before editing or committing.
- Keep one coherent unit of work per branch. Do not mix unrelated tasks on the same branch.
- Do not switch branches or abandon uncommitted work without the engineer's explicit approval.
- For pull requests and final handoff, identify the work branch; never present `master` as the branch containing the task changes.

### 0.3 Context Hygiene & Agent Handoff (Token Efficiency)

Actively protect the context window. You MUST proactively suggest one of the following whenever it saves tokens or prevents context rot:

- **Reset Context (`/clear` or new session):** Immediately after a Plan is approved (save the plan to a short handoff file like `.walter_handoff.md` and start a fresh Executor session) OR after completing a milestone/sprint, OR when conversation history exceeds ~10–15 turns / large logs accumulate.
- **Spawn / Switch to a Subagent or Lighter Model:**
  - _Read-only search, log parsing, test-output triage, grep audits_ -> delegate to a fast/cheap subagent and return only a 5–10 line summary.
  - _Independent QA / Diff review / DFM audit_ -> run in a fresh agent with zero prior debugging history so it reviews objectively on minimal tokens.
  - _Heavy architecture, TNP/FEM debugging, multi-module planning_ -> use the primary reasoning model.

## 1. Repository Map

Keep strict separation of responsibilities across modules:

```text
walter-cad-assistant/
├── AGENTS.md                   # This file (single source of truth for AI contributors)
├── docs/
│   └── PLAN.md                 # Master engineering plan, acceptance criteria, E2E benchmarks
│   └── adr/                    # Architecture Decision Records (immutable decision log)
│       ├── README.md           # Auto-maintained ADR index table
│       ├── 0000-template.md    # Standard ADR template
│       └── NNNN-kebab-title.md # Numbered architectural decisions
├── walter_bridge/              # FreeCAD Addon / Workbench (in-process live RPC server)
│   ├── Init.py / InitGui.py    # FreeCAD workbench registration & status indicator
│   ├── server.py               # Background TCP/JSON-RPC server + thread-safe queue
│   ├── dispatcher.py           # Main-thread QTimer executor & atomic transaction wrapper
│   ├── observer.py             # DocumentObserver tracking state_revision & ConsoleObserver
│   ├── inspector.py            # Compact DAG serializer & Gui.Selection provenance resolver
│   ├── viewport.py             # Multi-view & cross-section snapshotter (restores camera!)
│   ├── modeling.py             # Native PartDesign / Sketcher / VarSet / Assembly primitives
│   ├── analysis.py             # BOPCheck, interference audit, native FEM & DFM highlighters
│   └── exporter.py             # STEP / 3MF / STL / DXF exports with round-trip verification
├── walter_mcp/                 # External thin MCP server proxying tool calls to walter_bridge
│   ├── server.py               # MCP tool definitions, Pydantic/JSON schemas, image streaming
│   └── client.py               # RPC client, timeout handling, reconnect logic
├── walter_tools/               # Evolving library of reusable Python reinforcement tools
│   ├── registry.json           # Machine-readable catalog with JSON Schemas & test status
│   ├── sdk.py                  # Version shims (FreeCAD 1.0+), safe helpers, AST gate
│   ├── loader.py               # Dynamic importer with importlib.reload() hot-reloading
│   ├── tools/                  # Categorized reusable tools (modeling/, analysis/, dfm/, export/)
│   └── tests/                  # Headless freecadcmd smoke tests per tool
├── skills/                     # Modular agent skills (Markdown)
│   ├── walter-live-workflow/   # Live DAG co-editing, revision checks, selection provenance
│   ├── walter-design-alignment/ # Pre-mutation engineering alignment and handoffs
│   ├── walter-native-modeling/ # Native PartDesign, DoF=0 sketches, VarSet, TNP rules
│   ├── walter-qa-review/       # Multi-view snapshots, BOPCheck, dimensional cross-checks
│   ├── walter-analysis-dfm/    # Native FEM (Gmsh/CalculiX), DFM rules, verified exports
│   └── walter-tool-evolution/  # "Search -> Execute -> Promote" workflow for walter_tools/
└── tests/                      # Unit, FreeCAD GUI integration, FEM benchmark, & E2E tests
```

## 2. Non-Negotiable Architectural Invariants

Violating any invariant below is considered a critical bug:

- **Zero-Restart Live Sync**: Every write operation must mutate the active FreeCAD document in memory, invoke `doc.recompute()`, and call `Gui.updateGui()` so changes appear immediately in the engineer's open viewport. Never require closing/reopening .FCStd files or restarting FreeCAD.

- **Qt Main-Thread Safety**: FreeCAD's GUI (Qt / Coin3D) is NOT thread-safe. Background network threads in `walter_bridge` must NEVER read or mutate FreeCAD documents, Coin3D scenes, or Qt widgets directly. Always marshal commands through a thread-safe queue. Queue drained by a `PySide.QtCore.QTimer` on the main GUI thread, returning results via `concurrent.futures.Future`.

- **Atomic Transactions & Native Undo**: Every mutating RPC call MUST be wrapped in:

  ```python
  doc.openTransaction(f"WALTER: {action_summary}")
  try:
      ...
      doc.recompute()  # verify no unexpected Error states
      doc.commitTransaction()
  except Exception:
      doc.abortTransaction()
      raise
  ```

  A single Ctrl+Z in FreeCAD must cleanly revert an entire AI turn.

- **Co-Editing & Optimistic Locking**: Assume the human engineer edits sketches, parameters, or features between AI turns. Maintain a monotonic `state_revision` via `DocumentObserver`. Write tools accept `expected_revision`; on mismatch, return a structured conflict error rather than silently overwriting human work.

- **Modal Dialog Protection**: Before executing any mutation, use the shared semantic guard while `FreeCAD.GuiUp` is true. Any `Gui.Control.activeDialog()` or active Sketcher editor blocks with `BUSY_IN_EDIT_MODE`; a passive `AssemblyGui::ViewProviderAssembly` edit without a Task Dialog does not. Never force-close a human's active dialog.

- **Native-First Modeling (No Dumb Solids)**: Primary design geometry MUST be built using native parametric workbenches (`PartDesign::Body`, `Sketcher::SketchObject`, `App::VarSet`, `Assembly`, `SheetMetal`). Do NOT use `Part.show(shape)` or raw build123d / CadQuery B-Rep dumps for primary design features.

- **Zero Legacy Contamination**: Do NOT import or reference build123d, CadQuery, Excalidraw, or external web CAD viewers anywhere in code or skills. FreeCAD's native viewport and kernel are the platform.## 3. Component Engineering Guidelines

### 3.1 walter_bridge/ (FreeCAD In-Process Addon)

**Target Environment**: Design primarily for FreeCAD 1.0+ (PySide6 / PySide2 compatibility via PySide import shim). Use `App::VarSet` as the default parameter container, with read/write fallback for legacy `Spreadsheet::Sheet` if already present in an existing user document.

**Structured Kernel Diagnostics**: OpenCASCADE failures are often opaque. Always attach a `ConsoleObserver` during execution and return structured JSON diagnostics containing:

- `error_code` (e.g., `BUSY_IN_EDIT_MODE`, `REVISION_MISMATCH`, `RECOMPUTE_FAILED`, `SKETCH_CONFLICT`, `TIMEOUT_EXCEEDED`, `NO_ACTIVE_DOCUMENT`)
- Failing objects (`Name`, `Label`, `State`, `getStatusString()`)
- Sketch solver state (DoF, redundant/conflicting constraint indices)
- Captured FreeCAD console warnings/errors

**Object Addressing**: Engineers frequently rename `Label` while FreeCAD preserves internal `Name`. Always expose both `Name` and `Label` in inspection outputs, and resolve mutations deterministically by `Name`.

**Camera & Viewport Hygiene**: In `viewport.py`, always snapshot and restore the user's exact camera pose, visibility overrides, and display mode inside a `try...finally` block so multi-view captures never disorient the engineer.

**Unsaved Documents**: Never assume `doc.FileName` is non-empty; every tool must work seamlessly on unsaved in-memory documents.

### 3.2 walter_mcp/ (Thin MCP Proxy)

Keep `walter_mcp` thin and stateless where possible. Do not duplicate CAD logic here.

- Every tool must have strict input/output JSON Schemas and clear, concise descriptions.
- Handle `walter_bridge` disconnects gracefully with clear remediation messages ("Start WalterBridge in FreeCAD").
- Enforce timeouts on RPC calls so hung booleans or Gmsh meshes never deadlock the AI client.

### 3.3 Native CAD & Parametric Hygiene Rules

When implementing `modeling.py`, `walter_tools/`, or CAD skills, enforce these engineering standards:

- **Sketches**: Every generated sketch must solve to DoF == 0 with zero redundant or conflicting constraints. Assign meaningful names to key constraints (`renameConstraint`) for stable expression references.

- **TNP (Topological Naming Problem) Avoidance**: Attach new sketches to Origin planes (`XY_Plane`, `XZ_Plane`, `YZ_Plane`) or parameterized `PartDesign::DatumPlane` objects offset via `VarSet` expressions. Avoid attaching sketches to generated `FaceN` unless explicitly required (and emit a warning when done).

- **Feature Ordering**: Keep dress-up features (Fillet, Chamfer, Draft) at the tail of `PartDesign::Body`. Guard against multi-solid splits inside a single Body (`len(body.Shape.Solids) != 1`).

- **Verified Manufacturing Exports**: Every STEP, 3MF, STL, and DXF export MUST undergo automated round-trip verification (re-import into a temporary hidden document and check bounding box, manifold integrity/volume, or 2D hole diameters within 0.01 mm). For DXF, explicitly project along the exact face normal at 1:1 scale—never rely on active camera perspective.

- **Native Analysis & DFM**: Prefer FreeCAD's native FEM workbench (Gmsh/Netgen + CalculiX for static stress & modal analysis) after checking external binary availability and running `Part.BOPCheck` pre-flight. When reporting DFM or collision issues, highlight offending `FaceN`/`EdgeN` sub-elements directly in the live FreeCAD viewport via `Gui.Selection.addSelection`.

### 3.4 walter_tools/ (Python Reinforcement & Self-Evolution)

Python is a force multiplier, not a replacement for native FreeCAD features.

- **Search-First Policy**: Before writing ad-hoc code via `execute_freecad_python`, query `walter_tools/registry.json` via `search_reusable_tools`.

- **Escape Hatch Telemetry**: `execute_freecad_python(code, reason, expected_revision)` requires a non-empty `reason` string and still runs inside an atomic `WALTER:` transaction.
- **No AI-Generated Read Code**: AI agents MUST use `query_document` and
  `query_sub_elements` for live model data, `query_mcp_audit` plus
  `get_mcp_result` for execution history, and `query_project_memory` for
  durable project context. They MUST
  NOT generate or run client-side Python, shell parsers, or scripts to read,
  filter, or summarize project data. `execute_freecad_python` is never a
  read-only inspection tool and is reserved for explicitly requested,
  engineer-supplied code.

- **Hot-Reloading**: `loader.py` must reload tool modules (`importlib.reload`) on invocation so newly created or edited tools take effect without restarting FreeCAD.

- **Promotion Gate**: A tool may only be marked `"test_status": "passing"` in `registry.json` if it:
  - Passes the AST static safety gate in `sdk.py` (no arbitrary shell execution, no file deletion outside workspace, no blocking loops).
  - Declares valid JSON Schema parameters, returns, and `min_freecad_version`.
  - Produces clean native parametric objects (not dumb shapes) inside the transaction wrapper.
  - Passes its automated headless `freecadcmd` test in `walter_tools/tests/`.

- **Deduplication**: Extend existing tools with optional parameters rather than creating near-duplicates.

### 3.5 skills/ (Agent Skill Suite)

Maintain strict boundaries between the 6 skills (`walter-design-alignment`, `walter-live-workflow`, `walter-native-modeling`, `walter-qa-review`, `walter-analysis-dfm`, `walter-tool-evolution`)—zero overlapping or contradictory rules.

Skills must instruct the runtime AI to inspect before editing, verify visually and geometrically (BOPCheck) after structural changes, and search `walter_tools/` before writing raw Python.

## 4. Testing & Verification Standards

Do not consider a task complete until relevant automated checks pass:

**Pure Python Unit Tests (no GUI required):**

```bash
pytest tests/unit/
```

Covers JSON-RPC framing, queue marshaling, optimistic locking (`state_revision`), `registry.json` schema validation, and the AST safety gate.

**Headless FreeCAD Tests (freecadcmd):**

```bash
freecadcmd -c "import pytest, sys; sys.exit(pytest.main(['tests/headless/', 'walter_tools/tests/']))"
```

Covers parametric feature creation, DoF == 0 enforcement, VarSet stress sweeps (±30% parameter permutations with zero recompute errors and valid BOPCheck), interference detection thresholds (> 0.05 mm³), DXF/STEP round-trip accuracy (< 0.005 mm), and the FEM Euler-Bernoulli cantilever beam benchmark (< 5% analytical error).

**Live GUI Integration Tests:**

Verify 50 consecutive rapid mutations without Qt crashes, `BUSY_IN_EDIT_MODE` blocking, single-step `Std_Undo` rollback, `get_selection()` provenance accuracy, camera restoration after `capture_viewport()`, and live hot-reload of `walter_tools/`.

## 5. Development Workflow & Code Hygiene

- **Verify FreeCAD APIs**: FreeCAD Python APIs vary across 0.21, 1.0, and 1.1. Never guess property names or method signatures—verify them against the installed `freecadcmd` environment or `sdk.py` shims.

- **Type Hints & Small Diffs**: Use strict Python 3.10+ type annotations, concise docstrings, and focused commits/PRs mapped to milestones in `docs/PLAN.md`.

- **Git-Friendly Snapshots**: Whenever adding .FCStd test fixtures or example models, commit a deterministic `.fcstd.snapshot.json` alongside them so changes remain reviewable in Git diffs.

- **No Silent Failures**: Never swallow OpenCASCADE, Qt, or solver exceptions with bare `except: pass`. Surface actionable diagnostics to both the AI and the engineer.

---

## 6. Architecture Decision Records (ADR)

All significant architectural, protocol, and CAD-workflow decisions in `walter-cad-assistant` MUST be tracked in `docs/adr/`.

### 6.1 When to Create a New ADR (Mandatory Triggers)

Create a new ADR **before or alongside** implementing any change that:

- Modifies the `walter_bridge` <-> `walter_mcp` RPC protocol, error schema, or threading/transaction model.
- Changes how FreeCAD objects, `VarSet` / `Spreadsheet` bindings, sketches, or TNP strategies are structured.
- Adds or changes external solver/workbench dependencies (`Gmsh`, `CalculiX`, `Assembly`, `SheetMetal`, FreeCAD version baseline).
- Alters the `walter_tools/` registry schema, hot-reloading mechanism, or AST security gate rules.
- Introduces a breaking change to any of the 5 skills in `skills/` or revises an invariant in Section 2.

_(Do NOT create ADRs for routine bug fixes, typo corrections, minor refactors, or individual CAD model edits.)_

### 6.2 Naming, Lifecycle & Strict Append-Only Immutability

- **Filename:** `docs/adr/NNNN-short-kebab-title.md` (zero-padded 4-digit monotonic number, e.g., `0006-unix-socket-transport.md`).
- **Strict Append-Only Rule (Hard Invariant):** Once an ADR file (`0001-*.md` and higher) is committed, **ZERO edits, deletions, or reformatting are permitted anywhere inside existing lines** — including the header, typos, formatting, or the `Status:` field.
- **Allowed Appends Only:** New information (status transitions such as `Accepted`, `Deprecated`, `Superseded by ADR-YYYY`, or clarifying addenda) MAY ONLY be appended strictly to the **very end (EOF)** of the file under a dated `## Append-Only Log` entry.
- **Superseding Workflow:**
  1. Create the new ADR (`docs/adr/YYYY-new-decision.md`) referencing `Supersedes: ADR-XXXX`.
  2. Append a timestamped entry at the bottom of `docs/adr/XXXX-old-decision.md` (without touching any prior lines).
  3. Update the current status column in `docs/adr/README.md` (the index table is mutable; ADR files are append-only).
- **Automated Enforcement:** CI and pre-commit hooks run `scripts/check_adr_append_only.py` to reject any commit that modifies or deletes existing lines in `docs/adr/[0-9][0-9][0-9][0-9]-*.md` (excluding `0000-template.md`).
