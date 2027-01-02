# W.A.L.T.E.R. v1.0.0 — Delivery Record, Spikes & Evaluation Spec

- **Status:** Completed & Released (`v1.0.0`, commit `7f433da`)
- **Date:** 2027-01-02
- **Inventory:** `87` ADRs · `77` unique MCP tools · `16` in `--toolsets local` · `15` `walter_tools/` modules · `14` Golden Recipes in SQLite FTS5

## 1. Strategy & Invariants

The `v1.0.0` cycle prioritized **80/20 modeling reliability, FDM/3MF/STL slice QA, and multi-file assembly safety** by extending existing RPC contracts and reusable `walter_tools/` modules rather than inflating the core MCP schema surface:

- **Compact local profile:** `walter mcp --toolsets local` stayed capped at **`16` tools** (`<= 16` regression-tested by the benchmark harness).
- **Zero-regression core architecture:** live FreeCAD DAG as single source of truth, Qt main-thread marshaling, atomic `WALTER:` undo transactions, optimistic `state_revision` locking, and `BUSY_IN_EDIT_MODE` protection.
- **Reusable tool discipline:** JSON Schema, AST gate (`validate_tool_source`), `source_sha256` hash pinning in `walter_tools/registry.json`, and native `freecadcmd` tests.
- **Local & private:** loopback `127.0.0.1:43871`, visible project memory in `walter_docs/` (ADR-0073), and opt-in trajectory export disabled by default.

## 2. Delivered Phases & PR History (P0–P3 + ADR-0087)

| Phase | PR | Merge Commit | Summary |
|---|---|---|---|
| **P0** | #19 | `5da5fb3` | Stabilized `stl_slice_inspector` (streaming 3MF/STL limits, opt-in verification logging, [ADR-0081](adr/0081-stl-3mf-slice-inspection-contract.md)). |
| **P0** | #20 | `872e555` | Extended `add_pattern` with `Mirrored`, `MultiTransform`, `original_names`, `reversed`, and `occurrences_expression` ([ADR-0082](adr/0082-pattern-mirror-and-countersink-contracts.md)). |
| **P0** | #21 | `cfb745a` | Added native conical countersink (`PartDesign::Hole`), `through_all`, and `reversed` to `add_countersunk_hole_pattern` ([ADR-0082](adr/0082-pattern-mirror-and-countersink-contracts.md)). |
| **P1** | #22 | `373d26f` | Extended spatial sensors (`coordinate_space`, `plane_basis`, trimmed-face normals, `measure_pairs`, `selection_distance`, [ADR-0083](adr/0083-spatial-coordinate-frames-and-distance-queries.md)). |
| **P1** | #23 | `1c71a87` | Added parametric FDM tools `fdm_insert_boss` (M2–M6 heat-set/press-fit) and `captive_nut_pocket` (DIN 934/562, sacrificial bridge) in `walter_tools/tools/modeling/`. |
| **P1** | #24 | `7a94a76` | Added `parametric_helix_thread` (`AdditiveHelix`/`SubtractiveHelix` with OCCT seam-edge mitigation) in `walter_tools/tools/modeling/`. |
| **P1** | #25 | `4a5babd` | Added 14 structured Golden Recipes in SQLite FTS5 (`knowledge/golden_recipes.json`), indexed `fdm_stl_slice_qa.md`, and added `kind` filter to `search_engineering_knowledge`. |
| **P2** | #26 | `fba57fe` | Added safe assembly component replacement (`replace_link_name`, `strict_joints`, [ADR-0084](adr/0084-safe-assembly-component-replacement.md)). |
| **P2** | #27 | `350530f` | Streamlined decision log recording and exposed it in role toolsets ([ADR-0085](adr/0085-streamlined-decision-log-recording.md)). |
| **P2** | #28 | `fba0e20` | Updated skills to prefer in-place parametric edits over recreating features. |
| **P2** | #29 | `e07e606` | Added `assembly_skeleton_audit` (`00_master → 01_parts → 03_assemblies`) and fit-band `assembly_clearance_matrix` v1.1.0. |
| **P2** | #30 | `b8df0ad` | Added `qa_ortho` / `qa_assembly_section` presets in `capture_viewport` and offline fallback protocol in `walter-qa`. |
| **P3** | #31 | `243614f` | Added opt-in verified trajectory JSONL exporter (`walter trajectory export --verified-only`, [ADR-0086](adr/0086-opt-in-verified-trajectory-logging.md)). |
| **P3** | #32 | `7baf009` | Added local CAD benchmark harness `BM-01`..`BM-08` (`scripts/run_cad_evals.py`) and `--toolsets local` budget regression test. |
| **P3** | #33 | `e56ddfa` | Added top-level `walter doctor`, hardened `walter update` (`source_sha256`, FTS5, `local <= 16`, legacy `.walter/` warning), and synced user docs. |
| **Post-P3** | #34 | `9555782` | Added read-only `brep_local_clearance` RPC/MCP tool (77 core tools / 16 `local`) and Visual-Triggers-Math QA contract ([ADR-0087](adr/0087-brep-local-clearance-and-visual-triggers-math.md)). |
| **Release** | #35 | `7f433da` | Bumped W.A.L.T.E.R. to `v1.0.0`, updated changelog/installers/docs/site data, tagged `v1.0.0`, and published GitHub Release bundle assets. |

