# Domain Profile: Home, Domestic Fixtures & Everyday Utility Parts

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Wall Mounting & Substrate Loads
- Match mounting holes and anchor spacing to real home substrates:
  - **Brick / concrete:** EU expansion plugs `Ø6 / Ø8 / Ø10 mm` (keep edge distance to masonry edge conservative).
  - **Drywall / gypsum board:** cavity anchors/toggles with wide bearing flanges; avoid high pull-out cantilevers on single drywall anchors.
  - **Wood studs / framing:** countersunk wood screws `3.5–5.0 mm` with pilot holes.
- Use **slotted mounting holes** or **keyhole slots** to absorb uneven domestic walls and hand-drill alignment drift (`±1.5–3.0 mm`).
- Apply a generous safety factor (**`SF ≥ 3–4×`**) for overhead shelves, coat hooks, TV/appliance mounts, or hanging loads, and orient FDM layer lines so shear/peel loads never pull across Z seams.

## Wet Zones, Kitchens & Hygiene
- In bathrooms, kitchens, balconies, and sunlit windowsills, select moisture/UV/detergent-resistant materials (**`PETG`**, **`ASA`**, **`PA12`**, **`304`/`316L` stainless**, anodized aluminum) rather than bare `PLA` (warps in warm sunlight and creeps under shelf/hook loads).
- Eliminate blind water-trapping pockets and sharp dirt-collecting corners; add smooth cleanable radii and positive drain holes on soap dishes, planters, and shower caddies.
- **Food-contact boundary:** raw porous FDM prints harbor bacteria in layer lines — explicitly flag food-contact parts as requiring food-safe certified sealing, FDA/EU-10/2011 compliant materials, or non-porous injection-molded/stainless alternatives.

## Safety & Ergonomics
- Round all exposed domestic touch edges (`R ≥ 2–3 mm`) to prevent bumps, clothing snags, and injury around children and pets.
- Eliminate **pinch points and entrapment gaps** on folding/sliding fixtures (keep clearances safely closed `< 5 mm` or openly clear `> 25 mm`).
- Add recessed seats for **non-marring TPU, silicone, or felt pads** on feet, clamps, and wall bumpers to protect floors, tile, and painted furniture.

## Repairability & Common Hardware
- Standardize on widely available EU hardware-store fasteners: metric `M3–M6` bolts with captive `DIN 934` hex nuts (or brass heat-set inserts for frequently disassembled joints) and standard `PZ2`/`TX20` wood screws `3.5–5.0 mm`.
- Design printable replacement parts with parametric `App::VarSet` clearances so minor home-appliance fit tweaks take seconds without remodeling.

## Quick Metric Reference (EU Domestic)
| Feature / Application | Baseline | Notes |
|---|---|---|
| Masonry / concrete wall plugs | `Ø6 / Ø8 / Ø10 mm` | Pair with `4–6 mm` wood/lag screws |
| Mounting slot tolerance | `±1.5–3.0 mm` slotted / keyhole | Absorbs uneven wall drilling |
| Overhead / hanging safety factor | `SF ≥ 3–4×` | Avoid Z-layer tension in FDM hooks |
| Exposed touch-edge radius | `R ≥ 2–3 mm` | Safe for bare hands & children |
| Indoor wet / sunny materials | `PETG`, `ASA`, `304`/`316L` | Avoid `PLA` for heat/creep/wet zones |
| Floor/wall protection pads | `0.5–1.5 mm` recessed pocket | Felt, silicone, or printed `TPU` |
