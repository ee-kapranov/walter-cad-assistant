# Changelog

## [1.0.0] - 2027-01-02

### Added
- feat(bridge,mcp,skills): add brep_local_clearance and visual-triggers-math QA contract (ADR-0087) (f8fdfde)
- feat(cli,docs): harden walter update/doctor and sync v0.6.0 release docs (PR-3.3) (b47ba1c)
- feat(evals): add local CAD benchmark harness BM-01..BM-08 (PR-3.2) (9d41c1d)
- feat(mcp): add opt-in verified trajectory JSONL exporter (PR-3.1) (b3591c5)
- feat(bridge,mcp,skills): add QA viewport presets and offline fallback (PR-2.3) (2f17445)
- feat(tools,bridge,mcp): add assembly_skeleton_audit and fit-band clearance matrix (PR-2.2) (62d37c5)
- feat(bridge,mcp): add safe assembly component replacement with joint rollback (ADR-0084) (f4f99ce)
- feat(knowledge,mcp,skills): add FTS5 golden recipes, slice QA card indexing, and kind filter (PR-1.4) (6e173a7)
- feat(tools): add parametric_helix_thread FDM thread tool (PR-1.3) (596939d)
- feat(tools): add parametric fdm_insert_boss and captive_nut_pocket tools (PR-1.2) (feee477)
- feat(bridge,mcp): extend spatial coordinate frames, trimmed normals, and distance queries (ADR-0083) (bfe07ee)
- feat(bridge,mcp): add native conical countersink, through_all, and reversed to add_countersunk_hole_pattern (ADR-0082) (abd6ddb)
- feat(bridge,mcp): extend add_pattern with mirror, multi-originals, reversed, expressions, and MultiTransform (ADR-0082) (7f3928d)
- feat(tools,bridge,mcp): stabilize stl_slice_inspector with ADR-0081, streaming 3MF limits, and opt-in verification logging (51c2eba)
- feat(tools): add token-first stl_slice_inspector for STL/3MF FDM slice QA (c19978a)

### Fixed
- fix(mcp): streamline decision log recording and expose in role toolsets (ADR-0085) (c475a39)

### Documentation
- docs(skills): prefer in-place parametric edits over recreating features (08d700c)
- docs(knowledge): add flat 2.5D single-sketch and cross-session TNP anti-pattern (9ece01c)

### Other
- Merge pull request #34 from ee-kapranov/feat/brep-local-clearance-qa-contract (9555782)
- Merge pull request #33 from ee-kapranov/feat/update-doctor-release-docs-pr-3-3 (e56ddfa)
- Merge pull request #32 from ee-kapranov/feat/local-cad-benchmark-pr-3-2 (7baf009)
- Merge pull request #31 from ee-kapranov/feat/verified-trajectory-logging-pr-3-1 (243614f)
- Merge pull request #30 from ee-kapranov/feat/isolated-visual-qa-pr-2-3 (b8df0ad)
- Merge pull request #29 from ee-kapranov/feat/assembly-skeleton-audit-pr-2-2 (e07e606)
- Merge pull request #28 from ee-kapranov/feat/prefer-in-place-edits (fba0e20)
- Merge pull request #27 from ee-kapranov/fix/decisions-log-recording (350530f)
- Merge pull request #26 from ee-kapranov/feat/safe-assembly-component-replacement-pr-2-1 (fba57fe)
- Merge pull request #25 from ee-kapranov/feat/golden-recipes-fts5-pr-1-4 (4a5babd)
- Merge pull request #24 from ee-kapranov/feat/parametric-helix-thread-pr-1-3 (7a94a76)
- Merge pull request #23 from ee-kapranov/feat/fdm-insert-and-captive-nut-pr-1-2 (1c71a87)
- Merge pull request #22 from ee-kapranov/feat/spatial-sensors-pr-1-1 (373d26f)
- Merge pull request #21 from ee-kapranov/feat/countersunk-hole-pattern (cfb745a)
- Merge pull request #20 from ee-kapranov/feat/pattern-mirror-multitransform (872e555)
- Merge pull request #19 from ee-kapranov/feat/stl-slice-inspector-adr-0081 (5da5fb3)
- Merge pull request #18 from ee-kapranov/feat/stl-3mf-slice-inspector (a26f923)
- Merge pull request #17 from ee-kapranov/knowledge/flat-25d-single-sketch-antipattern (705cfa8)

