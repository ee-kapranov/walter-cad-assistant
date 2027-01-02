# Domain Profile: Drones, FPV & UAV Payload Systems

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Gimbal Balance & Vibration Isolation
- Align camera/sensor **center of gravity (CG) strictly on the intersection of pitch, roll, and yaw axes** so gimbal motors hold static poses with minimal torque and heat.
- Decouple optical payloads from motor/propeller harmonics (high-frequency "jello") using tuned silicone damping balls or **wire-rope isolators** with controlled compression and mass loading.
- Separate soft-isolated payload decks from hard structural airframes with **`≥ 3–5 mm` sway clearance** so isolators never bottom out on hard maneuvers or contact rigid wires (which bridge vibration across the damper).

## Quick-Release Payloads & Redundant Retention
- Design dovetail, bayonet, or spring-latch payload mounts with **tapered zero-play clamping** plus a **secondary positive safety pin / locking collar** so vibration cannot release expensive optics or batteries in flight.
- Route servo-actuated release hooks with smooth low-friction pins (`304`/`Ti` shaft in `POM`/`PTFE` bushing), rounded anti-snag guides, and balanced geometry so heavy loads do not jam the servo horn.

## Cable Slacks, Thermal & EMC
- Leave compliant fine-wire service loops across gimbal axes so stiff insulation never fights brushless gimbal motors.
- Shield sensitive analog/digital video and GPS leads from high-current ESC paths; keep printed payload housings in **`PA-CF`, `PETG-CF`, or `ASA`** (layers parallel to primary load), keeping RF antennas clear of conductive carbon-fiber plates.

## Quick Metric Reference (Payload / Gimbal)
| Feature / Interface | Baseline | Notes |
|---|---|---|
| CG-to-axis offset (gimbal) | `< 1–2 mm` balanced | Include cables & lens hood |
| Isolator sway gap | `≥ 3–5 mm` all axes | Prevent damper bridging by wires |
| Payload lock redundancy | Primary clamp + safety pin | Zero vibration-release path |
| Release pin bearing pair | `304`/`Ti` pin in `POM`/`PTFE` | Smooth release under full load |
| Antenna-to-CF clearance | Keep clear of CF shielding | Use `ASA`/`PA12` radome zones |
| Fastener threadlocker | Blue removable / `DIN 985` | Never use loose metal-on-metal |
