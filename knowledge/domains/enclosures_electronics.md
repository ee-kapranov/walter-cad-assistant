# Domain Profile: Electronics Enclosures & PCB Packaging

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## PCB Mounting & Mechanical Clearances
- Support PCBs on flat standoffs with explicit keep-out zones matching component/solder-pad clearances; avoid clamping thin FR-4 boards across unsupported spans (`> 60–80 mm`).
- Keep `≥ 1.5–2.0 mm` radial clearance from PCB edges to conductive walls and `≥ 3.0–5.0 mm` creepage/clearance for mains or high-voltage rails (verify IEC 62368-1 / 60664-1 as applicable).
- Leave tolerance around panel-mounted connectors (`+0.3–0.5 mm` per side for USB/RJ45/circular cutouts) and add lead-in chamfers for blind mating.

## Thermal Management & Ventilation
- Route heat-generating components (MOSFETs, regulators, SoCs) to machined aluminum bosses or external finned walls with controlled thermal-pad compression (`20–30%`).
- Position vent slots away from direct water drip paths (use downward-facing louvers); verify airflow enters low and exits high for natural convection.
- Account for derating inside sealed IP65–IP67 enclosures (no internal forced exchange with ambient air).

## Fasteners, Serviceability & Assembly
- Prefer captive M2.5/M3 brass heat-set inserts (FDM) or self-clinching PEM standoffs (SheetMetal) on lids opened repeatedly; add boss gussets to carry insertion torque.
- Avoid self-tapping directly into brittle `PLA`; use `PETG`, `ASA`, or `PA12` for functional plastic housings.
- Verify hex-key / screwdriver straight-line clearance inside deep enclosure walls before locking screw locations.

## EMI/ESD, Sealing & Cable Entry
- Mask anodizing or powder coat at interior grounding pads/seams where EMI bonding is required.
- Use sealed cable glands (metric `M12`/`M16`/`M20`) or panel connectors with flat sealing lands instead of loose grommets on outdoor/industrial boxes.
- Size continuous lid gaskets for `15–30%` compression and `< 85%` groove fill with staggered screw pitch to prevent lid bowing between fasteners.

## Quick Metric Reference (ISO / DIN)
| Feature | Typical Baseline | Notes |
|---|---|---|
| PCB mounting holes | `M2.5` (`2.7 mm`) / `M3` (`3.2–3.4 mm`) | Flat washer or isolated boss |
| Standoff outer diameter | `≥ 5.5–6.5 mm` (M3 metal), `≥ 8.6 mm` (FDM insert) | Check PCB annular keep-out |
| Connector cutout margin | `+0.3–0.5 mm` per side | Compensate coating/tolerance |
| Enclosure wall (FDM / MJF) | `2.0–3.0 mm` / `1.5–2.5 mm` | Add lid alignment lip (`1.0–1.5 mm`) |
| SheetMetal lid/box alloy | `EN AW-5052-H32` / `DC01` / `1.4301` | Typical `1.0–2.0 mm` thickness |
| Metric cable gland knockouts | `M12` (`12.2`), `M16` (`16.2`), `M20` (`20.2 mm`) | Flat face required for O-ring |