## 3. Resolved Engineering Spikes (#1–#5)

All spikes were empirically verified against FreeCAD `26.3.0` (AppImage + Flatpak where applicable):

1. **`PartDesign::Hole` headless behavior (PR-0.3, ADR-0082):** Native `PartDesign::Hole` works reliably in headless mode with `DrillPoint="Flat"`, `HoleCutType="Countersink"`, `HoleCutCustomValues=True`, `DepthType` (`Dimension`/`ThroughAll`), `Reversed`, and `VarSet` expressions on diameter, depth, cut diameter, and countersink angle. Produces valid conical faces (45° half-angle).
2. **`PartDesign::MultiTransform` atomic `doc.abortTransaction()` (PR-0.2, ADR-0082):** Creating child transforms via `body.newObject(...)` inside `Body` avoids out-of-scope warnings, supports `LinearPattern + LinearPattern`, `LinearPattern + Mirrored` (including `PartDesign::Plane`), and `VarSet` expressions on `Occurrences`. `doc.abortTransaction()` cleanly removes `MultiTransform` and its children with no orphans in `doc.Objects` or `body.Group`.
3. **OCCT seam-edge mitigation for `AdditiveHelix` / `SubtractiveHelix` (PR-1.3):** `turn_gap_mm=0` fails `BOPCheck` (`valid=False`) on both external and internal threads. Using `turn_gap_mm >= 0.04 mm` with a start phase offset away from `0°/180°` (auto-offset `+15°`, default `15°`) passes `BOPCheck`, 20 Z-slices in `stl_slice_inspector` (0 open breaks, 0 self-intersections, 0 non-manifold), and mated pair clearance (`common.Volume == 0`).
4. **Cross-document `App::Link.LinkedObject` replacement in headless `Assembly.solve(False)` (PR-2.1, ADR-0084):** After in-place `PartialDoc` promotion (`App.openDocument(path)`, ADR-0080), updating `link.LinkedObject` + `doc.recompute()` + `assembly.solve(False)` updates assembly `Shape` without reloading. Critical finding: when `Detach1/2=True`, `solve(False)` can return `0` and `State=['Up-to-date']` even when a referenced sub-element is missing (`IndexError`), so validation explicitly checks every sub-element via `Shape.getElement(...)`. Attached joints (`Detach=False`) call `joint.Proxy.updateJCSPlacements(joint)`; `solve(False)` is skipped when no dependent kinematic joints exist (avoids `-6`). `abortTransaction()` cleanly restores `LinkedObject`, `Shape`, and placement.
5. **Fate of `add_fastener` / `add_fastener_to_holes` (`walter_bridge/workbenches.py`):** Decided for `v1.0.0` to keep `add_fastener` and `add_fastener_to_holes` strictly gated on an installed `FastenersWB` (returning `WORKBENCH_UNAVAILABLE` when absent), while keeping all native parametric FDM fastener geometry in `walter_tools/` (`fdm_insert_boss`, `captive_nut_pocket`, `parametric_helix_thread`).

