# ADR-0052: Compact Toolsets and Sketch Circuit Breaker

- **Status:** Accepted
- **Date:** 2026-12-16
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs`

## Context

Local and compact language models incur disproportionate context cost from
the full MCP tool registry. The general modeling profile also mixes native
PartDesign and Sketcher tools with Assembly, SheetMetal, and Fasteners
workbench operations. At the same time, repeated attempts to repair a
non-solving Sketcher profile can create an unbounded retry loop without
relaxing the required `DoF == 0` standard.

## Decision

- Keep the 70 registered MCP tools in one classification graph. `resolve_toolsets("all")`
  must exactly equal the registered MCP tool set, with no orphaned tools.
- Add a 16-tool `local` profile for LM Studio and compact sessions. It contains
  bridge and activity control, read-only model inspection, and the minimum
  Body/VarSet/Sketch/Pad/Pocket mutation set required for focused native edits.
- Split modeling into disjoint `partdesign` (22), `assembly` (3),
  `sheetmetal` (3), and `fasteners` (2) profiles. Retain the existing
  `modeling` name as their 30-tool backward-compatible union.
- Configure `walter-mcp configure lmstudio` with `--toolsets local` by default.
  Existing explicit `--toolsets` values and the `modeling` profile remain
  valid and unchanged.
- Diagnose sketch failures with exact solver DoF, conflicting constraints,
  redundant constraints, and a deterministic consecutive-failure count keyed
  by document name and sketch name.
- Track a successful solve or new sketch as a reset boundary. On the second
  consecutive invalid solve, return `SKETCH_CONFLICT` with
  `circuit_breaker_tripped: true` and
  `recommended_action: "handoff_to_engineer_or_simplify"`.
- Preserve strict `DoF == 0` as the only successful sketch outcome. The
  breaker stops retries; it never accepts an under-constrained sketch.

## Alternatives Considered

- **Keep one broad modeling profile:** Rejected because compact clients still
  receive specialized Assembly, SheetMetal, and Fasteners schemas.
- **Reduce only the tool descriptions:** Rejected because registered schemas
  still consume local-model context and each selected tool remains callable.
- **Allow one under-constrained retry outcome:** Rejected because it weakens
  native parametric correctness and makes later operations unreliable.
- **Trip on the first failure:** Rejected because one corrected constraint pass
  is normal during constrained Sketcher work; two deterministic consecutive
  failures provide the requested stop boundary.

## Consequences

- **Positive:** LM Studio receives a 16-tool profile by default; specialized
  workbenches can be selected explicitly; repeated Sketcher failures become a
  deterministic engineer handoff.
- **Negative / Trade-offs:** Clients selecting `local` do not receive export,
  specialized workbench, audit, or utility operations and must add profiles
  when needed. The failure counter is process-local and intentionally survives
  an aborted transaction.
- **Mitigations:** Exact membership tests verify counts and orphan coverage,
  while success and new-sketch resets keep failure history bounded to the
  current attempt. Skill guidance requires an immediate engineer handoff when
  the breaker trips.

## Verification & Acceptance Checks

- `pytest tests/unit/test_next_gen.py tests/unit/test_lmstudio.py tests/unit/test_modeling_circuit_breaker.py tests/unit/test_skill_isolation.py`
- `ruff check walter_bridge walter_mcp walter_tools tests scripts`
- `python scripts/check_adr_append_only.py`
- `./scripts/verify_local.sh`
