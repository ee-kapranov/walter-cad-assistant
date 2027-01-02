# Domain Profile: Laboratory Apparatus & Microfluidics

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Standard Labware Footprints & Tube Racks
- Follow **ANSI/SLAS (SBS) microplate footprint** (`127.76 × 85.48 mm`, corner radius `R3.18 mm`) and standard `9 mm` well pitch for `96-well` automated racks and decks.
- Size tube holders with positive insertion clearance (`+0.3–0.6 mm` diametral) and flared lead-in chamfers for `1.5/2.0 mL` microcentrifuge (`Ø10.8–11.2 mm`), `15 mL` conical (`Ø17 mm`), and `50 mL` conical (`Ø30 mm`) tubes.
- Design flat, wide bases with non-slip elastomer/TPU pads so tall pipetting racks never tip when bumped with gloved hands.

## Chemical Compatibility & Materials
- Select polymers verified against lab solvents (acetone, ethanol, acids, DMSO, buffers): `PTFE`, `PEEK`, `PP` (polypropylene), `HDPE`, and `POM` (avoid `ABS`/`PLA` in acetone/ethanol/chlorinated solvents).
- Keep metal hardware in corrosive fume-hood/bench areas as `316L` (`EN 1.4404`) or `Ti`, isolated from bare aluminum.

## SLA/MSLA Microfluidic Channels & Fittings
- Keep internal **SLA/MSLA fluidic channels `≥ 0.4–0.6 mm`** (preferably `≥ 0.8–1.0 mm` for straight bores `> 20 mm`) and always design **straight flush paths** at both ends to purge uncured resin with IPA and compressed air.
- Prefer open-top channels bonded with optically clear sealing film/gasket when channel depths drop below `0.4 mm` or optical inspection is required.
- Use standard fluidic ports: `UNF 1/4"-28` flat-bottom ferrules, `M6` flat-bottom, or `ISO 80369` / Luer-lock tapers.

## Quick Metric Reference (SBS / Fluidics)
| Interface / Feature | Typical Value | Notes |
|---|---|---|
| SBS / SLAS plate footprint | `127.76 × 85.48 mm` (`R3.18 mm`) | Standard deck nest clearance `+0.5 mm` |
| 96-well array pitch | `9.0 mm` (`8 × 12` matrix) | Verify collar rim heights |
| `1.5 / 15 / 50 mL` rack bores | `Ø11.5 / Ø17.5 / Ø30.5 mm` | Add `1.0 mm` lead-in chamfer |
| SLA internal channel min | `Ø0.6–0.8 mm` (flushed open) | Avoid sharp blind resin traps |
| Low-pressure fluidic port | `UNF 1/4"-28` flat-bottom | Pair with `PTFE`/`PEEK` ferrules |
| Chemical-resistant polymers | `PTFE`, `PEEK`, `PP`, `HDPE` | Reject `PLA`/`ABS` for solvents |
