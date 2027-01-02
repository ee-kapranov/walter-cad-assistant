# Domain Profile: Mechanisms, Gears & Power Transmission

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Gear Geometry & Mesh Clearances
- Drive gear and pulley center distances strictly from `App::VarSet` expressions (`a = m × (z1 + z2) / 2` for standard spur gears) so pitch circles stay tangent after module/tooth updates.
- Add explicit backlash clearance for additive/machined polymer gears (`0.10–0.25 mm` depending on module and process); avoid zero-clearance nominal involute meshes in FDM.
- Prefer hardened steel/brass mated against POM/PA12 for quiet, low-wear light-duty stages; avoid unlubricated identical stainless-on-stainless sliding pairs (galling risk).

## Timing Belts & Pulleys (GT2 / HTD)
- Size pulley center distances using standard closed-loop belt pitch lengths with a tensioning mechanism (slotted motor mount, eccentric cam, or spring idler).
- Keep belt wrap angle `≥ 120°` on the small pinion (especially for high-torque drives) and add side flanges on at least one pulley to prevent belt walking.
- Account for radial belt tension force on shaft deflection and bearing load ratings.

## Shafts, Hubs & Torque Retention
- Avoid plain set-screws on smooth round shafts for reversing or shock loads; use **D-flats**, **parallel keys (DIN 6885)**, **split clamping collars**, or **taper-lock bushings**.
- Include generous shaft shoulder fillets (`R ≥ 0.5–1.0 mm` with undercut relief if seating a sharp bearing corner) to prevent bending fatigue failure at steps.
- Retain axial position explicitly (circlips DIN 471/472, locknuts, or stepped shoulders) with thermal-expansion float on the non-locating bearing.

## Lubrication, Wear & Guards
- Enclose fast-moving gears, belts, and chains behind rigid guards with clearance (`≥ 3–5 mm`) to prevent finger/cable entrapment and keep grit out.
- Use sealed (`2RS`) bearings in dusty/outdoor environments and grease-compatible elastomers/plastics.

## Quick Metric Reference (ISO / DIN)
| Element / Standard | Baseline | Notes |
|---|---|---|
| Spur gear center distance | `a = m × (z1 + z2) / 2` | Add `+0.05–0.15 mm` FDM backlash |
| Parallel keys (DIN 6885) | Match shaft band (`6–8`, `8–10`, `10–12 mm`, ...) | Add keyway chamfer/relief |
| Locating bearing fit | Shaft `k5`/`k6`, housing `H7` | Verify against bearing catalog |
| Sliding/float bearing fit | Shaft `g6`/`h6`, housing `H7` | Allows axial thermal expansion |
| GT2 / HTD3M belt wrap | `≥ 120°` on drive pinion | Include `±3–5 mm` tension slot |
| Thread engagement in hub | `≥ 1.0D` steel, `≥ 1.5–2.0D` Al | Check radial key/screw wall |