## [0.5.0] - 2026-12-30

### Added
- feat(bridge,mcp): detect, guard, and promote FreeCAD PartialDocs in place (ADR-0080) (3df71e5)
- feat(bridge,mcp): batch compact queries, minify read outputs, and attach write shape summaries (ADR-0079) (2a976fd)
- feat(bridge,mcp): support cross-document links and references (ADR-0078) (4dd5c33)
- feat(mcp,skills): add project-local cross-agent handoff in walter_docs and forbid host transcript reads (ADR-0077) (bcb7cb1)

### Fixed
- fix(scripts): support antigravity-cli brain dir and transcript fallback in token_report (a6453e2)

## [0.4.0] - 2026-12-29

### Added
- feat(mcp,bridge): default compact queries, delta inspect_document, grouped DFM audit (ADR-0076) (ae8fe27)

### Changed
- refactor(mcp,bridge): split server, dispatcher, and inspector monoliths into focused modules (ce202a2)

## [0.3.0] - 2026-12-29

### Added
- feat(mcp,skills): route all image workflows via O.S.C.A.R. and add zero-image viewport staging (ADR-0075) (6b6b30d)
- feat(mcp,slicer): compact queries, query_mcp_result, OrcaSlicer 2.x slicing (ADR-0074) (6ddf3b9)
- feat(project-docs,mcp): add per-project decision log and verification results in walter_docs (ADR-0073) (0657842)
- feat(modeling,mcp): add native PartDesign loft and reusable tool timeout alignment (ADR-0072) (1d61d74)

### Documentation
- docs(agents): token-efficiency protocol, slim AGENTS.md, codemap, verify --summary, token_report (050b222)

### Other
- Merge branch 'feat/oscar-universal-images' into release/v0.3.0 (3120cdf)
- Merge branch 'agents/token-efficiency' into release/v0.3.0 (b43efb8)
- Merge branch 'feat/compact-queries-and-orcaslicer-2x' into release/v0.3.0 (1e1c796)
- Merge branch 'feat/add-loft-and-reusable-tool-timeout' into release/v0.3.0 (c69a356)
- Merge pull request #9 from ee-kapranov/feat/project-decisions-and-verification-logs (acf9781)

## [0.2.1] - 2026-12-19

### Fixed

- Deterministically scaffold one `walter_docs` project-memory store for saved FreeCAD documents.
- Hide consumed native sketches after Pad, Pocket, Revolution, countersunk-hole, and SheetMetal base-wall creation while preserving undo.

## [0.2.0] - 2026-12-10

### Added
- feat(skills): standardize multi-file CAD projects (337fc9f)
- feat(memory): add project-local engineering memory (171f377)
- feat(installer): add cross-platform bundle support (dbc8cf0)
- feat(site): add GitHub Pages landing site and repo sync script (3e2ed5a)
- feat(mcp,bridge): add audit trail, tree cleanup, and document lifecycle RPCs (a1eee8c)
- feat(launch): harden native FreeCAD workflow (52a58d2)
- feat(dfm): audit CNC stock allowance (8baa423)
- feat(dfm): support tapered CNC envelopes (0a04883)
- feat(dfm): audit oriented CNC lateral sweeps (095a68a)
- feat(dfm): audit oriented CNC tool access (29df52e)
- feat(dfm): audit lateral CNC toolpaths (075c3aa)
- feat(dfm): screen CNC fixture tool envelopes (2565780)
- feat(dfm): audit CNC Z-axis tool reach (6f72b26)
- feat(dfm): audit CNC internal corner radii (8669f19)
- feat(dfm): audit native SheetMetal rules (6f4ffa2)
- feat(sheetmetal): add native modeling workflow (3ba11f2)
- feat(modeling): insert features before dressups (840a794)
- feat(skills): add Phase 5 routing contract (d4d3306)
- feat(viewport): add cross-section capture (ad9341e)
- feat(tools): complete snap-fit promotion e2e (d94b8c4)
- feat(e2e): add structural reinforcement benchmark (69c8536)
- feat(tools): complete reusable tool promotion (b681c8c)
- feat(tools): add reusable FreeCAD tool registry (dcd55bd)
- feat(documentation): add TechDraw and semantic snapshots (98f1d89)
- feat(fem): add native static and modal analysis (96e4387)
- feat(dfm): add native FDM audit and highlighting (47c1f22)
- feat(export): add verified manufacturing exports (8b76baa)
- feat(analysis): add native geometry audit (b1737b0)
- feat(modeling): complete Sprint 2C workbench flow (e750f85)
- feat(modeling): complete native Sprint 2B core (53964ca)
- feat(modeling): add native PartDesign Sprint 2 core (75f812c)
- feat(bridge): complete Sprint 1 live MVP (8d2cd07)

