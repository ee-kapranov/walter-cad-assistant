# Domain Profile: Sheet-Metal Enclosures & 19" Server Racks

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Standard 19" Rack Geometry (`IEC 60297`)
- Follow **`IEC 60297` / `DIN 41494`** rack dimensions strictly:
  - Panel width: **`482.6 mm` (`19"`)**; chassis body clearance **`≤ 445–450 mm`** between vertical rails.
  - Vertical mounting hole pitch center-to-center: **`465.1 mm`**.
  - Rack unit height: **`1U = 44.45 mm`** (panel height `n × 44.45 − 0.8 mm` clearance gap so adjacent units never bind).
  - Cage-nut square holes: **`9.5 × 9.5 mm`** for `M6` (or `M5`) cage nuts.
- Support heavy chassis (`> 10–15 kg`) on side rack slides or rear ears — never hang deep power supplies or servers solely from thin front rack ears.

## Internal Rails, PEM Hardware & Grounding
- Include mounting patterns for **`35 mm` DIN rails**, perforated backplates, and **self-clinching PEM nuts/studs/standoffs** (`M3–M6`, edge distance per datasheet).
- Provide dedicated **unmasked protective earth (`PE`) grounding studs** on both body and hinged door (with braided ground strap loop) so powder coating never isolates metal panels.

## Doors, EMI Sealing, Airflow & Flat Patterns
- Fold inward box lips/returns around door openings to boost rigidity and seat **EMI/IP compressible gaskets** cleanly; keep door hinge pin clear of adjacent rack units.
- Plan front-to-back or bottom-to-top forced airflow with replaceable dust-filter frames, and validate every bent flange with `unfold_sheetmetal` + DXF closure check before releasing to Laserhub/UA shops.

## Quick Metric Reference (`IEC 60297` / SheetMetal)
| Feature / Standard | Exact Value | Notes |
|---|---|---|
| `19"` front panel width | `482.6 mm` | Max chassis width `≤ 450 mm` |
| Rack rail hole pitch (H) | `465.1 mm` center-to-center | `9.5 × 9.5 mm` cage-nut holes |
| `1U` vertical height | `44.45 mm` | Subtract `~0.8 mm` panel clearance |
| Ear material thickness | `1.5–2.0 mm` steel / `2.5–3.0 mm` Al | Add return flange for heavy units |
| Door ground strap stud | `M5`/`M6` unmasked welded/PEM stud | Mask before powder coating |
| Typical sheet-metal tolerances | `±0.3 mm` linear, `±1°` bend | Allow `±0.5 mm` gasket squeeze |
