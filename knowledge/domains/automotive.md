# Domain Profile: Automotive & Motorsport Hardware

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Thermal & Under-Hood Environment
- Design engine-bay components for **85–125 °C continuous ambient** (higher near turbo/exhaust manifolds — add reflective heat shields or air gaps).
- **Reject `PLA` and `PETG` under the hood** (low HDT and sustained-load creep soften clamps and brackets). Use `PA6-CF`, `PA12`, `PPS`, or `ASA` (cool exterior/cabin zones only), or machined/formed aluminum and steel.
- Account for differential thermal expansion between aluminum blocks/housings, steel brackets, and polymer ducts (`Δα` requires slotted mounts or elastomeric isolators on long spans).

## Vibration, Fatigue & Fastener Retention
- Specify **ISO 898-1 property class `8.8` / `10.9` / `12.9`** fasteners matched to joint load; avoid stainless `A2-70` in high-shear structural chassis/suspension joints without verification.
- Retain fasteners against cyclic road/engine vibration using **Nord-Lock wedge washers**, serrated flange nuts, medium/high-strength threadlocker, or safety wire in motorsport-critical zones.
- Use `DIN 985` nyloc nuts **only below ~120 °C**; use **all-metal prevailing-torque locknuts (`DIN 980` / `ISO 7042`)** near brakes, exhaust, and engine bays.
- Minimize fatigue notches with generous fillets (`R ≥ 2–3 mm`) and smooth load-path transitions; avoid sharp weld stops or unbushed holes in sheet-metal brackets.

## Fluids, Sealing & Chemical Resistance
- Match elastomers and polymers to automotive fluids:
  - **Fuel / engine oil / transmission fluid / diesel:** `FKM` (`Viton`), `HNBR`, `PTFE`, anodized aluminum, `304`/`316L` stainless.
  - **Coolant / brake fluid (DOT 3/4):** `EPDM` (avoid bare `EPDM` in petroleum fuels/oils, where it swells and fails).
- Follow O-ring gland baselines (`15–30%` static squeeze, `< 85%` groove fill, `Ra ≤ 0.8–1.6 µm`, `15–30°` lead-in chamfer) with zero print seams or scratches across sealing lands.

## Packaging, Service Clearance & Electrical
- Verify full wheel-turn/suspension-travel/engine-torque-rock clearance envelopes, not just static curb position.
- Route harnesses through rubber grommets with `R ≥ 1.0–2.0 mm` chamfered edges, IP67 sealed connectors (Deutsch DT / Superseal class), and vibration-damped P-clamps every `150–250 mm`.
- Ensure straight-line socket/wrench swing clearance for pit/roadside service, and eliminate sharp protruding edges inside cabin/footwell areas.

## Quick Metric Reference (ISO / DIN)
| Parameter | Baseline | Notes |
|---|---|---|
| Under-hood ambient temp | `85–125 °C` (`> 200 °C` near exhaust) | Reject `PLA`/`PETG`; use `PA-CF`/metal |
| Structural fastener class | ISO 898-1 `8.8` / `10.9` / `12.9` | Pair with hardened flat washers |
| Hot-zone locknut (`> 120 °C`) | `DIN 980` / `ISO 7042` all-metal | `DIN 985` nyloc only `< 120 °C` |
| Fuel/oil elastomer | `FKM` (`Viton`) / `HNBR` / `PTFE` | Never use `EPDM` in fuel or oil |
| Sheet-metal bracket alloy | `S235`/`S355` steel or `EN AW-5052` | Avoid tight bends in `6061-T6` |
| Harness P-clamp spacing | `150–250 mm` | Edge chamfer `R ≥ 1.0 mm` + grommet |
