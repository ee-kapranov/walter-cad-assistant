# Domain Profile: Rail Transport & Rolling Stock Hardware

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Shock & Vibration Durability (`EN 61373`)
- Rolling-stock components face continuous track-induced random vibration, coupling shocks, and thermal cycling over multi-decade service lives (`EN 61373` categories for carbody, bogie, and axle-mounted gear).
- Keep bracket first natural frequencies clear of excitation bands, avoid cantilevered heavy masses, and use generous fatigue fillets (`R ≥ 3–5 mm`) at load transitions.
- Specify **positive mechanical locking** on every structural fastener: **`Nord-Lock` wedge-locking washers**, **`DIN 980` / `ISO 7042` all-metal prevailing-torque nuts**, or castle nuts with cotter pins — never rely solely on flat split washers.

## Fire, Smoke & Toxicity Compliance (`EN 45545-2`)
- Interior and under-car polymer components must meet **`EN 45545-2` hazard levels (HL1–HL3)** for flammability, smoke density, and toxicity.
- Reject standard consumer `PLA`, `PETG`, `ABS`, and untreated `PA` for certified rail installations; prefer **aluminum, stainless steel, powder-coated steel, or certified FR grades** (phenolic/glass composites, `PC-FR`, `PEEK`, `PA66-FR`).

## Environmental Sealing & Winter Corrosion
- Design underbody enclosures for **high-pressure washdowns, brake dust, ballast impact, and de-icing salts (`IP65–IP67`)** using `316L`/`A4-80` stainless or coated `S355` steel with galvanic isolation.
- Apply torque-witness paint marks on safety-critical joints and provide clear inspection/socket access for depot maintenance.

## Quick Metric Reference (Rail / EN)
| Standard / Requirement | Baseline | Notes |
|---|---|---|
| Vibration / shock qualification | `EN 61373` | Cat. 1 (carbody), 2 (bogie), 3 (axle) |
| Fire / smoke / toxicity | `EN 45545-2` (HL1–HL3) | Metals or certified FR polymers |
| Fastener locking | `Nord-Lock` / `DIN 980` | Mandatory positive anti-backout |
| Structural fastener class | ISO 898-1 `8.8` / `10.9` | Add torque-stripe inspection area |
| Underbody ingress target | `IP65–IP67` + ballast guard | `316L` / coated `S355` against salt |
| Fatigue fillet transitions | `R ≥ 3–5 mm` | Avoid sharp weld/corner notches |
