# Domain Profile: Power Tools & Hand Tools

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Clamshell Housings, Impact & Materials
- Mold/machine outer tool housings for high drop energy and oil/grease contact: **`PA6-GF30`**, **`PA66-GF30`**, or **`ABS/PC`**, typically paired with **`TPE` elastomeric overmold** zones on handles and corner bumpers.
- Reinforce internal screw bosses with gussets linked to outer walls (boss wall `0.5–0.6× t`) and align mating clamshell halves using stepped **tongue-and-groove lip seals** plus locating pins.
- Keep FDM prototypes in `PETG`/`PA-CF`/`ASA` only for ergonomic mockups and low-torque jigs — never trust unreinforced `PLA` for live motorized tool housings.

## Dust Ingress, Bearings & Torque Reaction
- Protect motors, triggers, and slide switches against fine abrasive wood/masonry dust using **labyrinth rib baffles**, felt/rubber wipers, and sealed (`2RS`) cartridge bearings.
- Transfer motor and gearbox **reaction torque** into rigid metallic bearing plates or broad reinforced polymer ribs — never solely into small self-tapping shell screws.
- Provide cooling intake louvers positioned away from the operator's grip so hands never choke airflow during heavy cutting.

## Grip Ergonomics & Trigger Safety
- Size primary pistol/inline grips around **`Ø30–42 mm` equivalent oval cross-section** with generous palm-swell radii (`R ≥ 10–15 mm`) and guarded recessed trigger/lock-off switches to prevent accidental starts when set down.

## Quick Metric Reference (Tool Design)
| Feature / Parameter | Baseline | Notes |
|---|---|---|
| Ergonomic handle cross-section | `Ø30–42 mm` (oval) | Rounded palm swell + `TPE` grip |
| Structural clamshell polymer | `PA6-GF30` / `ABS+PC` | Oil, drop & heat resistant |
| Screw-boss wall thickness | `0.5–0.6 × t` + gussets | Prevent sink marks & stripping |
| Dust-seal baffle overlap | `≥ 2–3 mm` labyrinth lip | Pair with `2RS` sealed bearings |
| Cooling vent placement | Clear of hand-grip zone | Direct exhaust away from user |
| Motor torque mount | Metal plate / keyed pocket | Do not rely on tiny shell screws |