### Changed
- chore(docs): remove completed sprint status (bc765fb)
- chore(deps): add uv lockfile (1fb9dd3)

### Fixed
- fix(security): harden release and bridge controls (c9b11df)
- fix(bridge): harden retries and document inspection (5bde0b7)
- fix(bridge): initialize FreeCAD workbench callbacks (d4e0159)

### Tests
- test(verification): add local acceptance sign-off (14bf60d)
- test(e2e): add collaborative bracket benchmark (fc5ff1d)
- test(e2e): add assembly DFM benchmark (a0e1cc2)

### Other
- Initial commit: W.A.L.T.E.R. scaffold (2ca809a)
- Uncommitted change: AGENTS.md
- Uncommitted change: README.md
- Uncommitted change: docs/adr/README.md
- Uncommitted change: docs/assets/data/site-data.json
- Uncommitted change: docs/assets/js/site-data.js
- Uncommitted change: docs/index.html
- Uncommitted change: docs/user-guide/01-install-and-connect.md
- Uncommitted change: docs/user-guide/README.md
- Uncommitted change: pyproject.toml
- Uncommitted change: scripts/build_site.py
- Uncommitted change: scripts/installers/install-walter-linux.sh
- Uncommitted change: scripts/installers/install-walter-windows.ps1
- Uncommitted change: skills/routing.json
- Uncommitted change: skills/walter-live-workflow/SKILL.md
- Uncommitted change: skills/walter-tool-evolution/SKILL.md
- Uncommitted change: tests/headless/test_native_bridge.py
- Uncommitted change: tests/unit/test_client_server.py
- Uncommitted change: tests/unit/test_dispatcher.py
- Uncommitted change: tests/unit/test_project_memory.py
- Uncommitted change: tests/unit/test_viewport.py
- Uncommitted change: uv.lock
- Uncommitted change: walter_bridge/__init__.py
- Uncommitted change: walter_bridge/dispatcher.py
- Uncommitted change: walter_bridge/inspector.py
- Uncommitted change: walter_bridge/package.xml
- Uncommitted change: walter_bridge/protocol.py
- Uncommitted change: walter_bridge/snapshot.py
- Uncommitted change: walter_bridge/viewport.py
- Uncommitted change: walter_mcp/__init__.py
- Uncommitted change: walter_mcp/audit.py
- Uncommitted change: walter_mcp/client.py
- Uncommitted change: walter_mcp/project_memory.py
- Uncommitted change: walter_mcp/server.py
- Uncommitted change: docs/adr/0039-typed-read-only-project-queries.md
- Uncommitted change: docs/adr/0040-bounded-topology-results-and-approval-metadata.md
- Uncommitted change: docs/adr/0041-oscar-mcp-photo-to-part-handoff.md
- Uncommitted change: scripts/bump_versions.py
- Uncommitted change: tests/unit/test_bump_versions.py
- Uncommitted change: walter_bridge/reference.py
