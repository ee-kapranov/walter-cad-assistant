# Component Engineering Guidelines

Moved verbatim from `AGENTS.md` (§1 full tree and §3). Read this file when touching `walter_bridge/`, `walter_mcp/`, CAD modeling rules, `walter_tools/`, or `skills/`.

## Repository Map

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

## Component Engineering Guidelines

### walter_bridge/ (FreeCAD In-Process Addon)

**Target Environment**: Design primarily for FreeCAD 1.0+ (PySide6 / PySide2 compatibility via PySide import shim). Use `App::VarSet` as the default parameter container, with read/write fallback for legacy `Spreadsheet::Sheet` if already present in an existing user document.

**Structured Kernel Diagnostics**: OpenCASCADE failures are often opaque. Always attach a `ConsoleObserver` during execution and return structured JSON diagnostics containing:

- `error_code` (e.g., `BUSY_IN_EDIT_MODE`, `REVISION_MISMATCH`, `RECOMPUTE_FAILED`, `SKETCH_CONFLICT`, `TIMEOUT_EXCEEDED`, `NO_ACTIVE_DOCUMENT`)
- Failing objects (`Name`, `Label`, `State`, `getStatusString()`)
- Sketch solver state (DoF, redundant/conflicting constraint indices)
- Captured FreeCAD console warnings/errors

**Object Addressing**: Engineers frequently rename `Label` while FreeCAD preserves internal `Name`. Always expose both `Name` and `Label` in inspection outputs, and resolve mutations deterministically by `Name`.

**Camera & Viewport Hygiene**: In `viewport.py`, always snapshot and restore the user's exact camera pose, visibility overrides, and display mode inside a `try...finally` block so multi-view captures never disorient the engineer.

**Unsaved Documents**: Never assume `doc.FileName` is non-empty; every tool must work seamlessly on unsaved in-memory documents.

### walter_mcp/ (Thin MCP Proxy)

Keep `walter_mcp` thin and stateless where possible. Do not duplicate CAD logic here.

- Every tool must have strict input/output JSON Schemas and clear, concise descriptions.
- Handle `walter_bridge` disconnects gracefully with clear remediation messages ("Start WalterBridge in FreeCAD").
- Enforce timeouts on RPC calls so hung booleans or Gmsh meshes never deadlock the AI client.

### Native CAD & Parametric Hygiene Rules

When implementing `modeling.py`, `walter_tools/`, or CAD skills, enforce these engineering standards:

- **Sketches**: Every generated sketch must solve to DoF == 0 with zero redundant or conflicting constraints. Assign meaningful names to key constraints (`renameConstraint`) for stable expression references.

- **TNP (Topological Naming Problem) Avoidance**: Attach new sketches to Origin planes (`XY_Plane`, `XZ_Plane`, `YZ_Plane`) or parameterized `PartDesign::DatumPlane` objects offset via `VarSet` expressions. Avoid attaching sketches to generated `FaceN` unless explicitly required (and emit a warning when done).

- **Feature Ordering**: Keep dress-up features (Fillet, Chamfer, Draft) at the tail of `PartDesign::Body`. Guard against multi-solid splits inside a single Body (`len(body.Shape.Solids) != 1`).

- **Verified Manufacturing Exports**: Every STEP, 3MF, STL, and DXF export MUST undergo automated round-trip verification (re-import into a temporary hidden document and check bounding box, manifold integrity/volume, or 2D hole diameters within 0.01 mm). For DXF, explicitly project along the exact face normal at 1:1 scale—never rely on active camera perspective.

- **Native Analysis & DFM**: Prefer FreeCAD's native FEM workbench (Gmsh/Netgen + CalculiX for static stress & modal analysis) after checking external binary availability and running `Part.BOPCheck` pre-flight. When reporting DFM or collision issues, highlight offending `FaceN`/`EdgeN` sub-elements directly in the live FreeCAD viewport via `Gui.Selection.addSelection`.

### walter_tools/ (Python Reinforcement & Self-Evolution)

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

### skills/ (Agent Skill Suite)

Maintain strict boundaries between the 6 skills (`walter-design-alignment`, `walter-live-workflow`, `walter-native-modeling`, `walter-qa-review`, `walter-analysis-dfm`, `walter-tool-evolution`)—zero overlapping or contradictory rules.

Skills must instruct the runtime AI to inspect before editing, verify visually and geometrically (BOPCheck) after structural changes, and search `walter_tools/` before writing raw Python.
