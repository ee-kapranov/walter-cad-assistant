# Domain Profile: RF Modules, Antennas & Telecom Enclosures

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## RF-Transparent Radomes & Material Rule
- **Strict prohibition:** Never place **carbon-fiber filaments (`PA-CF`, `PETG-CF`, CF plate)**, metallic pigments, or conductive metal fasteners inside an antenna's near-field or radome window — carbon fiber is conductive and severely attenuates or detunes RF signals.
- Use **RF-transparent, low-loss UV-stable dielectrics**: **`ASA`**, **`PC`**, **`ABS`**, **`PTFE`**, **`PE`**, or unpainted **fiberglass (G10/FR-4)**.
- Keep **radome wall thickness uniform** (`1.5–3.0 mm` typical) with smooth constant spacing from patch/dipole elements (`λ/4` or tuned vendor clearance) to minimize dielectric detuning and reflections.

## Outdoor Sealing, Mast Clamps & Connectors
- Target **`IP66–IP67`** with continuous perimeter O-ring/gasket grooves (`15–30%` squeeze) and a hydrophobic **`ePTFE` pressure-equalization breather** to prevent internal condensation on thermal cycles.
- Cut **anti-rotation D-flats** for bulkhead RF connectors (`SMA`: `Ø6.35 mm` / `6.5 mm` D-flat; `N-type`: `Ø15.9–16.2 mm` D-flat) and shield exposed outdoor coax joins for self-amalgamating tape/boot access.
- Size mast/pole U-bolt clamps for standard outdoor diameters (`Ø32–60 mm`) with slotted alignment and galvanic isolation between aluminum brackets and galvanized steel masts.

## Lightning Protection & Grounding
- Provide an external **unmasked stainless/brass grounding lug (`M6`/`M8`)** bonded electrically to the metal chassis/surge arrestor, plus drip loops below connector bulkheads.

## Quick Metric Reference (RF / Telecom)
| Feature / Standard | Typical Value | Notes |
|---|---|---|
| RF-transparent radome polymers | `ASA`, `PC`, `PTFE`, fiberglass | **Never** use CF or metallic paint |
| Uniform radome wall | `1.5–3.0 mm` (no thick ribs) | Minimizes beam distortion/detuning |
| `SMA` bulkhead cutout | `Ø6.5 mm` (with `5.7 mm` D-flat) | Add wrench swing clearance |
| `N-type` bulkhead cutout | `Ø16.2 mm` (with `15.0 mm` D-flat) | Weatherproof boot room required |
| Outdoor enclosure seal | `IP67` + `ePTFE` breather | Continuous O-ring, drip loops |
| Typical pole-mount range | `Ø32–60 mm` mast OD | Galvanically isolate `Al` / steel |
