# FEM Setup & Sanity-Check Reference Card

Compact checklist for running reliable **linear static** and **modal** simulations in FreeCAD (`walter-fem` / Gmsh / CalculiX).

## 1. Units & Material Consistency
- Verify solver unit consistency before interpreting results (`mm–N–MPa–tonne/mm³` in CalculiX; `density` entered as `kg/m³` in `run_fem_analysis` helper).
- Check material values against `knowledge/manufacturing_profiles.json` (`category="materials"`).
- For **FDM polymers**, linear isotropic FEM is an upper bound: apply the material's **Z-strength knockdown factor** (`0.45–0.60`) whenever tensile or bending stress crosses layer lines.

## 2. Boundary Conditions & Load Realism
- Never apply point loads to a single vertex or knife-edge line when reporting local stress — distribute loads over realistic **washer, pad, or bearing contact faces**.
- Check rigid-body modes: every unconstrained part must be properly restrained (`Fixed` faces or `Tie` contacts in multi-body runs) without accidentally over-stiffening the real joint.
- Define explicit safety-factor target (`SF = σ_y / σ_vm`) **before** evaluating pass/fail (typical: `≥ 1.5–2.0` ductile metal static, `≥ 2.5–3.0` shock/fatigue/brittle/polymer).

## 3. Singularity Detection & Mesh Convergence
- **Sharp re-entrant corner = mathematical singularity:** Stress climbs endlessly as mesh refines (`h → 0`). Do **not** trust a single-node peak at a zero-radius corner or fixed-constraint edge.
- Run **mesh convergence** (`check_convergence=true` or 2–3 mesh sizes): compare global **max deflection** and stress at non-singular nominal regions (change `< 5%` indicates convergence).
- Check equilibrium / sanity:
  - Does deflection direction match the applied load sign?
  - Is deflection physically plausible (hand-check beam `δ = FL³ / 3EI` for order of magnitude)?
  - For modal runs, confirm first natural frequency stays well clear of motor/prop/chassis excitation bands (`≥ 1.5–2×` margin).

## 4. Explicit Solver Boundary
- Native `walter-fem` covers **linear static stress** and **modal frequency** only.
- It does **not** solve: CFD/aerodynamics, transient impact/drop, plastic/nonlinear post-buckling, bolt-preload contact friction, composite progressive failure, or certified fatigue life. Always note these limits in `VERIFICATION.md`.
