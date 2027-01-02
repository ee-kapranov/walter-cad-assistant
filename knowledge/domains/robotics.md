# Domain Profile: Robotics & Mechanisms

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Backlash, Fits & Clearances
- Control lost motion at joints with zero-play hubs, clamped keys, taper locks, or split-collar clamps; avoid plain set-screws on flat-less round shafts for precision axes.
- Use standard ISO bearing fits (verify against supplier datasheet for actual bearing class):
  - Rotating inner ring / stationary housing: shaft `k5`/`k6` (light press/transition), housing `H7` (sliding/locating).
  - Rotating outer ring / stationary shaft: shaft `g6`/`h6`, housing `M7`/`N7`.
  - Add axial retention (circlips, locknuts, or stepped shoulders) with explicit thermal-expansion float on the non-locating bearing.
- Maintain explicit running clearances on sliding/printed mates (`0.2–0.4 mm` radial FDM, tighter for machined/remed bushings).

## Kinematic Limits & Collision Envelopes
- Define **hard mechanical end-stops** inside soft software limits so runaway joints cannot shear wiring or smash actuators.
- Check swept self-collision envelopes across full joint travel (`min` to `max` angles), not just the zero/home pose.
- Align actuator output axes, encoder mounts, and belt/gear center distances with parametric `App::VarSet` expressions (`center_distance = m * (z1 + z2) / 2` for spur gears).

## Cable Routing & Harnessing
- Route cables through hollow shafts or joint-center drag chains to minimize flexing radius changes.
- Respect minimum dynamic bend radius (`≥ 6–10×` cable OD for continuous-flex harness, higher for shielded coaxial/USB/Ethernet).
- Provide strain relief **on both sides** of every moving joint; chamfer or grommet all pass-through edges (`R ≥ 1.0 mm`).

## Simulation & Export Readiness (URDF / SRDF / MJCF)
- Name joints, links, and `LCS` coordinate frames consistently before exporting via `walter-drafter` (`export_robotics_model`).
- Ensure right-handed frames, accurate joint axis directions, realistic mass/inertia tensors (assign correct material densities), and simplified collision primitives where simulation speed matters.
- Include explicit joint effort, velocity, and lower/upper position limits in project memory (`walter_docs/DECISIONS.md`).

## Quick Metric Reference (ISO 286 / Gears / Cables)
| Interface / Feature | Recommended Baseline | Notes |
|---|---|---|
| Bearing seat (rotating inner) | Shaft `k5`/`k6`, housing `H7` | Float non-locating outer ring |
| Bearing seat (rotating outer) | Shaft `g6`/`h6`, housing `M7`/`N7` | Positive axial shoulder/circlip |
| Locating dowel pins | Round pin + diamond pin/slot | Prevents dual-pin over-constraint |
| Spur gear center distance | `a = m × (z1 + z2) / 2` | Drive via `App::VarSet` expression |
| FDM sliding mate clearance | `0.30–0.50 mm` diametral | Test coupon before production |
| Continuous-flex cable bend | `R ≥ 6–10×` cable OD | Strain-relief both sides of joint |
