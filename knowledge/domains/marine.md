# Domain Profile: Marine & Subsea Hardware

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Galvanic Corrosion Prevention
- Never mate strongly dissimilar metals directly in seawater/salt spray without dielectric isolation:
  - **High-risk pairs:** bare Carbon Fiber + Aluminum, Stainless Steel (304/316) + Aluminum, Copper/Brass + Aluminum.
- Mitigate with anodized/hard-coat aluminum (note coating chips require care), polymer/PTFE/nylon insulating washers and sleeves, marine bedding compound, or zinc/aluminum sacrificial anodes where immersed.
- Prefer electrically compatible fastener pairs (e.g., 316L/A4-80 stainless with 316L, titanium with carbon fiber).

## Sealing, O-Rings & Pressure Housings
- Use **face or piston/bore O-ring seals** (EPDM/NBR/Viton as fluid-compatible) with controlled groove geometry:
  - Static axial/radial squeeze `15–30%`, groove fill `< 85%` (allow thermal/swell expansion), surface finish smooth (`Ra ≤ 0.8–1.6 µm` on sealing lands).
  - Avoid parting lines, print seams, or scratches crossing sealing lands; add lead-in chamfers (`15–30°`) so O-rings are not pinched during assembly.
- Include **double O-rings** (or backup rings) on high-pressure/subsea interfaces and pressure-test ports where feasible.

## Hydrostatic Loads & Pressure Resistance
- Check external pressure buckling as well as hoop/compressive stress on cylindrical/domed enclosures (`ΔP ≈ 0.1 MPa` per `10 m` seawater depth, plus safety factor).
- Keep ports and viewport clamps stiff and uniform; avoid flat large-area lids under deep submersion without ribbing or domed geometry.
- Account for buoyancy, trapped air pockets, and wet vs. dry weight in mounting hardware.

## Drainage, Crevices & Material Selection
- Eliminate blind water traps and tight unsealed metal-to-metal crevices (crevice corrosion risk for stainless steel in stagnant seawater). Provide positive drainage/weep holes in non-sealed fairings and brackets.
- **Preferred marine materials:**
  - Alloys: `5083`/`5052` (welded/sheet), `6061-T6` anodized (machined/protected), `316L` (A4) stainless, Titanium Grade 5 (critical/CF-mated).
  - Polymers (UV & salt-spray resistant): `ASA`, `PA12` (note moisture absorption swells tight tolerances!), `PEEK`, `POM/Delrin` (avoid bare `PLA`; protect `ABS`/`PETG` as appropriate for UV/immersion).
- Rinseability & anti-fouling clearance: keep serviceable fasteners accessible without trapping salt crystals.

## Quick Metric Reference (Seawater & Subsea)
| Parameter | Baseline | Notes |
|---|---|---|
| Hydrostatic pressure gradient | `ΔP ≈ 0.1 MPa / 10 m` | Check shell buckling + safety factor |
| O-ring static squeeze | `15–30%` | Radial or axial face seal |
| O-ring groove fill | `< 85%` | Allow elastomer swell/thermal expansion |
| Sealing land finish | `Ra ≤ 0.8–1.6 µm` | Zero parting lines/seams across seal |
| Lead-in chamfer | `15–30°` | Prevent O-ring pinching on assembly |
| Compatible fastener pairs | `316L`–`316L`, `Ti-6Al-4V`–`CF` | Isolate `Al` from `SS`/`CF`/`Brass` |
