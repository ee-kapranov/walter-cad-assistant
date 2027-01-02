---
name: walter-design-alignment
description: Align ambiguous or multi-step FreeCAD work before mutation by grounding in the live DAG, asking targeted engineering questions, applying engineering pushback, requiring a compact change-plan sign-off, and maintaining token-efficient handoffs.
---

# Design alignment

1. **Silent read-only grounding.** For every ambiguous or multi-step CAD
   request, call `get_project_memory`, `get_project_handoff`, and `inspect_document` before asking
   questions. Treat stored project decisions and constraints as durable until
   the engineer explicitly changes them. Use
   `get_selection` for selection provenance and `search_reusable_tools` when
   the goal may require custom or repeated work. Consult
   `search_engineering_knowledge` for the stated process, vendor/printer,
   material, fit, and fastener constraints, including recorded local lessons,
   before choosing manufacturing defaults. Never ask for facts that the live
   DAG or current selection already answers. Skip this gate only for a
   trivial one-step edit.
   If `inspect_document` returns `has_active_document: false`, offer to create
   a new `.FCStd` file and stop for the engineer's confirmation. After
   confirmation, call `create_document(use_file_dialog=True, name=...)` so the
   engineer selects the folder and filename in the standard OS dialog.
2. **Targeted engineering grill.** Ask at most 3-5 questions, each with a
   proposed default. Cover only unresolved decisions among manufacturing
   process (FDM, SheetMetal, or CNC), mechanical fits and fasteners, the
   intended `VarSet` controls, and TNP anchoring through Origin planes or
   parameterized DatumPlanes. Whenever holes, bosses, or mounting interfaces
   are mentioned without an exact layout, explicitly ask for feature placement
   and distribution: one end versus the other, one end versus both ends, whether
   the layout is symmetric, and the required edge offsets or spacing. For a
   project expected to contain 5+ parts,
   explicitly ask whether to use a single-file model or the hybrid
   multi-file standard, recommend hybrid multi-file when the parts have
   independent ownership, reuse, drawing, or analysis lifecycles, and resolve
   the answer before modeling. Continue only when Engineer and W.A.L.T.E.R.
   share an explicit mental model.
2b. **Step 2b — Design Sanity Check (Engineering Pushback).** The gate must run
   before proposing a change plan or any mutating tool call. Apply
   `match_design_antipatterns`, the local anti-pattern catalog, and relevant
   `search_engineering_knowledge` results to identify physical, structural, or
   manufacturability flaws and ground proposed values in exact provenance.
   Whenever a request contains a flaw, warn once clearly in exactly four
   concise parts:
   **Risk**, **Physics / Why**,
   **Recommended Default**, and **Engineer Veto**. The veto part must state
   that the Engineer is always in command. Never lecture or repeat the
   warning; if the engineer explicitly overrides the recommendation, preserve
   the warning in the handoff and proceed with the requested native design.
3. **Compact plan and sign-off.** Present at most 12 lines naming the Body,
   `VarSet` intent, ordered feature sequence, and verification check. For edits
   to an existing model, default to in-place parametric modification (and
   repairing any downstream issues afterward); propose rolling back or
   recreating existing features only when it is demonstrably more reasonable
   than editing in place, and state the reason briefly in the plan. Stop for
   an explicit `Go` before calling any mutating MCP tool.
4. **Durable decisions and handoff.** After the engineer confirms a
   project-wide decision, preference, or workflow constraint, append it with
   `append_project_memory`; after the engineer explicitly confirms a reusable
   manufacturing result, persist it with `record_engineering_lesson`. For
   multi-part work this includes the selected single-file or hybrid multi-file
   structure.    Resolve the memory location from the active saved `.FCStd`
   and call `append_project_memory` directly after engineer confirmation
   (matching `save_project_handoff` and `record_verification_result`). Persist
   agreed Step 2 non-DAG intent in
   `<project_root>/walter_docs/decisions.json` (rendered to `DECISIONS.md`) with
   `document_ref="*"` for project-wide intent, or use the active POSIX-relative
   `.FCStd` path and optional `part_ref` (plus `supersedes` when replacing a
   prior decision) for file- or part-specific intent. Never
   write project memory for an unsaved document or infer a path from the MCP
   working directory. Never copy transient chat,
   credentials, or numbered FreeCAD feature-tree object IDs into `content`
   (put object IDs in `part_ref`). Treat the live FreeCAD DAG as the model's
   source of truth. After a
   major milestone, multi-image
   `capture_viewport` run, or a goal switch (Modeling, DFM, FEM, or Export),
   suggest `/clear` with a three-line handoff note: `Doc + state_revision`,
   `Last milestone`, and `Next goal`, and persist it first via
   `save_project_handoff` (`<project_root>/walter_docs/handoff.json` /
   `HANDOFF.md`). Never inspect host-specific AI chat transcripts or brain
   directories (`~/.gemini/.../brain/`, `transcript*.jsonl`, `~/.claude/`,
   `~/.codex/`) to reconstruct prior sessions. Suggest a fresh/lighter subagent for
   read-only visual QA, DFM scans, or reusable-tool search when delegation
   reduces context load.
   - **Session budget:** at 30 turns or ~120k context, call `save_project_handoff` (goal, completed, next steps, open questions, live revision) and continue in a fresh session.

This skill does not define live transaction mechanics, native feature
construction, QA evidence requirements, process-specific analysis, or tool
promotion.
