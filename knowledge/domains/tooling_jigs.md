# Domain Profile: Tooling, Jigs & Inspection Fixtures

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## 3-2-1 Kinematic Locating Principle
- Locate every workpiece uniquely without over-constraint:
  - **Primary datum (3 points):** Rest on 3 spaced, hardened contact pads forming the largest practical triangle.
  - **Secondary datum (2 points):** Align one straight edge against 2 widely spaced pins/stops.
  - **Tertiary datum (1 point):** Stop endwise travel against 1 positive pin/stop.
- For hole-located fixtures, use **1 round pin + 1 diamond pin (or slot)** rather than two tight round pins so part center-distance tolerance never binds during loading.

## Clamping Force & Deflection Control
- Apply clamp forces **directly over or opposed to** locating pads/supports so the workpiece does not bow or tilt during machining/assembly.
- Add relief clearances for burrs, weld beads, flash, and chips at inner corners (`R ≥ 1.0–2.0 mm` chamfer/relief groove) so chips do not lift the part off its datum.
- Keep clamping forces within the elastic limit of thin-walled aluminum or printed workpieces to avoid spring-back distortion after unclamping.

## Wear Surfaces, Bushings & Ergonomics
- Install hardened steel **drill bushings (DIN 179/172)** or press-fit dowel sleeves whenever jigs guide rotating cutters or experience high-cycle part insertion.
- Design **poka-yoke (mistake-proofing)** pins or asymmetric stops so parts cannot be loaded backward or upside down.
- Provide finger reliefs/cutouts for quick unloading and ensure safe wrench/toggle-clamp swing arcs clear of hands and cutters.

## Materials & Surface Protection
- **Steel (`S235`/`4140` hardened pads) or `6061-T6` anodized:** Production CNC/weld fixtures.
- **Non-marring pads (`POM/Delrin`, `PA12`, `TPU`):** Cosmetic or soft-anodized workpieces.
- **FDM `PETG`/`PA-CF`:** Light assembly jigs, check fixtures, and drill templates (pair with steel bushings).

## Quick Metric Reference (DIN / ISO)
| Feature | Baseline | Notes |
|---|---|---|
| Primary datum pad spacing | Maximize span inside part footprint | Hardened replaceable rest buttons |
| Corner chip relief | `1.5–3.0 mm` undercut/chamfer | Keeps datum faces clean of chips |
| Locating dowel press fit | `H7/m6` or `H7/p6` in fixture plate | Slip fit `H7/g6` on workpiece side |
| Clamp-to-support offset | Aligned (0 mm offset ideal) | Avoid cantilevered part bending |
| Drill jig bushing | DIN 179 / DIN 172 press-fit steel | Required in polymer/Al templates |
| Operator hand clearance | `≥ 25–35 mm` around clamps/knobs | Gloved access `≥ 40–50 mm` |
