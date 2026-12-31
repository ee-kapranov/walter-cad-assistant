# Domain Profile: Consumer Products & Injection-Molded Housings

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Uniform Wall, Draft & Cosmetics
- Maintain **uniform nominal wall thickness (`2.0–2.5 mm` for typical `ABS`/`PC`/`PP` handhelds)** with transitions `≤ 1.5×` to prevent sink marks, warpage, and internal cooling voids.
- Apply **`≥ 1.0°` draft on polished walls** and **`≥ 2.0–3.0°` (+ ~1° per `0.025 mm` `VDI 3400` texture depth)** on textured show surfaces along the mold pull direction.
- Place parting lines, ejector pins, and gate vestiges on hidden internal or underside datum edges — never across primary tactile grip seams.

## Cantilever Snap-Fits & Ribs
- Size rib and boss bases to **`0.5–0.6 × nominal wall t`**, height `≤ 3 × t`, with root fillets `R ≈ 0.25–0.5 × t`.
- Limit **cantilever snap-fit peak bending strain** (`ε ≤ 2–3%` for `ABS`/`PC`, `≤ 4–5%` for `PP`/`PA`) by tapering beam thickness toward the hook and adding a generous root fillet.
- Design **mold pass-through shutoffs** directly beneath snap hooks so tooling releases cleanly in a simple 2-plate mold without costly side-actions/lifters.

## Drop Survival (`ISTA`) & Packaging
- Reinforce exterior corners internally with angled ribs/bosses and seat heavy internal components (batteries, transformers, PCBs) on broad compliant bumpers so `ISTA` drops (`0.8–1.2 m`) do not shear brittle screw bosses.
- Match tactile feel with subtle edge breaks (`R ≥ 0.5–1.5 mm` along split seams) and controlled parting-line step/reveal (`0.2–0.5 mm` shadow gap hides mold-shift mismatch).

## Quick Metric Reference (Consumer Molding)
| Feature / Parameter | Baseline | Notes |
|---|---|---|
| Nominal wall (`ABS`/`PC`) | `2.0–2.5 mm` | Keep wall ratio `≤ 1.5×` |
| Draft angle (polish / texture) | `≥ 1.0°` / `≥ 2.0–3.0°` | Add `1°` per `0.025 mm` texture |
| Rib & boss base thickness | `0.5–0.6 × t` | Avoid sink marks on show face |
| Seam shadow-gap reveal | `0.2–0.5 mm` intentional | Hides minor mold parting shift |
| Snap-fit allowable strain | `2–3%` (`ABS`/`PC`), `4–5%` (`PP`) | Taper beam & fillet root |
| Typical drop survival target | `0.8–1.2 m` (`ISTA 1A/2A`) | Verify heavy-mass boss loading |
