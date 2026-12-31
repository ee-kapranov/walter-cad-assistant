# Domain Profile: Assistive & Accessibility Devices

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Human Factors, Low Force & Grip Ergonomics
- Design controls, levers, and handles for **low actuation force** and users with reduced dexterity or grip strength — favor large-radius rounded handles (`Ø25–40 mm`), lever arms over twist knobs, and high-contrast tactile indexing.
- Size openings and pull rings for full finger/thumb hooks (`≥ 25–30 mm` clear width) so fine pinch grip is never required.
- Prevent accidental snagging on wheelchairs, clothing, or tubing by recessing fasteners and keeping exterior silhouettes smooth.

## Individual Parametric Fit (`App::VarSet`)
- Capture user-specific anthropometric measurements (wrist/palm width, finger span, armrest rail OD, tube clamp diameter) as named `App::VarSet` parameters so custom-fitted iterations update without breaking sketches.
- Add comfortable **adjustment slots or modular spacer pads** rather than rigid single-size locks.

## Skin Safety, Hygiene & Materials
- Round **all** skin-contact edges generously (`R ≥ 3.0 mm`), eliminate seam steps or rough FDM overhangs on contact faces, and eliminate pinch gaps (`< 5 mm` closed or `> 25 mm` open).
- Select skin-safe, wipe-clean materials tolerant to soap, alcohol wipes, and sweat: `PA12`, `PETG`, medical/platinum silicone, `TPU` contact cuffs, `316L` stainless, or anodized aluminum.

## Safety & Clinical Boundary
- W.A.L.T.E.R. supports ergonomic geometry and preliminary structural review only. **Load-bearing mobility aids, prosthetics, orthotics, and clinical devices** require review and validation by a licensed clinician, prosthetist, or regulatory engineer before human use.

## Quick Metric Reference (Ergonomics / Safety)
| Parameter | Baseline | Notes |
|---|---|---|
| Comfortable grip diameter | `Ø25–40 mm` | Rounded/oval with `TPU` texture |
| Finger/loop pull opening | `≥ 25–30 mm` width | Avoids fine pinch grip |
| Skin-contact edge radius | `R ≥ 3.0 mm` | Deburr/sand FDM seams smooth |
| Pinch-point safe clearance | `< 5 mm` or `> 25 mm` | Across full hinge/lever travel |
| Structural safety factor | `SF ≥ 3–4×` user peak load | Orient FDM layers along load |
| Cleanable materials | `PA12`, `PETG`, `316L`, silicone | Avoid porous bare `PLA` |
