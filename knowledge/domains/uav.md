# Domain Profile: UAV (Unmanned Aerial Vehicles)

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Structural & Mass Budget
- Optimize **stiffness-to-weight** first: closed sections, triangulated ribs, and flanged pockets beat solid blocks.
- Keep center of gravity (CG) aligned with thrust line / FC stack center; budget fastener and adhesive mass explicitly.
- Route high-stress load paths (arm root -> central deck -> landing/payload hardpoints) continuously without abrupt cross-section steps.

## Vibration Isolation & Mounting
- Isolate flight controller / IMU / optical payloads from motor harmonics via soft silicone grommets or wire-rope isolators with controlled compression.
- Verify **first modal frequency** of motor arms and sensor brackets stays well clear of motor/propeller excitation bands (nominal BPF and 1x RPM harmonics).
- Use standard stack/motor interfaces where applicable:
  - FC/ESC stacks: `20×20 mm` (M2/M3) or `30.5×30.5 mm` (M3).
  - Motors: `12×12`, `16×16`, `19×19`, `25×25 mm` (check stator clearance & screw depth so bolts never pierce windings).
- Account for propeller sweep clearance (`+5–10 mm` radial margin to booms, antennas, and cables).

## Materials & Manufacturing
- **Carbon Fiber (CF) Plate:** Avoid out-of-plane delamination loads and unbushed bearing edges; use aluminum/steel clamp plates or flanged inserts at arm roots; minimum edge distance `≥ 2.0D`.
- **Aluminum (6061-T6 / 7075-T6):** Good for motor mounts, gimbals, and arm clamps; isolate bare CF–Al contact (anodize, thin G10/fiberglass shim, or wet sealant) to prevent galvanic corrosion.
- **PETG-CF / PA-CF (FDM):** Orient **layers parallel to primary tensile/bending load paths**; avoid Z-axis tension on snaps or arm roots. Increase hole clearance (`+0.15–0.25 mm`) or ream for tight fits.
- Use threadlocker (removable blue) on metal-to-metal threads and heat-set brass inserts or nyloc nuts for polymer joints under vibration.

## Inspection & Verification Priorities
- Check arm-root stress concentrations, prop-disc clearance, fastener thread engagement (`≥ 1.5D` steel, `≥ 2.0D` aluminum), and battery strap retention / sharp-edge protection.
- Flag battery/wire chafing edges; require `R ≥ 1.0 mm` chamfers or grommets at cable pass-throughs.

## Quick Metric Reference (ISO / EN)
| Interface / Parameter | Typical Value | Notes |
|---|---|---|
| FC/ESC mounting patterns | `20×20 mm` (M2/M3), `30.5×30.5 mm` (M3) | Silicone grommet isolation |
| Motor bolt circles | `12×12`, `16×16`, `19×19`, `25×25 mm` | Verify stator winding screw depth |
| Prop-tip radial clearance | `≥ 5–10 mm` | To arms, masts, antennas, cables |
| CF plate edge distance | `≥ 2.0D` (`2.5D` bearing-critical) | Use metal clamp plates / bushings |
| Fastener grade / retention | `10.9`/`12.9` steel or `Ti-6Al-4V` + blue locker | Nyloc DIN 985 on vibration joints |
| Printed arm/mount orientation | Layers parallel to bend/tension axis | Avoid Z-tension on snaps/roots |
