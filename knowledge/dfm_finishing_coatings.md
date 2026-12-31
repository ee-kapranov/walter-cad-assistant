# DFM Reference: Finishing, Coatings & Surface Treatments

Quick engineering card for accounting for coating buildup, masking, drainage, and galvanic isolation on UA/EU manufacturing drawings (EN / ISO).

## 1. Per-Side Coating Buildup & Fit Compensation
Internal holes and slots shrink by **2 × per-side buildup**; external shafts grow by **2 × per-side buildup**.

| Process | Total Thickness (µm) | Buildup / Side (µm) | Hole Diameter Change | Typical Masking Rule |
|---|---|---|---|---|
| Anodize Type II (decorative) | `10–20` | `5–10` | `−0.01 to −0.02 mm` | Mask only tight `H7`/precision threads |
| Anodize Type III (hardcoat) | `40–60` | `20–30` | `−0.04 to −0.06 mm` | **Mandatory** mask on bearing seats & threads |
| Powder Coating | `60–120` | `60–120` | `−0.12 to −0.24 mm` | **Mandatory** mask on all fits, threads, grounds |
| Zinc Electroplating (ISO 2081) | `8–12` | `8–12` | `−0.016 to −0.024 mm` | Verify nut/bolt class (`6g`/`6H` tolerance) |
| Electroless Nickel (ENP) | `15–25` | `15–25` | `−0.03 to −0.05 mm` | Uniform even in deep bores; still mask tight `H7` |

## 2. Drainage, Venting & Rack Points
- **Dip tanks (anodizing, zinc, nickel, chemical conversion):** Closed tubes, hollow weldments, and deep blind pockets trap acid or create air pockets. Add `≥ 3.0 mm` drain/vent holes at opposite ends (top and bottom of hanging orientation).
- **Powder coat / wet paint:** Specify non-cosmetic **rack/hook contact points** (e.g., an internal threaded hole or hidden flange edge) so coating gaps never mar show faces.
- **Line-of-sight caveat:** Electroplating and spray painting deposit less inside deep narrow recesses (Faraday cage effect); electroless nickel coats uniformly.

## 3. Masking & Drawing Callouts
- State explicitly whether dimensions are **"before coating"** or **"after coating"** on the TechDraw PDF.
- Call out masking regions with hatched leader notes on:
  - ISO 286 bearing seats and dowel holes (`H7`, `k6`, `m6`),
  - fine or tapped threads (use silicone plugs/caps),
  - EMI/electrical grounding pads and mating weld faces.
- **Galvanic pairing:** Never bolt bare aluminum directly to stainless steel (`304`/`316`), brass, copper, or bare carbon fiber in outdoor/marine environments without anodizing, dielectric shims/washers, or sealant.
