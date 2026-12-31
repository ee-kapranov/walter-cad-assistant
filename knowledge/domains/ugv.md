# Domain Profile: UGV (Unmanned Ground Vehicles)

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Shock, Impact & Load Paths
- Design chassis, suspension arms, and bumpers for **peak shock/drop loads**, not just static curb weight (typical impact factor 3–5× static on hard landings, higher for high-speed tracked/wheeled platforms).
- Keep load paths continuous across welded/bolted gussets; avoid cantilevered gearbox/motor mounts without rear support or shear shoulders.
- Use shear pins, shoulder bolts, or dowel pins on high-torque suspension/drive pivots so bolts clamp rather than carry bending/shear across threads.

## Environmental Sealing (IP Protection)
- Target **IP54–IP67** depending on mission: continuous perimeter O-ring or flat-gasket grooves with defined compression (`15–30%` elastomeric squeeze, proper gland fill `< 85%`).
- Prefer captive gaskets, staggered screw pitch to prevent flange bowing, and rigid lid ribs around seals.
- Specify cable glands or sealed circular connectors (with flat sealing lands) rather than bare grommets on splash/submersion zones.
- Include pressure-equalization vents (hydrophobic ePTFE breather) on sealed electronics bays exposed to thermal cycling.

## Ground Clearance & Drive Protection
- Maximize belly clearance and chamfer skid plates / leading edges (`≤ 30°` approach angle) to deflect rocks and curbs without snagging.
- Shield exposed belts, chains, encoders, and motor leads from mud, gravel, and tall vegetation.
- Protect vulnerable connectors behind recessed guard walls or low-profile right-angle strain reliefs.

## Field Serviceability & Maintenance
- Design for **single-tool field swaps** (standardized metric hex/Torx fasteners; avoid mixed imperial/metric hardware).
- Ensure straight-line wrench/driver access without removing unrelated subassemblies; captive nuts or threaded inserts for frequently opened hatches.
- Provide dedicated tie-down points, lifting handles sized for gloved hands, and clean drainage channels so mud/water does not pool around bearings or fasteners.
- Validate fastener retention (nyloc nuts, Nord-Lock washers, or threadlocker) against persistent chassis vibration.

## Quick Metric Reference (ISO / DIN / EN)
| Parameter | Baseline | Notes |
|---|---|---|
| Shock / drop load factor | `3–5×` static curb weight | Higher for tracked/high-speed UGV |
| Electronics bay IP target | `IP54–IP67` | Continuous groove, `15–30%` squeeze |
| Gasket gland fill | `< 85%` | Reserve thermal/swell volume |
| Skid plate approach angle | `≤ 30°` | Deflect curbs/rocks without snagging |
| Structural sheet steel | `S235JR` / `St3` (`2–4 mm`) | Coat/zinc-plate for field exposure |
| Outdoor polymer housing | `ASA` or `PA12` (avoid bare `PLA`) | UV & impact stability |
