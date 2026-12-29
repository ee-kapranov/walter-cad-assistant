# Development Workflow & Code Hygiene

Moved verbatim from `AGENTS.md` (§5). Read this file when checking code style, FreeCAD API compatibility, or test fixtures.

- **Verify FreeCAD APIs**: FreeCAD Python APIs vary across 0.21, 1.0, and 1.1. Never guess property names or method signatures—verify them against the installed `freecadcmd` environment or `sdk.py` shims.

- **Type Hints & Small Diffs**: Use strict Python 3.10+ type annotations, concise docstrings, and focused commits/PRs mapped to milestones in `docs/PLAN.md`.

- **Git-Friendly Snapshots**: Whenever adding .FCStd test fixtures or example models, commit a deterministic `.fcstd.snapshot.json` alongside them so changes remain reviewable in Git diffs.

- **No Silent Failures**: Never swallow OpenCASCADE, Qt, or solver exceptions with bare `except: pass`. Surface actionable diagnostics to both the AI and the engineer.
