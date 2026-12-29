# AGENTS.md — W.A.L.T.E.R. (`walter-cad-assistant`)

**W.A.L.T.E.R.** (_Workbench Assistant for Live Topology, Engineering & Review_) is a live AI engineering partner that co-edits the **live FreeCAD document DAG in memory** (the single source of truth) with the human engineer — native parametric features, zero restarts, full native Undo/Redo.

> Detailed guidelines live in `docs/contributing/` and are read **on demand** (see §5). Keep this file small: it is re-sent on every agent turn.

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

### 0.3 Context Hygiene & Token Budget

- **Session budget:** at **30 turns** or **~120k context tokens**, stop, write `.walter_handoff.md` (goal, done, next steps, files touched, open risks) and continue in a fresh session. Also reset after an approved plan or a completed milestone.
- **Locate before read:** start from `docs/CODEMAP.md` and `grep -n`; read with line ranges of ≤150 lines. Never read a file >20 KB whole.
- **Batch per turn:** issue all independent reads/edits/checks in one turn; chain shell steps with `&&` / `;`.
- **Quiet commands:** `pytest -q --tb=line`, `git diff --stat` before full diffs, `| tail -n 40` for long output, `./scripts/verify_local.sh --summary`.
- **Delegate triage:** log parsing, grep audits and test-output triage go to a fast/cheap subagent that returns a 5–10 line summary. Independent QA/diff review goes to a fresh agent. Heavy architecture/TNP/FEM work stays on the primary model.
- **Status tools:** use `update_focus`/`update_steps` only for tasks with 3+ phases.
- **Measure:** `python3 scripts/token_report.py --days 7` or `--run-id <id>` (covers both `antigravity` and `antigravity-cli` brains; do not run ad-hoc shell `ls`/`wc` on `~/.gemini/.../brain/` — see `docs/contributing/token-efficiency.md`).

## 1. Repository Map (top level)

| Path | Role |
|---|---|
| `walter_bridge/` | FreeCAD in-process addon: RPC server, main-thread dispatcher, inspector, modeling, analysis, exporter |
| `walter_mcp/` | Thin stateless MCP proxy: tool schemas, RPC client, audit |
| `walter_tools/` | Reusable tool library (`registry.json`, `sdk.py`, `loader.py`, `tools/`, `tests/`) |
| `skills/` | Runtime agent skills and `skills/agents/` profiles |
| `knowledge/` | Engineering knowledge index |
| `docs/` | `PLAN.md`, `adr/`, `contributing/`, `CODEMAP.md` |
| `tests/` | `unit/`, `headless/`, `gui/` |
| `scripts/` | verification, ADR check, codemap, token report, release |

For symbols and line numbers, read `docs/CODEMAP.md` (regenerate it with `python3 scripts/gen_codemap.py`).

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

- **Zero Legacy Contamination**: Do NOT import or reference build123d, CadQuery, Excalidraw, or external web CAD viewers anywhere in code or skills. FreeCAD's native viewport and kernel are the platform.

## 3. Verification (must pass before a task is done)

```bash
uv run pytest tests/unit/ -q --tb=line
./scripts/verify_local.sh --summary   # full local gate: ruff, ADR check, headless + GUI smoke
```

Details: `docs/contributing/testing.md`.

## 4. ADR Rules (summary)

- Create `docs/adr/NNNN-kebab-title.md` before or alongside changes to: the RPC protocol, error schema, threading or transactions; object/VarSet/TNP structure; external solvers or the FreeCAD baseline; the `walter_tools` registry, hot-reload or AST gate; breaking skill changes; or §2 invariants. Not for routine fixes.
- **Strict append-only:** never edit committed ADR lines. Append status changes under `## Append-Only Log` at EOF. Supersede via a new ADR and update `docs/adr/README.md`. Enforced by `scripts/check_adr_append_only.py`.

Full procedure: `docs/contributing/adr.md`.

## 5. On-Demand Guides (read only when relevant)

| Read when you touch… | Guide |
|---|---|
| `walter_bridge/`, `walter_mcp/`, CAD modeling rules, `walter_tools/`, `skills/` | `docs/contributing/component-guidelines.md` |
| Tests or verification | `docs/contributing/testing.md` |
| Code style, FreeCAD API versions, fixtures | `docs/contributing/workflow.md` |
| Creating or superseding ADRs | `docs/contributing/adr.md` |
| Token usage and budgets | `docs/contributing/token-efficiency.md` |
