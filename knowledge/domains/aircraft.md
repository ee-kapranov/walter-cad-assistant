# Domain Profile: Aircraft & Airframe Structures

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Primary Structure: Bulkheads, Spars & Frames
- Align primary shear webs, spar caps, and bulkhead flanges directly with wing/gear/empennage load paths; maintain smooth flange tapers (no abrupt stiffness drops).
- Provide adequate **shear/crippling stability** on thin webs using stiffeners, beaded flanges, or flanged lightening holes rather than unreinforced flat panels.
- Space ribs/frames to keep skin panels within buckling limits; ensure continuous flange-to-skin attachment across junctions.

## Stress Concentrations, Fatigue & Lightening Holes
- Avoid sharp re-entrant corners in primary load paths — maximize generous fillets (`R ≥ 2–3×` wall thickness or as tool/clearance allows), especially at spar cutouts, window corners, and root brackets.
- **Lightening holes:** Size and space conservatively (keep web ligament width `≥ 1.0–1.5×` hole radius / check shear flow), leave solid land around concentrated fastener loads, and flange/bead edges to recover buckling stiffness.
- Inspect cyclic/fatigue-critical brackets for surface finish (avoid rough EDM/as-cut notches on tensile edges) and fretting risk at bolted joints.

## Fastener Edge Distance & Pitch
- **Minimum edge distance (`e/D`):** `≥ 2.0D` from hole center to any free edge in metallic primary structure (`≥ 2.5D` preferred where bearing-critical or composite).
- **Minimum pitch / spacing (`p/D`):** `≥ 3.0D` center-to-center (`≥ 4.0D` preferred for countersunk/fatigue-sensitive rows and composites).
- Check countersink depth so knife-edge holes never occur in thin sheets (use dimpling or doublers when sheet thickness is insufficient for flush fasteners).

## Explicit Analysis Boundary (Linear FEM vs. CFD)
- W.A.L.T.E.R.'s native `walter-fem` (Gmsh/CalculiX) supports **linear static stress and modal frequency analysis only**.
- It does **not** perform:
  - CFD / aerodynamic pressure or lift/drag distribution generation,
  - aeroelasticity / flutter / divergence coupling,
  - nonlinear post-buckling, composite progressive failure, or certified fatigue-life prediction.
- External aerodynamic loads (V-n diagram envelopes, gust factors, hinge moments) must be supplied explicitly by the engineer before running static FEM. Always state this boundary in reports.

## Quick Metric Reference (Primary Airframe)
| Rule / Interface | Minimum | Preferred | Notes |
|---|---|---|---|
| Edge distance (`e/D`) | `2.0D` | `2.5D` | Metals & bearing-critical joints |
| Fastener pitch (`p/D`) | `3.0D` | `4.0D` | Countersunk / fatigue / composite rows |
| Re-entrant corner fillet | `R ≥ 2×t` | `R ≥ 3×t` | Spar cutouts, root brackets, windows |
| Lightening hole ligament | `≥ 1.0×R` | `≥ 1.5×R` | Flange edges to restore shear stability |
| Aluminum primary alloy | `EN AW-6061-T6` | `EN AW-7075-T6` | Protect 7075 against corrosion |
| Bent sheet aluminum | `EN AW-5052-H32` | `EN AW-5754` | Avoid tight cold bends in 6061-T6 |
