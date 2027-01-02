# Domain Profile: CNC Machines, Gantries & 3D Printers

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Linear Motion & Datum Shoulders
- Seat linear profile rails (`MGN12`, `MGN15`, `HGR20`) against **machined reference datum shoulders** (`0.5–1.0 mm` chamfer/relief at inner corner so rail corner never rides the fillet) to guarantee straightness and repeatability under cutting/acceleration forces.
- Pair **ballscrews (`SFU1605`/`SFU1610`)** with a **fixed angular-contact bearing block (`BK12`)** at the driven end and a **radially floating bearing block (`BF12`)** at the opposite end to absorb axial thermal growth without buckling.
- Provide thin shimming/adjustment clearance on secondary parallel rails and gantry uprights to square X/Y/Z axes accurately.

## Stepper Motors & Frame Stiffness
- Use exact standard motor mounts: **`NEMA 17`** (`31.0 × 31.0 mm` `M3` pitch, `Ø22.0 mm` pilot boss) and **`NEMA 23`** (`47.14 × 47.14 mm` `M5` pitch, `Ø38.1 mm` pilot boss), leaving slotted tension travel for belts (`±3–5 mm`).
- Prioritize **torsional stiffness over raw mass** on moving gantries (`hollow square/extruded beams`, triangulated corner plates) so accelerations do not induce ringing or chatter.

## Heated Bed & Thermal Expansion
- Mount heated build plates (`100–120 °C`) using **3-point kinematic supports** (one fixed anchor + two radial-float slots/springs) so aluminum plates expand freely in XY without warping into a dome.
- Keep printed motion-frame parts near heated chambers/beds in **`ABS`, `ASA`, `PC`, or `PA-CF`** (never `PLA`, which creeps under belt tension above `45–50 °C`).

## Quick Metric Reference (Motion / CNC / 3DP)
| Component / Standard | Key Dimension | Notes |
|---|---|---|
| `NEMA 17` mount | `31.0 × 31.0 mm` (`M3`), `Ø22.0` pilot | Add `0.2 mm` pilot clearance |
| `NEMA 23` mount | `47.14 × 47.14 mm` (`M5`), `Ø38.1` pilot | Rigid Al plate `≥ 6–8 mm` |
| `MGN12` / `MGN15` rail | `12 mm` / `15 mm` width (`M3` pitch `25/40`) | Corner relief at datum shoulder |
| `HGR20` heavy rail | `20 mm` width (`M5` pitch `60 mm`) | Ground reference edge required |
| `SFU1605` screw supports | `BK12` fixed + `BF12` floating | Align axis within `≤ 0.05 mm` |
| Heated-bed mounting | 3-point kinematic / slotted | Prevents thermal doming |
