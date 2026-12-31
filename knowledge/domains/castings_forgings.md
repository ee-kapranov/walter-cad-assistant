# Domain Profile: Castings & Forgings (Metal Near-Net Shape)

On-demand engineering checklist for `walter` and delegated subagents. Do not preload with other domain profiles.

## Draft Angles & Parting Line
- Every wall parallel to the die/pattern pull direction requires positive **draft** away from the parting line:
  - **External faces:** `1–3°` (die/investment casting lower; sand casting higher).
  - **Internal pockets / cores:** `2–5°` (shrinkage clamps metal tightly onto inner cores).
- Place the **parting line** along a flat, easily fettled exterior perimeter — avoid stepped cosmetic parting lines that create flash traps and expensive trimming.

## Uniform Wall Thickness & Hot Spots
- Maintain **uniform nominal wall thickness** across junctions and core out thick hubs/bosses to prevent **hot spots, centerline shrinkage porosity, and warpage** during solidification.
- Transition smoothly between thick and thin sections (taper ratio `≤ 1:3` or `1:4`) using **generous internal fillets (`R ≥ 3–5 mm`)** and rounded external edges (`R ≥ 2–3 mm`) so molten metal flows cleanly without cold shuts or sand erosion.

## Machining Stock Allowances & Datums
- Cast/forged surfaces are rough and imprecise — add explicit **CNC machining stock allowance (`1.5–3.0 mm` per machined face for sand casting, `0.5–1.0 mm` for die/investment casting)** on bearing bores, flange mates, and threaded bosses.
- Define cast **3-2-1 clamping pads** explicitly on unmachined surfaces so the CNC shop can fixture the raw casting repeatably for Setup 1.

## Quick Metric Reference (Casting / Forging)
| Parameter | Sand Casting | Die / Investment | Notes |
|---|---|---|---|
| External draft angle | `2–3°` | `1–2°` | More for deep textured pockets |
| Internal core draft angle | `3–5°` | `1.5–3°` | Prevents sticking on core |
| Minimum wall (Al / iron) | `4–6 mm` | `1.5–3.0 mm` | Avoid abrupt steps `> 1.5–2×` |
| Fillet radius (internal) | `R ≥ 4–6 mm` | `R ≥ 1.5–3 mm` | Reduces shrinkage & sand tear |
| CNC machining allowance | `2.0–3.0 mm` / face | `0.5–1.0 mm` / face | Add datum pads for Setup 1 |
| General casting tolerance | `ISO 8062` CT8–CT11 | CT5–CT8 | Call out tight fits post-CNC |
