# Domain Profile: Wearables, Body/Helmet Mounts & Exoskeletons

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Anthropometry & Pressure Distribution
- Human bodies are soft and curved — **never seat rigid flat brackets or narrow edges against bony landmarks** (brow, collarbone, wrist ulna, shin). Use broad, contoured bearing pads (`R ≥ 15–30 mm` or anatomic scan loft) lined with breathable foam/silicone to spread loads evenly.
- Drive strap widths, curvature radii, and pivot spans from **`App::VarSet` parameters** covering target percentile ranges (typically `5th–95th` adult) with smooth quick-adjust slots or ratchets.

## Mass Budget, Breakaway Safety & Snagging
- Every gram worn on the **head, helmet, or distal wrist** multiplies fatigue and neck/joint torque — keep CG tight against the skull/limb axis and minimize cantilevered lever arms.
- Include **engineered breakaway clips / shear pins** on helmet, neck, or lanyard mounts where snagging could injure the wearer in a fall or emergency.
- Keep exterior surfaces low-profile and snag-free with all fasteners flush/recessed away from skin and hair (no exposed screw threads or pinching hinges).

## Sweat, Skin Safety & Environmental Resistance
- Choose **hypoallergenic, sweat-, skin-oil-, and sunscreen-resistant materials**: `PA12` (MJF/SLS, vapor-smoothed optional), `ASA`, platinum-cured silicone, `TPU` liners, `316L` stainless, or `Ti-6Al-4V`. Avoid bare `PLA` (body-heat creep + brittle sweat cracking) and bare nickel/brass on prolonged skin contact (allergy risk).

## Quick Metric Reference (Wearables / Ergonomics)
| Feature / Parameter | Baseline | Notes |
|---|---|---|
| Contact-pad edge radius | `R ≥ 15–30 mm` contoured | Distributes force off bone |
| Webbing strap slot widths | `20 / 25 / 38 / 50 mm` (+`1 mm`) | Fillet slot edges `R ≥ 1.0 mm` |
| Skin-contact safe materials | `PA12`, silicone, `316L`, `Ti` | Avoid bare nickel, brass, `PLA` |
| CG offset (head/helmet) | Minimize lever arm to skull | Balance rear battery/counterweight |
| Emergency snag protection | Breakaway clip / shear tab | Prevents neck/limb entrapment |
| Enclosure seal target | `IP65–IP68` (sweat & rain) | Seamless rounded housing |
