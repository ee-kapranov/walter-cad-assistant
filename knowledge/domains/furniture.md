# Domain Profile: Furniture, Cabinetry & Wood/Metal Joinery

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Structural Loads & Ergonomics
- Check bending deflection on shelves, tabletops, and seating rails under realistic service loads plus **racking/diagonal bracing** against lateral sway (reference EN 12520 seating, EN 12521 tables, EN 14749 storage units as applicable).
- Include **anti-tip wall anchoring** provisions for tall cabinets and shelving units (`height / depth > 4` or freestanding units holding drawers).
- Add adjustable leveling feet (`M6`/`M8`/`M10` T-nuts or threaded inserts) to compensate uneven floors without stressing frame joints.

## Sheet & Timber Materials
- Size slots, mortises, and fasteners around real metric EU/UA stock: birch plywood (`12 / 15 / 18 / 21 mm`), MDF, chipboard/LDSP (`16 / 18 mm`), and square/rectangular steel tube frames (`20×20`, `25×25`, `40×20 mm`).
- **Solid wood seasonal movement:** allow cross-grain expansion (`±2–4 mm` over `500 mm` width) using **slotted screw holes**, figure-8 fasteners, or Z-clips — never rigidly bolt wide solid tabletops across steel aprons.
- Account for sheet thickness tolerance (`±0.3–0.5 mm` on plywood/MDF) in interlocking CNC joints.

## Joinery & Hardware (Euro 32 mm System)
- Follow the **32 mm Euro-system** pitch (`32 mm` hole spacing, `37 mm` front setback, `Ø5 mm` shelf-pin / Euro-screw bores) for modular EU/UA cabinetry hardware.
- Standard knock-down joinery: Minifix/cam locks (`Ø15 mm` housing), Confirmat screws (`5×50` / `7×50 mm`), fluted wooden dowels (`Ø8×30–40 mm`), concealed cup hinges (`Ø35 mm` cup), and ball-bearing drawer slides (`12.7 mm` clearance per side).
- For CNC-cut interlocking plywood/MDF panels, add **dogbone or T-bone corner reliefs** matching the router bit radius (typically `R3.0–3.2 mm` for a `6 mm` cutter) so square tenons seat fully.

## Surface & Safety
- Deduct **edge banding thickness** (`0.4 / 1.0 / 2.0 mm` ABS/PVC/veneer) from raw cut panel dimensions before finalizing CNC nesting or DXF exports.
- Break sharp exposed corners (`R ≥ 2–3 mm` on wood/plywood, chamfer/cap all open steel tube ends), avoid finger-pinch gaps between moving doors/drawers, and recess underside hardware cleanly.

## Quick Metric Reference (EU / DIN / EN)
| Feature / Standard | Typical Value | Notes |
|---|---|---|
| Euro-system hole pitch / setback | `32 mm` / `37 mm` (`Ø5 mm`) | Compatible with EU hinges & slides |
| Concealed hinge cup bore | `Ø35 mm` × `12–13 mm` deep | Edge offset `3–5 mm` (verify datasheet) |
| Drawer slide side clearance | `12.7 mm` per side | Standard telescopic ball-bearing rail |
| Sheet panel stock | `12 / 15 / 16 / 18 / 21 mm` | Measure actual batch before CNC cut |
| ABS edge-band deduction | `0.4 / 1.0 / 2.0 mm` per edge | Subtract from final finished size |
| Confirmat / dowel joinery | `5×50` or `7×50 mm` / `Ø8 mm` | Pre-drill stepped pilot holes |
| CNC plywood slot relief | Dogbone `R ≥ cutter radius` | Typical `Ø6 mm` bit (`R3.0–3.2 mm`) |
