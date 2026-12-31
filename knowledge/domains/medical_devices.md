# Domain Profile: Medical Devices & Clinical Equipment

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Biocompatibility & Material Selection
- Specify traceable, biocompatible materials aligned with **ISO 10993** evaluations: `316L` (`EN 1.4404`) stainless steel, `Ti-6Al-4V` (Grade 5), `PEEK`, medical-grade `PP`/`PC`, and platinum-cured silicone.
- Avoid uncertified consumer FDM prints, bare brass (lead content), copper, or unsealed porous surfaces in direct patient-contact or fluid-path zones.
- Document material lot/certificate requirements explicitly on drawings and in `walter_docs/DECISIONS.md`.

## Sterilization & Cleanability
- Design reusable hardware for repeated **steam autoclave (`121–134 °C`, saturated steam)**, EtO, or aggressive disinfectant wipe-downs (`70%` IPA, hydrogen peroxide, bleach).
- Reject `PLA`, `PETG`, and `ABS` for autoclave components; prefer metals, `PEEK`, `PPSU`, or validated autoclavable resins.
- Eliminate blind crevices, exposed threads, and sharp internal corners (`R ≥ 2–3 mm`) where biofilm or organic residue accumulates.

## Ergonomics, Safety & Sealing
- Round all patient- and clinician-contact edges (`R ≥ 2–3 mm`), prevent pinch points, and ensure gloved operability for latches, buttons, and connectors.
- Use sealed O-ring or overmolded gasket interfaces (`15–30%` squeeze, `Ra ≤ 0.8–1.6 µm`) around electronics to tolerate routine washdowns (`IP65–IP67`).

## Regulatory Boundary
- W.A.L.T.E.R. assists with CAD geometry, preliminary DFM, and linear static/modal FEM only. **Final ISO 13485 design controls, EU MDR classification, biocompatibility testing, sterilization validation, and risk management (ISO 14971)** must be completed by qualified regulatory engineers.

## Quick Metric Reference (ISO / EN)
| Parameter | Baseline | Notes |
|---|---|---|
| Steam autoclave cycle | `121–134 °C` saturated steam | Reject `PLA`/`PETG`/`ABS` |
| Preferred alloys | `316L` (`1.4404`), `Ti-6Al-4V` | Passivate stainless after machining |
| Preferred polymers | `PEEK`, `PPSU`, medical `PC`/`PP` | Verify ISO 10993 certificates |
| Cleanable internal radius | `R ≥ 2.0–3.0 mm` | Avoid sharp biofilm traps |
| Touch-surface finish | `Ra ≤ 0.8–1.6 µm` | Seamless transitions across joints |
| Washdown seal target | `IP65–IP67` | Continuous captive elastomer |
