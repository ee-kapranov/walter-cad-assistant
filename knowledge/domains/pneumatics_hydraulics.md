# Domain Profile: Pneumatics, Hydraulics & Fluid Manifolds

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Manifold Wall Thickness & Pressure Safety
- Maintain sufficient **minimum ligament thickness** between cross-drilled pressure galleries and external faces (`≥ 3–5 mm` in `6061-T6` aluminum for low/medium pressure; calculate hoop/burst stress per ASME/EN 13445 for high-pressure steel blocks).
- Target burst safety factor **`SF ≥ 4×` working pressure** for hydraulic/high-pressure pneumatic components; include explicit proof-test pressure and maximum working pressure (MWP) in `walter_docs/DECISIONS.md`.
- Avoid sharp blind cross-drilling intersections where trapped machining burrs can break loose and jam spool valves — call out **deburring and ultrasonic flushing** explicitly.

## Standard Fluid Ports & Plugging
- Use standard EU/metric port profiles: **`BSPP (G)`** (`DIN 3852-2` / `ISO 1179` parallel thread with bonded Dowty/O-ring seal) or **`ISO 6149` metric O-ring boss**. Avoid tapered `NPT`/`BSPT` in thin aluminum manifolds where wedge torque cracks ports.
- Plug unused cross-drilled construction ports with flush **hex-socket expander plugs or zero-leak O-ring plugs** recessed clear of mating faces.

## Fluid-Elastomer Compatibility & Sealing
- Match O-ring material to working medium: **`NBR` (Nitrile)** for mineral hydraulic oils & compressed air; **`FKM` (Viton)** for high-temp/aggressive oils & fuels; **`EPDM`** for water/glycol/phosphate-ester (`Skydrol`); **`PTFE`** backup rings above `10–15 MPa` to stop extrusion.
- For additive-manufactured manifolds (MJF/SLA/DMLS), verify porosity/leak-tightness under pressure test — raw FDM prints are **not pressure-tight** without explicit resin/epoxy impregnation or liners.

## Quick Metric Reference (ISO / DIN)
| Port / Feature | Baseline | Notes |
|---|---|---|
| Common EU pneumatic ports | `G1/8"`, `G1/4"`, `G3/8"`, `G1/2"` (`BSPP`) | Face/bonded-seal recess flat |
| Metric O-ring port standard | `ISO 6149` (`M10×1`, `M12×1.5`, `M14×1.5`) | Preferred over tapered threads |
| Burst safety factor | `≥ 4.0 × MWP` | Verify pressure rating & fatigue |
| Gallery-to-gallery ligament | `≥ 3–5 mm` (Al), verify by stress | Larger for cyclic pressure spikes |
| O-ring groove fill / squeeze | `< 85%` fill, `15–30%` squeeze | Add `PTFE` backup ring `> 10–15 MPa` |
| High-pressure manifold stock | `6061-T6` (`≤ 21 MPa`), steel (`> 21 MPa`) | Hard-anodize Al bores for wear |
