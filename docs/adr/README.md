# Architecture Decision Records — W.A.L.T.E.R.

This log tracks all architectural decisions for `walter-cad-assistant`. Before proposing structural changes, read all `Accepted` ADRs below.

| ID                                                            | Title                                                              | Status   | Date       | Affected Modules                       |
| :------------------------------------------------------------ | :----------------------------------------------------------------- | :------- | :--------- | :------------------------------------- |
| [ADR-0001](0001-live-freecad-dag-source-of-truth.md)          | Live FreeCAD Document DAG as Single Source of Truth                | Accepted | 2026-12-02 | All                                    |
| [ADR-0002](0002-in-process-qtimer-bridge-and-thin-mcp.md)     | In-Process QTimer Bridge + Thin MCP Proxy with Atomic Transactions | Accepted | 2026-12-02 | `walter_bridge`, `walter_mcp`          |
| [ADR-0003](0003-native-parametric-hygiene-and-varset.md)      | Native-First PartDesign, DoF=0 Sketches, VarSet & TNP Avoidance    | Accepted | 2026-12-02 | `walter_bridge`, `skills`              |
| [ADR-0004](0004-verified-roundtrip-exports-and-native-fem.md) | Automated Round-Trip Export Verification & Native FEM Pipeline     | Accepted | 2026-12-02 | `walter_bridge`, `skills`              |
| [ADR-0005](0005-hot-reloading-python-tool-registry.md)        | Self-Evolving `walter_tools/` Registry with Hot-Reload & AST Gate  | Accepted | 2026-12-02 | `walter_tools`, `walter_mcp`, `skills` |
| [ADR-0006](0006-local-json-rpc-bridge-protocol.md)             | Local JSON-RPC Bridge Protocol                                    | Accepted | 2026-12-02 | `walter_bridge`, `walter_mcp`, `tests` |
| [ADR-0007](0007-native-modeling-rpc-and-object-contracts.md)   | Native Modeling RPC and Object Contracts                          | Accepted | 2026-12-03 | `walter_bridge`, `walter_mcp`, `skills`, `tests` |
| [ADR-0008](0008-advanced-native-modeling-and-controlled-python.md) | Advanced Native Modeling and Controlled Python RPC              | Accepted | 2026-12-03 | `walter_bridge`, `walter_mcp`, `skills`, `tests` |
| [ADR-0009](0009-phase-2c-workbench-capabilities-and-e2e.md)        | Phase 2C Workbench Capabilities and Collaborative E2E Contract    | Accepted | 2026-12-03 | `walter_bridge`, `walter_mcp`, `skills`, `tests` |
| [ADR-0010](0010-read-only-geometry-audit-rpc.md)                    | Read-Only Geometry Audit RPC Contract                              | Accepted | 2026-12-03 | `walter_bridge`, `walter_mcp`, `tests`          |
| [ADR-0011](0011-volume-thresholded-interference-classification.md)  | Volume-Thresholded Interference Classification                    | Accepted | 2026-12-03 | `walter_bridge`, `walter_mcp`, `tests`          |
| [ADR-0012](0012-world-space-geometry-audits.md)                     | World-Space Geometry Audit Measurements                            | Accepted | 2026-12-03 | `walter_bridge`, `tests`                         |
| [ADR-0013](0013-verified-manufacturing-export-rpc.md)                | Verified Manufacturing Export RPC                                 | Accepted | 2026-12-03 | `walter_bridge`, `walter_mcp`, `tests`          |
| [ADR-0014](0014-fdm-dfm-audit-and-live-highlighting.md)              | FDM DFM Audit and Live Highlighting RPC                            | Accepted | 2026-12-03 | `walter_bridge`, `walter_mcp`, `skills`, `tests` |
| [ADR-0015](0015-native-fem-rpc-and-solver-lifecycle.md)              | Native FEM RPC and Solver Lifecycle                                | Accepted | 2026-12-03 | `walter_bridge`, `walter_mcp`, `tests`, `skills` |
| [ADR-0016](0016-techdraw-and-semantic-snapshot-contract.md)          | Native TechDraw and Semantic Snapshot Contract                     | Accepted | 2026-12-04 | `walter_bridge`, `walter_mcp`, `tests`, `skills`, `docs` |
| [ADR-0017](0017-viewport-cross-section-contract.md)                  | Viewport Cross-Section Capture Contract                            | Accepted | 2026-12-04 | `walter_bridge`, `walter_mcp`, `tests`, `docs`          |
| [ADR-0018](0018-skill-routing-and-export-ownership.md)               | Skill Routing Isolation and Export Ownership                       | Accepted | 2026-12-04 | `skills`, `tests`, `docs`                               |
| [ADR-0019](0019-structural-feature-insertion-before-dressups.md)     | Safe Structural Feature Insertion Before Dress-Ups                   | Accepted | 2026-12-04 | `walter_bridge`, `tests`, `docs`                        |
| [ADR-0020](0020-native-sheetmetal-workflow-and-unfold-contract.md)   | Native SheetMetal Workflow and Unfold Contract                       | Accepted | 2026-12-04 | `walter_bridge`, `walter_mcp`, `tests`, `docs`          |
| [ADR-0021](0021-sheetmetal-dfm-rule-contract.md)                      | SheetMetal DFM Rule Contract                                         | Accepted | 2026-12-04 | `walter_bridge`, `walter_mcp`, `tests`, `docs`          |
| [ADR-0022](0022-cnc-internal-corner-dfm-contract.md)                  | CNC Internal-Corner DFM Contract                                     | Accepted | 2026-12-04 | `walter_bridge`, `walter_mcp`, `tests`, `skills`, `docs` |
| [ADR-0023](0023-cnc-z-axis-tool-reach-contract.md)                     | CNC Z-Axis Tool-Reach Contract                                       | Accepted | 2026-12-04 | `walter_bridge`, `walter_mcp`, `tests`, `skills`, `docs` |
| [ADR-0024](0024-cnc-fixture-swept-envelope-contract.md)                | CNC Fixture Swept-Envelope Contract                                  | Accepted | 2026-12-04 | `walter_bridge`, `walter_mcp`, `tests`, `skills`, `docs` |
| [ADR-0025](0025-lateral-cnc-swept-path-contract.md)                     | Lateral CNC Swept-Path Contract                                       | Accepted | 2026-12-04 | `walter_bridge`, `walter_mcp`, `tests`, `skills`, `docs` |
| [ADR-0026](0026-oriented-cnc-access-contract.md)                 | Oriented CNC Access Contract                                       | Accepted | 2026-12-04 | `walter_bridge`, `walter_mcp`, `tests`, `skills`, `docs` |
| [ADR-0027](0027-oriented-lateral-cnc-sweep-contract.md)          | Oriented Lateral CNC Sweep Contract                                | Accepted | 2026-12-05 | `walter_bridge`, `walter_mcp`, `tests`, `skills`, `docs` |
| [ADR-0028](0028-tapered-cnc-envelope-contract.md)                | Tapered CNC Envelope Contract                                      | Accepted | 2026-12-05 | `walter_bridge`, `walter_mcp`, `tests`, `skills`, `docs` |
| [ADR-0029](0029-cnc-stock-allowance-contract.md)                  | CNC Stock Containment and Allowance Contract                       | Accepted | 2026-12-05 | `walter_bridge`, `walter_mcp`, `tests`, `skills`, `docs` |
| ADR-0030                                                          | Phase 5 Hardening, Native Addon UX, and Verified Promotion         | Proposed | 2026-12-05 | `walter_bridge`, `walter_mcp`, `walter_tools`, `scripts`, `tests`, `docs` |
| [ADR-0031](0031-controlled-python-liveness-budget.md)              | Controlled Python Liveness Budget                                  | Accepted | 2026-12-05 | `walter_bridge`, `tests`                                   |
| [ADR-0032](0032-local-mcp-audit-trail.md)                          | Local MCP Audit Trail                                             | Accepted | 2026-12-05 | `walter_mcp`, `tests`, `docs`                              |
| [ADR-0033](0033-safe-model-tree-cleanup-rpc.md)                    | Safe Model-Tree Cleanup RPC                                       | Accepted | 2026-12-05 | `walter_bridge`, `walter_mcp`, `tests`, `skills`, `docs`   |
| [ADR-0034](0034-controlled-document-lifecycle-rpc.md)         | Controlled Document Lifecycle RPC                                  | Accepted | 2026-12-05 | `walter_bridge`, `walter_mcp`, `tests`, `docs`             |
| [ADR-0035](0035-design-alignment-gate-and-token-handoff.md)    | Design Alignment Gate and Token-Efficient Handoff                   | Accepted | 2026-12-09 | `skills`, `walter_bridge`, `tests`, `docs`                  |
| [ADR-0036](0036-release-security-hardening.md)                 | Authenticated RPC and Release Security Hardening                    | Accepted | 2026-12-10 | `walter_bridge`, `walter_mcp`, `walter_tools`, `scripts`, `tests`, `docs` |
| [ADR-0037](0037-project-local-transferable-memory.md)          | Project-Local Transferable Engineering Memory                       | Accepted | 2026-12-10 | `walter_mcp`, `tests`, `skills`, `docs`                                  |
| [ADR-0038](0038-hybrid-multi-file-parametric-projects.md)      | Hybrid Multi-File Parametric Project Architecture                   | Accepted | 2026-12-10 | `skills`, `tests`, `docs`                                                |
| [ADR-0039](0039-typed-read-only-project-queries.md)            | Typed Read-Only MCP Project Queries                                | Accepted | 2026-12-10 | `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs`                  |
| [ADR-0040](0040-bounded-topology-results-and-approval-metadata.md) | Bounded Topology, Result Retrieval, and MCP Approval Metadata     | Accepted | 2026-12-10 | `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs`                  |
| [ADR-0041](0041-oscar-mcp-photo-to-part-handoff.md)            | OSCAR and W.A.L.T.E.R. Photo-to-Part MCP Handoff                   | Accepted | 2026-12-10 | `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs`                  |
| [ADR-0042](0042-universal-native-object-property-rpc.md)        | Universal Native Object Property RPC                               | Accepted | 2026-12-10 | `walter_bridge`, `walter_mcp`, `tests`, `docs`                            |
| [ADR-0043](0043-zero-friction-onboarding-and-bridge-pairing.md) | Zero-Friction Onboarding and Bridge Pairing                        | Proposed | 2026-12-12 | `walter_bridge`, `walter_mcp`, `walter_tools`, `scripts`, `tests`, `docs` |
| [ADR-0044](0044-production-techdraw-slicer-and-vendor-dfm.md) | Production TechDraw, OrcaSlicer, and Vendor DFM Contracts          | Accepted | 2026-12-12 | `walter_bridge`, `walter_mcp`, `walter_tools`, `tests`, `docs` |
| [ADR-0045](0045-native-cam-and-fasteners-integration.md) | Native CAM and Fasteners Integration                              | Proposed | 2026-12-12 | `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs` |
| [ADR-0046](0046-assembly-fem-and-injection-molding-dfm.md) | Bonded Assembly FEM and Injection-Molding DFM                    | Accepted | 2026-12-12 | `walter_bridge`, `walter_mcp`, `tests`, `docs` |
| [ADR-0047](0047-robotics-urdf-mjcf-export.md) | Robotics URDF, SRDF, and MJCF Export                              | Accepted | 2026-12-12 | `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs` |
| [ADR-0048](0048-bidirectional-kicad-ecad-bridge.md) | Bidirectional KiCad MCAD and ECAD Bridge                         | Superseded by ADR-0064 | 2026-12-12 | `walter_bridge`, `walter_mcp`, `walter_tools`, `skills`, `tests`, `docs` |
| [ADR-0049](0049-glb-and-blender-presentation-renders.md) | GLB Manufacturing Export and Blender Presentation Renders        | Accepted | 2026-12-12 | `walter_bridge`, `walter_mcp`, `walter_tools`, `tests`, `docs` |
| [ADR-0050](0050-safe-json-reading-in-controlled-python.md) | Safe JSON Reading in Controlled Python | Accepted | 2026-12-13 | `walter_bridge`, `tests` |
| [ADR-0051](0051-qt-isolation-and-local-bridge-security.md) | Qt Isolation, Agent Activity, and Local Bridge Security | Accepted | 2026-12-14 | `walter_bridge`, `walter_mcp`, `tests`, `docs` |
| [ADR-0052](0052-compact-toolsets-and-sketch-circuit-breaker.md) | Compact Toolsets and Sketch Circuit Breaker | Accepted | 2026-12-16 | `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs` |
| [ADR-0053](0053-engineering-pushback-and-antipattern-catalog.md) | Engineering Pushback and Anti-Pattern Catalog | Accepted | 2026-12-16 | `knowledge`, `skills`, `walter_bridge`, `tests`, `docs` |
| [ADR-0054](0054-techdraw-layout-guard-and-dressup-rebase.md) | TechDraw Layout Guard and Clean Dress-Up Rebase | Accepted | 2026-12-16 | `walter_bridge`, `walter_mcp`, `tests`, `scripts`, `docs` |
| [ADR-0055](0055-assembly-solver-and-fem-convergence-guard.md) | Assembly Solver and FEM Convergence Guard | Accepted | 2026-12-16 | `walter_bridge`, `walter_mcp`, `tests`, `scripts`, `docs` |
| [ADR-0056](0056-local-engineering-knowledge-fts5-rag.md) | Local Engineering Knowledge and SQLite FTS5 Retrieval | Accepted | 2026-12-16 | `knowledge`, `walter_mcp`, `skills`, `tests`, `docs` |
| [ADR-0057](0057-nonblocking-empty-session-document-creation.md) | Non-Blocking Empty-Session Document Creation | Accepted | 2026-12-17 | `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs` |
| [ADR-0058](0058-sketch-arc-and-tangent-contract.md) | Native Sketch Arc and Tangent Contract | Accepted | 2026-12-17 | `walter_bridge`, `walter_mcp`, `tests`, `skills`, `docs` |
| [ADR-0059](0059-project-memory-tree-hygiene-and-fem-import-isolation.md) | Project Memory, Tree Hygiene, and FEM Import Isolation | Accepted | 2026-12-17 | `walter_bridge`, `walter_mcp`, `knowledge`, `skills`, `tests`, `docs` |
| [ADR-0060](0060-semantic-edit-mode-guard.md) | Semantic Modal Edit-Mode Guard | Accepted | 2026-12-18 | `walter_bridge`, `tests`, `docs` |
| [ADR-0061](0061-project-memory-active-document-confirmation.md) | Active-Document Project Memory Confirmation | Accepted | 2026-12-19 | `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs` |
| [ADR-0062](0062-ironclad-role-isolated-engineering-swarm.md) | Ironclad Role-Isolated Engineering Swarm | Superseded by ADR-0071 | 2026-12-19 | `walter_swarm`, `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs` |
| [ADR-0063](0063-freecad-263-read-only-mesh-foundation.md)    | FreeCAD 26.3 Compatibility and Read-Only Mesh Foundation | Accepted | 2026-12-23 | `walter_bridge`, `walter_tools`, `tests`, `docs` |
| [ADR-0064](0064-remove-kicad-integration.md) | Remove KiCad Integration | Accepted | 2026-12-24 | `walter_bridge`, `walter_mcp`, `skills`, `scripts`, `tests`, `docs` |
| [ADR-0065](0065-parametric-reverse-engineering-from-imported-solid.md) | Parametric Reverse Engineering from an Imported Solid | Accepted | 2026-12-24 | `walter_bridge`, `skills`, `docs` |
| [ADR-0066](0066-lmstudio-stdio-mcp-worker.md) | LM Studio Stdio MCP Worker Loop | Superseded by ADR-0071 | 2026-12-24 | `walter_swarm`, `walter_mcp`, `tests`, `docs` |
| [ADR-0067](0067-project-rooted-multi-file-swarm.md) | Project-Rooted Multi-File Swarm | Superseded by ADR-0071 | 2026-12-24 | `walter_bridge`, `walter_swarm`, `skills`, `tests`, `docs` |
| [ADR-0068](0068-unified-zero-plumbing-chat.md) | Unified Zero-Plumbing Engineering Chat | Superseded by ADR-0071 | 2026-12-24 | `walter_mcp`, `walter_swarm`, `skills`, `tests`, `docs` |
| [ADR-0069](0069-chat-host-workspace-mcp-isolation.md) | Chat Host Workspace MCP Isolation | Superseded by ADR-0071 | 2026-12-25 | `walter_swarm`, `tests`, `docs` |
| [ADR-0070](0070-zero-plumbing-chat-execution-contract.md) | Zero-Plumbing Chat Execution Contract | Superseded by ADR-0071 | 2026-12-25 | `walter_mcp`, `walter_swarm`, `skills`, `tests`, `docs` |
| [ADR-0071](0071-native-antigravity-custom-agents-and-domain-profiles.md) | Native Antigravity Custom Agents and On-Demand Domain Profiles | Accepted | 2026-12-27 | `walter_mcp`, `skills`, `knowledge`, `tests`, `scripts`, `docs` |
| [ADR-0072](0072-native-partdesign-loft-and-reusable-tool-timeout.md) | Native PartDesign Loft and Reusable Tool Timeout Alignment | Accepted | 2026-12-27 | `walter_bridge`, `walter_mcp`, `walter_tools`, `tests`, `docs` |
| [ADR-0073](0073-project-decision-log-and-verification-results.md) | Per-Project Decision Log and Verification Results in `walter_docs/` | Accepted | 2026-12-27 | `walter_bridge`, `walter_mcp`, `knowledge`, `skills`, `tests`, `docs` |
| [ADR-0074](0074-compact-queries-result-filtering-and-orcaslicer-2x.md) | Compact Queries, Server-Side Result Filtering, and OrcaSlicer 2.x Slicing | Accepted | 2026-12-27 | `walter_bridge`, `walter_mcp`, `skills`, `scripts`, `tests`, `docs` |
| [ADR-0075](0075-universal-oscar-image-routing.md) | Universal O.S.C.A.R. Image Routing and Zero-Image Viewport Staging | Accepted | 2026-12-29 | `walter_mcp`, `skills`, `tests`, `docs` |
| [ADR-0076](0076-compact-defaults-and-delta-inspect.md) | Compact Query Defaults, Delta Document Inspection, and Grouped DFM Audit | Accepted | 2026-12-29 | `walter_bridge`, `walter_mcp`, `tests`, `scripts`, `docs` |
| [ADR-0077](0077-project-local-cross-agent-handoff.md) | Project-Local Cross-Agent Handoff in `walter_docs/` | Accepted | 2026-12-29 | `walter_mcp`, `knowledge`, `skills`, `tests`, `docs` |
| [ADR-0078](0078-cross-document-links-and-references.md) | Cross-Document Links and References | Accepted | 2026-12-30 | `walter_bridge`, `walter_mcp`, `tests`, `docs` |
| [ADR-0079](0079-batched-compact-queries-and-write-shape-summaries.md) | Batched Compact Queries, Minified Read Outputs, and Write Shape Summaries | Accepted | 2026-12-30 | `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs` |
| [ADR-0080](0080-partial-document-promotion-and-guard.md) | Partial Document Detection, In-Place Promotion, and Write Guard | Accepted | 2026-12-30 | `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs` |
| [ADR-0081](0081-stl-3mf-slice-inspection-contract.md) | STL/3MF Slice Inspection Contract and Verification Mapping | Accepted | 2026-12-31 | `walter_bridge`, `walter_mcp`, `walter_tools`, `knowledge`, `tests`, `docs` |
| [ADR-0082](0082-pattern-mirror-and-countersink-contracts.md) | Pattern Mirror, MultiTransform, and Countersink Hole Contracts | Accepted | 2026-12-31 | `walter_bridge`, `walter_mcp`, `tests`, `docs` |
| [ADR-0083](0083-spatial-coordinate-frames-and-distance-queries.md) | Spatial Coordinate Frames, Trimmed Normals, and Distance Queries | Accepted | 2026-12-31 | `walter_bridge`, `walter_mcp`, `tests`, `docs` |
| [ADR-0084](0084-safe-assembly-component-replacement.md) | Safe Assembly Component Replacement with Joint Validation and Rollback | Accepted | 2027-01-01 | `walter_bridge`, `walter_mcp`, `tests`, `docs` |
| [ADR-0085](0085-streamlined-decision-log-recording.md) | Streamlined Decision Log Recording and Role Toolset Exposure | Accepted | 2027-01-02 | `walter_mcp`, `skills`, `tests`, `docs` |
| [ADR-0086](0086-opt-in-verified-trajectory-logging.md) | Opt-In Verified Trajectory JSONL Logging and Privacy Scrubbing | Accepted | 2027-01-02 | `walter_mcp`, `tests`, `docs` |
| [ADR-0087](0087-brep-local-clearance-and-visual-triggers-math.md) | Local B-Rep Clearance Verification and Visual-Triggers-Math QA Contract | Accepted | 2027-01-02 | `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs` |
| [ADR-0088](0088-subagent-role-visibility.md) | End-to-End Subagent and Role Visibility | Accepted | 2027-01-01 | `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs` |
| [ADR-0089](0089-ua-eu-engineering-knowledge-and-markdown-fts5.md) | UA/EU Engineering Knowledge Expansion and Markdown FTS5 Indexing | Accepted | 2026-12-31 | `knowledge`, `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs` |

## Quick Rules

1. Copy `0000-template.md` to `NNNN-short-kebab-title.md`.
2. Add a row to the table above in the same commit.
3. Never delete or silently rewrite an `Accepted` ADR — supersede it instead.
