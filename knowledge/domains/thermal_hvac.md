# Domain Profile: Thermal Management, Heatsinks & HVAC

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Heatsink Fin Geometry & Airflow
- Match fin spacing to airflow regime to avoid choking boundary layers:
  - **Natural convection:** `8–12 mm` fin pitch, vertical fin orientation aligned with buoyancy rise.
  - **Forced convection:** `2–4 mm` fin pitch, shrouded to prevent air bypassing fin tips.
- Maintain **fan-blade tip clearance `1–2 mm`** inside circular shrouds; add smooth bell-mouth intake radii (`R ≥ 5–10 mm`) to reduce inlet turbulence and noise.
- Leave adequate inlet/outlet plenum depth (`≥ 0.5–1.0×` fan diameter) ahead of fans and downstream of filters so static pressure stays low.

## Ducts, Pressure Drop & Condensate
- Keep duct diffusers and expansion/contraction transitions shallow (**`≤ 15–30°` total included angle**) and add turning vanes inside sharp 90° bends to minimize flow separation.
- Pitch cold-surface drain pans and evaporator ducts positively (`≥ 1–2%` slope) toward drain ports with condensate **drip loops** away from live electronics.

## Thermal Interfaces & Expansion
- Control **thermal pad (`TIM`) compression to `20–30%`** using hard mechanical standoffs/stops so fasteners never crush brittle silicon dies or leave air gaps.
- Account for thermal expansion on long bus/duct runs (`Al` ~`23 µm/m·K`, `steel` ~`12 µm/m·K`) with slotted mounting ears or flexible silicone bellows.
- Note solver boundary: `walter-fem` runs **linear static/modal mechanical FEM only**, not conjugate heat-transfer CFD.

## Quick Metric Reference (Thermal / HVAC)
| Parameter | Baseline | Notes |
|---|---|---|
| Natural-convection fin pitch | `8–12 mm` | Align fins strictly vertically |
| Forced-convection fin pitch | `2–4 mm` | Shroud to prevent bypass flow |
| Fan shroud tip clearance | `1.0–2.0 mm` | Bell-mouth inlet `R ≥ 5–10 mm` |
| Standard axial fan pitches | `32/40`, `50`, `71.5` (`80`), `105` (`120 mm`) | Match `M4` / self-tap holes |
| Thermal-pad compression | `20–30%` nominal thickness | Hard standoffs prevent die crush |
| Duct transition angle | `≤ 15–30°` total angle | Avoid abrupt step expansions |
