# Domain Profile: Battery Packs, Energy Storage & BMS Housings

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Cell Retention, Pitch & Swelling
- Space cylindrical cells (`18650`: `Ø18.4 × 65.2 mm`; `21700`: `Ø21.4 × 70.3 mm`) with **positive air/holder ligament `≥ 1.0–2.0 mm`** (`19.5–20.5 mm` pitch for 18650, `22.5–23.5 mm` for 21700) to ease assembly, accommodate shrink-wrap tolerance, and allow airflow/thermal barriers.
- For prismatic `LiFePO4` / pouch cells, design controlled **compression end-plates with compliant foam pads** (`0.5–1.5 mm` per cell) that absorb breathing/swelling without bursting the enclosure.
- Secure packs against shock/vibration with zero direct metallic clamping against thin bare cell cans.

## Electrical Isolation, Busbars & Creepage
- Maintain **dielectric barriers (`FR-4`, Nomex, fishpaper, or `PC-FR` walls)** between series groups and high-voltage busbars; never rely on bare paint or anodizing alone for primary insulation.
- Verify **clearance and creepage** distances (reference `IEC 62619` / `IEC 60664-1`) for pack voltage, pollution degree, and condensation risk; recess all high-current terminals behind finger-safe shrouds (`IP2X`).
- Add strain relief on BMS balance leads so vibration never fatigues solder/crimp joints.

## Thermal Runaway, Flame Retardancy & Venting
- Specify **flame-retardant `UL94 V-0` materials** (`PC-FR`, `PA6-FR`, `FR-4`, steel, or aluminum) for enclosures and cell dividers — avoid flammable `PLA`/`PETG`/`ABS` inside high-energy packs.
- Provide **unobstructed pressure-relief/vent channels** directed away from occupants and adjacent flammable electronics; keep BMS NTC thermistors seated directly on cell bodies with consistent pad contact.

## Quick Metric Reference (Li-ion / LiFePO4)
| Feature / Cell | Typical Value | Notes |
|---|---|---|
| `18650` holder bore / pitch | `Ø18.5–18.6 mm` / `19.5–20.5 mm` | Accounts for PVC shrink-wrap |
| `21700` holder bore / pitch | `Ø21.5–21.6 mm` / `22.5–23.5 mm` | Allow thermal barrier web |
| Busbar isolation barrier | `≥ 0.5–1.0 mm` `FR-4` / `PC-FR` | Separate adjacent series groups |
| Enclosure flammability | `UL94 V-0` or metal housing | Avoid bare `PLA`/`ABS` |
| Terminal finger safety | `IP2X` recessed shrouds | Insulated tool access to bolts |
| Pack environmental seal | `IP65–IP67` + ePTFE breather | Equalizes thermal pressure |
