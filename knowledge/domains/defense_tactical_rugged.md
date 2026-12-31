# Domain Profile: Defense, Tactical & Ruggedized Field Equipment

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Ruggedization (`MIL-STD-810` Class) & Environmental Sealing
- Design enclosures, mounts, and carry frames to survive **repeated drops, transport vibration, sand/dust, rain, immersion (`IP67`), and wide temperature swings (`−40 °C` to `+70 °C`)**.
- Recess vulnerable connectors, toggle switches, antennas, and display bezels behind rigid **protective perimeter guard walls/bumpers** so flat drops never strike ports directly.
- Include pressure-equalization vents (hydrophobic `ePTFE` breather) on sealed transport cases subjected to altitude or rapid thermal swings.

## Gloved Field Ergonomics & Captive Hardware
- Size latches, rotary knobs, pull rings, and fasteners for **operation in heavy winter/tactical gloves** (`≥ 25–40 mm` clear grip/access spacing).
- Use **captive fasteners, quarter-turn Dzus/Camloc latches, or retained thumb-screws** wherever field opening is needed — zero loose nuts, washers, or screws that get lost in mud, snow, or darkness.
- Add asymmetric physical indexing so batteries, modules, and plugs seat accurately by touch alone without visual inspection.

## Finishes, Signature & Maintainability
- Specify **matte, non-reflective finishes** (Type III hardcoat anodize, matte powder coat, or Cerakote) and avoid shiny exposed stainless/chrome hardware on tactical exteriors.
- Standardize tool sizes across the entire unit (single hex/Torx driver or coin-slot) and verify `A4`/`316L` corrosion protection plus galvanic isolation against aluminum bodies.

## Quick Metric Reference (Rugged / Field)
| Parameter | Baseline | Notes |
|---|---|---|
| Operating temp envelope | `−40 °C` to `+70 °C` | Reject `PLA`/`PETG` for structural |
| Ingress / sealing target | `IP67` + `ePTFE` breather | Recessed `15–30%` squeeze O-ring |
| Gloved latch/knob clearance | `≥ 25–40 mm` spacing | Heavy-winter glove verification |
| Field-removable fasteners | Captive / quarter-turn | Zero loose drop-able hardware |
| Exterior surface finish | Matte hardcoat / Cerakote | Low glare; mask precision fits |
| Drop-bumper standoff | `≥ 5–10 mm` beyond ports | Protects connectors & switches |
