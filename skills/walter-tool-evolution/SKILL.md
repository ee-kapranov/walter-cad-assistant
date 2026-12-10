---
name: walter-tool-evolution
description: Search, reuse, and safely promote typed FreeCAD tools through the validated registry without ad-hoc AI-generated Python.
---

# Reusable tool evolution

1. Search `search_reusable_tools` for any custom or repeated engineering
   operation. Reuse an existing passing tool when its schema fits; prefer
   extending it over creating a near-duplicate. The AI must not generate
   Python for inspection or mutation. `execute_freecad_python` is reserved for
   engineer-supplied code that was reviewed and explicitly requested; use a
   typed reusable tool otherwise.
2. Treat registry metadata, JSON Schemas, `min_freecad_version`, and `test_status` as the source of truth. Never invoke a tool that is not reported as stable.
3. Call `run_reusable_tool` with the same live-document workflow as any other write: inspect first, resolve internal `Name` values, pass the latest `expected_revision`, and verify the recomputed document afterward.
4. Promote an engineer-supplied, generally useful script only when it has a
   typed functional entrypoint, creates native parametric FreeCAD objects,
   passes the AST safety gate, and has a headless `walter_tools/tests/` test.
5. A promoted tool may be marked `passing` only after its own FreeCAD test proves valid single-solid/BOP geometry or read-only behavior, zero orphan objects, and clean failure rollback.
6. Keep promoted tools local and self-contained. Never add shell execution, unrestricted file access, arbitrary dynamic execution, network calls, or GUI-thread blocking loops.
7. A promotion or registry-schema change must be reflected in tests and documentation. Invoke the accepted ADR boundary rather than redefining modeling, analysis, DFM, export, or live-workflow policy here.

This skill does not define geometry construction, live inspection, QA, FEM, DFM thresholds, or export verification.