## 4. Local CAD Benchmark (`BM-01`..`BM-08`) & Trajectory Privacy

Run the benchmark locally against headless FreeCAD:

```bash
python3 scripts/run_cad_evals.py --freecad auto --profile default,local
```

| Case | Scenario | Key Checks |
|---|---|---|
| `BM-01` | Parametric L-bracket with ribs, `Mirrored`, and 2D hole grid | `DoF=0`, `BOP=0`, `VarSet ±25%` sweep, clean `Ctrl+Z` |
| `BM-02` | Mounting plate with conical M4 countersunk holes on `DatumPlane` | 4 conical faces `90° ± 0.5°`, `DoF=0`, `BOP=0` |
| `BM-03` | PCB enclosure with M3 heat-set insert bosses + captive nut pockets | Min wall `>= 1.6 mm`, `audit_dfm(fdm)`, `stl_slice_inspector` pass |
| `BM-04` | M20×2.5 printed threaded lid and body | `BOP=0` both bodies, `interference=0 mm³`, 0 slice breaks/self-intersections |
| `BM-05` | Thin-walled `Loft` duct/adapter + 3MF slices + OrcaSlicer | Round-trip `<= 0.01 mm`, `global_min_wall >= 1.2 mm`, OrcaSlicer `exit 0` |
| `BM-06` | Enclosure with `cantilever_snap_fit` + `enclosure_lip_and_groove` | `measure_pairs` gap `0.20 ± 0.02 mm`, 0 interferences, 0 Python escapes |
| `BM-07` | 3-file skeleton assembly (`00_master → 01_parts → 03_assembly`) | 0 broken links, 0 interferences, `VERIFICATION.md` recorded |
| `BM-08` | Live component swap `v1 → v2` + isolated `qa_assembly_section` | All `Joint` references valid, camera restored, 0 inline PNG tokens |

**Aggregate gates:** `DoF == 0` (100% of sketches), `BOPCheck == 0`, `interference_volume <= 0.05 mm³`, `stl_slice_inspector.pass_checks == true`, export round-trip `<= 0.01 mm`, and `len(toolsets.LOCAL) <= 16`.

**Verified trajectory export privacy contract ([ADR-0086](adr/0086-opt-in-verified-trajectory-logging.md)):**
- Disabled by default (`WALTER_TRAJECTORY_EXPORT=0`); run explicitly via `walter trajectory export --verified-only`.
- Normalizes absolute paths to `<PROJECT_ROOT>/...`, `<HOME>/...`, and `<TMP>/...`.
- Applies `_SECRET_PATTERN` scrubbing from `walter_mcp/project_memory.py` to all serialized `args` and `result_summary` strings.
- Excludes base64 image payloads, external raw `file_path` entries, and any incomplete or failing episode.

## 5. Known Heuristic Limitations

- **`stl_slice_inspector`:** Measures 2D cross-section wall thickness in the slice plane (walls sloped at angle θ to the Z axis appear thicker by `1/cos(θ)`). It complements—and does not replace—`BOPCheck`, `audit_dfm`, or real G-code slicing (OrcaSlicer).
- **`audit_dfm` (FDM):** Thin-wall detection evaluates opposing planar faces and does not cover arbitrary B-Spline or organic surfaces; combine it with `stl_slice_inspector` and OrcaSlicer for curved parts.
- **`parametric_helix_thread`:** Reliable for FDM at pitch `>= 1.25 mm` (0.4 mm nozzle). For M2–M5 functional joints, prefer `fdm_insert_boss` or `captive_nut_pocket`.
- **Assembly component replacement (`replace_link_name`):** Preserves `Joint` references only when face topology/names or skeleton `Datum`/LCS references are preserved. On radical geometry changes, `strict_joints=True` rolls back the transaction and reports broken joints.
