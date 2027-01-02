# Domain Profile: Space Hardware & CubeSat Structures

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## CubeSat Envelope & Deployer Interfaces
- Strictly verify **CubeSat Design Specification (CDS)** outer envelopes (`1U`: `100.0 × 100.0 × 113.5 mm`; rail contact width `≥ 8.5 mm`, rail corner chamfer/radius per deployer spec, hard-anodized `7075-T6` or `6061-T6` sliding rails).
- Keep deployment-switch actuator pads, separation springs, and kill-switch plungers unobstructed with exact chamfer lead-ins and zero protruding screw heads along rail faces.
- Account for launch dispenser clearance and thermal distortion across orbital hot/cold extremes (`−40 °C` to `+85 °C`, wider on external solar faces).

## Vacuum, Outgassing & Virtual Leaks
- **Mandatory vented blind threaded holes:** every blind tapped hole must have a **vent channel or axial bottom vent hole (`Ø1.0–1.5 mm`)** (or vented screw slot) so trapped air escapes during ascent instead of creating slow **virtual leaks** that contaminate optics or cause arcing.
- Select **low-outgassing materials (`ASTM E595`: TML `< 1.0%`, CVCM `< 0.1%`)**: `6061-T6`, `7075-T6`, `Ti-6Al-4V`, `304/316L`, `PEEK`, `Vespel`, `PTFE`, `Kapton`. Avoid standard `PLA`, `PETG`, `ABS`, `PVC`, bare zinc/cadmium (whisker risk!), and uncertified RTV adhesives.

## Launch Vibration & Thermal Paths
- Stiffen primary brackets and PCBs so first modal frequency stays well above launch-vehicle modes (typically **`f1 > 100 Hz`** for stowed CubeSat subsystems).
- Design conductive **thermal straps/shunts** (`Al`/`Cu`) because vacuum eliminates convection — heat transfers only by conduction and radiation.
- Note boundary: `walter-fem` provides **linear static & modal checks**; random-vibration PSD, thermo-vacuum (TVAC), and qualification testing require dedicated aerospace tools.

## Quick Metric Reference (CubeSat / Vacuum)
| Parameter | Baseline | Notes |
|---|---|---|
| `1U` structural envelope | `100.0 × 100.0 × 113.5 mm` | Verify `2U`/`3U`/`6U` CDS spec |
| Rail contact surface | `≥ 8.5 mm` wide, hard-anodized | Zero protrusions along rails |
| Blind threaded hole venting | `Ø1.0–1.5 mm` vent or through-hole | Prevents vacuum virtual leaks |
| Outgassing limits (`ASTM E595`) | `TML < 1.0%`, `CVCM < 0.1%` | Reject zinc/cadmium & hobby plastics |
| Stowed first modal frequency | `f1 > 100 Hz` (typical target) | Verify via `walter-fem` modal run |
| Thermal path rule | Direct conduction / radiation | No convection in vacuum |
