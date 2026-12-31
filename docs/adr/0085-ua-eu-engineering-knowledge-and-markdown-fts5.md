# ADR-0085: UA/EU Engineering Knowledge Expansion and Markdown FTS5 Indexing

- **Status:** Accepted
- **Date:** 2026-12-31
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0053](0053-engineering-pushback-and-antipattern-catalog.md), [ADR-0056](0056-local-engineering-knowledge-fts5-rag.md), [ADR-0071](0071-native-antigravity-custom-agents-and-domain-profiles.md)
- **Affected Modules:** `knowledge`, `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs`

## Context

The offline engineering knowledge base and fabrication vendor DFM profiles needed
two changes requested by the engineer:

1. Remove Chinese fabrication hub profiles (`pcbway`, `jlcpcb`) and replace them
   with Ukrainian and European baselines (`ua_workshop`, `xometry_eu`,
   `laserhub_eu`) aligned with DSTU / ISO / DIN / EN standards, while keeping
   `sendcutsend` (US).
2. Expand the knowledge schema and catalog beyond the initial 13 manufacturing
   profiles and 17 anti-patterns so `search_engineering_knowledge` covers
   additional processes (`sla`, `mjf`, `injection_molding`, `finishing`), new
   categories (`materials`, `tolerances_fits`, `overhangs_bridging`,
   `draft_molding`, `coating_finishing`), and bundled Markdown reference docs
   and domain profiles (`knowledge/*.md`, `knowledge/domains/*.md`).

## Decision

1. **Vendor DFM profile replacement (`walter_bridge/dfm_profiles/`):**
   - Remove `pcbway.json` and `jlcpcb.json`.
   - Add `xometry_eu.json`, `laserhub_eu.json`, and `ua_workshop.json` using
     the existing declarative profile schema consumed by
     `_vendor_profile_violations`.
   - Update `PROFILES` in `walter_bridge/dfm_profiles/__init__.py` and the
     `vendor_profile` literal in `walter_mcp/tools/analysis.py` to
     `("sendcutsend", "xometry_eu", "laserhub_eu", "ua_workshop")`.
   - Remove `jlcpcb-*` entries from `knowledge/manufacturing_profiles.json`.
   - Ensure `pyproject.toml` packages `dfm_profiles/*.json` and
     `knowledge/*.md`.

2. **Knowledge schema expansion (`knowledge/index.py`, `knowledge/anti_patterns.py`, `walter_mcp/tools/memory_audit.py`):**
   - Synchronize `PROCESSES` to:
     `{"fdm", "cnc", "sheetmetal", "sla", "mjf", "injection_molding", "finishing", "general"}`.
     (`"laser"` remains intentionally rejected to preserve existing validation
     contracts.)
   - Synchronize `CATEGORIES` to:
     `{"clearance", "fasteners", "wall_thickness", "bend_rules", "surface", "materials", "tolerances_fits", "overhangs_bridging", "draft_molding", "coating_finishing"}`.
   - Extend `_PROCESS_ALIASES` in `knowledge/anti_patterns.py` for SLA/MSLA,
     MJF/SLS, injection molding, and finishing/coatings.
   - Keep MCP tool count unchanged (**76** core tools, **16** `local` tools).

3. **Bundled Markdown FTS5 indexing (`knowledge/index.py`):**
   - Add optional `knowledge_docs_dir` to `EngineeringKnowledgeIndex.__init__`
     (defaulting to `knowledge/`).
   - Index regular, non-symlink `*.md` files (`<= 2 MiB`) in `knowledge/` as
     `kind="reference_doc"` and in `knowledge/domains/` as
     `kind="domain_profile"`, extracting `# ` heading titles and inferring
     process from filename prefixes.
   - Assign SQL ranking priority tier `4` to `reference_doc`, `domain_profile`,
     and `project_doc` so structured JSON entries (`anti_pattern`,
     `manufacturing_profile`, `lesson`, tier `3`) and project records (tiers
     `0–2`) always rank above prose Markdown docs on overlapping queries.

4. **Catalog and domain enrichment:**
   - Populate `knowledge/manufacturing_profiles.json` with 38 new UA/EU/ISO/DIN/EN
     profiles (49 total) covering FDM M2–M10/nozzles/heat-sets/DIN 934 nut traps,
     CNC ISO 273/DIN 912/ISO 286 fits/plastics/vendors, SheetMetal alloys & PEM
     nuts, SLA/MJF/injection molding/finishing allowances, and FEM-ready metals
     and polymers.
   - Append 29 new bilingual (EN + UK) anti-patterns to
     `knowledge/anti_patterns.json` (46 total) while preserving all 17 existing
     entries verbatim.
   - Enrich the 5 existing domain profiles with compact metric tables, add
     `enclosures_electronics.md`, `mechanisms_gears.md`, and `tooling_jigs.md`
     (8 total, registered in `skills/agents/walter.md`), and add 3 reference
     cards (`freecad_tnp_modeling_patterns.md`, `dfm_finishing_coatings.md`,
     `fem_setup_and_sanity_checks.md`).

## Alternatives Considered

- **Keep `pcbway` and `jlcpcb` as deprecated profiles:** Rejected per explicit
  engineer policy to remove Chinese fabrication hubs completely.
- **Create separate MCP tools for materials or domain lookup:** Rejected to
  preserve the 76-tool MCP budget; extending the existing FTS5 index via
  `search_engineering_knowledge` covers both structured records and Markdown
  references with exact provenance.
- **Rank Markdown docs at the same priority as JSON profiles:** Rejected because
  longer prose docs could outrank concise numeric profiles and anti-patterns on
  shared keywords.

## Consequences

- **Positive:** Complete offline UA/EU/ISO/DIN/EN engineering knowledge coverage
  searchable through a single provenance-bearing FTS5 tool with zero Chinese
  fabrication hubs.
- **Negative / Trade-offs:** Calls passing legacy `vendor_profile="pcbway"` or
  `vendor_profile="jlcpcb"` now return `INVALID_REQUEST` with supported
  profiles listed in `data.supported_profiles`.
- **Mitigations:** Unit tests explicitly verify both the new UA/EU vendor set
  and the rejection of removed vendor names.

## Verification & Acceptance Checks

- `uv run pytest tests/unit/ -q --tb=line`
- `uv run ruff check walter_bridge walter_mcp walter_tools knowledge tests scripts`
- `python3 scripts/check_adr_append_only.py`
- `./scripts/verify_local.sh --summary`
- `grep -rni "pcbway\|jlcpcb" walter_bridge/ walter_mcp/ knowledge/ tests/` returns no matches.
