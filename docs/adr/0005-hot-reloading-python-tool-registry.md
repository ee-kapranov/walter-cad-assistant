# ADR-0005: Self-Evolving `walter_tools/` Registry with Hot-Reload & AST Gate

- **Status:** Accepted
- **Date:** 2026-12-02
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_tools`, `walter_mcp`, `skills`

## Context

While native FreeCAD workbenches handle core modeling, real engineering work repeatedly requires higher-level mechanical patterns and custom diagnostics (e.g., ISO heat-set insert bosses, countersunk bolt circles, enclosure lip-and-groove joints, wall-thickness analyzers). Relying purely on ad-hoc Python snippets each session causes duplicated effort, inconsistent parametric hygiene, and security risks. Conversely, hardcoding every helper into `walter_bridge` slows iteration and forces FreeCAD restarts whenever a new utility is added.

## Decision

Establish `walter_tools/` as a versioned, hot-reloading local library of reusable Python reinforcement tools governed by a strict **"Search -> Execute -> Promote"** lifecycle:

1. **Structured Registry (`walter_tools/registry.json`):** Maintain a machine-readable catalog recording `id`, `version`, `category` (`modeling`, `analysis`, `dfm`, `export`, `inspection`), `description`, `tags`, `min_freecad_version`, JSON Schema `parameters`/`returns`, `native_objects_created`, `usage_count`, and `test_status`.
2. **Search-First Policy & Controlled Escape Hatch:** Expose `search_reusable_tools(query, category)` and `run_reusable_tool(tool_id, params)` over MCP. Before writing raw Python via `execute_freecad_python(code, reason, expected_revision)`, the AI must query the registry. The escape hatch requires a non-empty `reason` (logged to surface promotion candidates) and still runs inside an atomic `WALTER:` transaction.
3. **Zero-Restart Hot-Reloading (`loader.py`):** Invalidate/reload tool modules via `importlib.reload()` before invocation so tools newly created or edited on disk execute immediately inside the running FreeCAD session without restarting.
4. **Promotion & Safety Gate (`sdk.py`):** A tool can only be promoted to `"test_status": "passing"` after passing:
   - **AST Static Security Gate:** Blocks unauthorized shell execution (`subprocess`, `os.system`), destructive filesystem ops outside the project workspace, `eval`/`exec`, and GUI-blocking infinite loops.
   - **Parametric Compliance:** Creates clean native FreeCAD features inside the bridge's transaction wrapper (no dumb solids).
   - **Automated Headless Verification:** Includes a passing `freecadcmd` pytest smoke test in `walter_tools/tests/` verifying zero orphan objects and valid `BOPCheck`.
5. **Deduplication:** Prefer extending an existing registered tool with optional parameters over creating near-duplicate scripts.

## Alternatives Considered

- **Unrestricted Ad-Hoc Python Execution Only:** Rejected because knowledge is lost between sessions, bugs recur, and safety/parametric consistency cannot be enforced.
- **Monolithic Core Addon (`walter_bridge` only):** Rejected because adding or tweaking specialized engineering macros would bloat the core bridge and require restarting FreeCAD.
- **External PyPI Package Ecosystem:** Rejected as premature overhead for rapid, local, project-specific engineering tool evolution.

## Consequences

- **Positive:** Turns one-off AI scripts into a compounding, tested engineering library; zero-restart tool development; measurable reduction in raw `execute_freecad_python` calls over time; guarded execution safety.
- **Negative / Trade-offs:** Module hot-reloading in Python can retain stale references if tools store mutable global state; registry requires occasional curation to prevent tool sprawl.
- **Mitigations:** Enforce stateless functional tool entrypoints in `sdk.py`; reload tool submodules cleanly; require `search_reusable_tools` before any promotion and track `usage_count` to prune unused tools.

## Verification & Acceptance Checks

- Hot-reload test: invoke tool returning `"1.0"`, modify file on disk to return `"1.1"`, invoke `run_reusable_tool` without restarting FreeCAD — assert `"1.1"`.
- AST gate test: attempt to register tools containing `os.remove(...)`, `subprocess.Popen(...)`, or `eval(...)` — assert rejection with policy violation code.
- Headless tool suite: `freecadcmd -c "import pytest, sys; sys.exit(pytest.main(['walter_tools/tests/']))"` passes 100% with valid `BOPCheck`.
- `E2E-4: Tool Discovery & Promotion` (Session 1 creates & promotes a snap-fit clip tool; Session 2 discovers and reuses it without rewriting raw Python).

## Append-Only Log

- **2026-12-10 — Extended by ADR-0036:** Promotion verification now additionally rejects dunder-name traversal and installs an audit-event guard in the isolated verifier process. Stable tool execution remains hash-bound and native.
