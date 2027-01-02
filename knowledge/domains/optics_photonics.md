# Domain Profile: Optics, Photonics & Camera Assemblies

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Stress-Free Kinematic Mounting
- Never clamp optical glass, lenses, or mirrors directly against rigid metal ridges or set-screws — point loads induce **birefringence, wavefront distortion, and cracking**.
- Use **3-point kinematic contact (Kelvin/Maxwell)** for precision mirror/stage alignment, and elastomeric O-rings, PTFE spacers, or threaded retainer rings with compliant preload for lenses.
- Maintain positive radial thermal clearance around glass elements so differential contraction at cold temperatures never crushes the lens rim.

## Stray-Light Control & Surface Finish
- Specify **matte black anodizing** (or optical black paint/flocking) inside lens tubes, hoods, and baffles; avoid glossy bare machined aluminum near the optical path.
- Add angled knife-edge **stray-light baffles** inside tubes to trap off-axis reflections before they hit the sensor.
- Keep adhesive vents or purge paths out of the imaging beam to prevent outgassing fog on coated optics.

## Thermal Stability & Alignment
- Account for focus shift from housing thermal expansion (`ΔL = α · L · ΔT`): aluminum (`23 ppm/K`) drifts roughly twice as fast as steel (`11–12 ppm/K`) and far faster than `Invar` (`1.2 ppm/K`).
- Pin optical datums symmetrically about the optical axis (metering rods or centered flanges) and include shimming/focus-travel margins (`±0.2–0.5 mm`).

## Quick Metric Reference (Optical Standards)
| Interface / Standard | Key Dimension / Thread | Notes |
|---|---|---|
| C-mount / CS-mount | `1"-32 UN`, FFD `17.526` / `12.526 mm` | Check back-focus clearance |
| Board-lens S-mount | `M12 × 0.5` | Common compact machine vision |
| T-mount / M42 optical | `M42 × 0.75` / `M42 × 1.0` | Check flange focal distance |
| Thorlabs-class lens tube | `SM1` (`1.035"-40 UN`) | Fine pitch for smooth focus |
| Lens-to-bore radial gap | `0.05–0.15 mm` (room temp) | Increase for wide `ΔT` glass/Al |
| Internal stray-light finish | Matte black anodize | Knife-edge baffles at tube walls |
