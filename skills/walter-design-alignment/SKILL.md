---
name: walter-design-alignment
description: Align ambiguous or multi-step FreeCAD work before mutation by grounding in the live DAG, asking targeted engineering questions, requiring a compact change-plan sign-off, and maintaining token-efficient handoffs.
---

# Design alignment

1. **Silent read-only grounding.** For every ambiguous or multi-step CAD
   request, call `inspect_document` before asking questions. Use
   `get_selection` for selection provenance and `search_reusable_tools` when
   the goal may require custom or repeated work. Never ask for facts that the
   live DAG or current selection already answers. Skip this gate only for a
   trivial one-step edit.
2. **Targeted engineering grill.** Ask at most 3-5 questions, each with a
   proposed default. Cover only unresolved decisions among manufacturing
   process (FDM, SheetMetal, or CNC), mechanical fits and fasteners, the
   intended `VarSet` controls, and TNP anchoring through Origin planes or
   parameterized DatumPlanes. Continue only when Engineer and W.A.L.T.E.R.
   share an explicit mental model.
3. **Compact plan and sign-off.** Present at most 12 lines naming the Body,
   `VarSet` intent, ordered feature sequence, and verification check. Stop for
   an explicit `Go` before calling any mutating MCP tool.
4. **Token efficiency and handoff.** Treat the live FreeCAD DAG as persistent
   memory. After a major milestone, multi-image `capture_viewport` run, or a
   goal switch (Modeling, DFM, FEM, or Export), suggest `/clear` with a
   three-line handoff note: `Doc + state_revision`, `Last milestone`, and
   `Next goal`. Suggest a fresh/lighter subagent for read-only visual QA, DFM
   scans, or reusable-tool search when delegation reduces context load.

This skill does not define live transaction mechanics, native feature
construction, QA evidence requirements, process-specific analysis, or tool
promotion.
