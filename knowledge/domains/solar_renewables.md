# Domain Profile: Solar Arrays & Renewable Energy Hardware

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Wind, Snow & Structural Load Paths
- Design mounting rails, clamps, and tilt brackets for **peak wind uplift, lateral gust, and snow compression loads** (reference `EN 1991-1-3` / `EN 1991-1-4` site zones), not just dead panel weight.
- Distribute mid-/end-clamp force along the PV module's manufacturer-approved frame clamping zones with wide bearing pads so aluminum panel frames never buckle or crack glass.
- Include slotted adjustment rails (`±10–20 mm`) for roof rafter, ground-screw, or facade alignment tolerances.

## Weathering, UV & Galvanic Corrosion
- All exposed hardware must survive **20–25 years of UV, rain, freeze-thaw, and industrial/coastal air**: anodized `EN AW-6060`/`6063`/`6061` extruded rails, hot-dip galvanized steel (`EN ISO 1461`), `316L` (`A4-80`) stainless fasteners, and UV-stabilized `ASA`/`PA12-UV`/`EPDM` polymers (never bare `PLA` or `ABS`).
- **Isolate aluminum PV rails from bare steel roofs or copper ground lugs** using EPDM strips, anodized barriers, or stainless/bimetallic transition washers to stop galvanic pitting.

## Cable Routing, Drip Loops & Tracking Clearances
- Route PV DC cables via UV-resistant clips clear of sharp sheet edges and ponding water; add **drip loops** before roof penetrations and `IP67` `MC4` connectors.
- For single-/dual-axis solar trackers, verify full tilt/azimuth sweep clearance against cables, ground vegetation, snow accumulation, and adjacent array rows.

## Quick Metric Reference (EU Solar / Outdoor)
| Parameter | Baseline | Notes |
|---|---|---|
| Structural rail alloys | `EN AW-6060/6063/6061` anodized | Or hot-dip galv. `S235`/`S355` |
| Outdoor fastener grade | `A2-70` (inland), `A4-80`/`316L` (coastal) | Use anti-seize on stainless threads |
| Roof-to-rail isolation | `EPDM` / dielectric pad | Prevents galvanic corrosion |
| Mounting slot range | `±10–20 mm` adjustment | Absorbs rafter/foundation drift |
| UV polymer selection | `ASA`, `PA12-UV`, `EPDM`, `PTFE` | Reject `PLA`/`ABS` outdoors |
| Cable bend & clip pitch | `R ≥ 6× OD`, clips every `400–600 mm` | Add drip loop before gland |
