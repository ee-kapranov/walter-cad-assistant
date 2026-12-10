# W.A.L.T.E.R. Static Website Specification (GitHub Pages)

## 1. Concept & Tone
- **Aesthetic:** Precision Instrument / Technical Blueprint (Braun/Dieter Rams + modern devtools like Zed/Ghostty/Linear). Zero AI-slop, zero purple gradients, zero stock illustrations, zero fabricated testimonials.
- **Voice:** Calm, confident senior engineering partner. **Strictly non-toxic** — never criticize, mock, or compare negatively against other CAD/AI projects. Focus 100% on W.A.L.T.E.R.'s own engineering guarantees, architecture, and verified facts.
- **Theme:** Dark engineering graphite (`#0D0F12`) by default + light technical blueprint toggle, 1px hairline grids, crisp amber (`#F59E0B`) or blueprint cyan (`#06B6D4`) accent, geometric sans (`Inter`/`Space Grotesk`) + monospace (`JetBrains Mono`/`IBM Plex Mono`) for parameters, revision numbers, and error codes.

## 2. Tech Stack & Hosting Constraints
- **NO GitHub Actions:** Do NOT create `.github/workflows/`.
- **Zero-build runtime:** Pure semantic HTML5 + modern CSS (Grid, CSS Variables) + Vanilla ES Modules. No Node.js, no bundlers, no heavy 3D libraries, fast load (< 100 KB core).
- **Repo Data Sync:** Provide a lightweight local Python script `scripts/build_site.py` that reads real data directly from `walter_tools/registry.json`, `walter_mcp/server.py`, and `docs/adr/README.md` to generate/refresh the site's static JSON/HTML data blocks.
- **GitHub Pages Layout:** Place the static site in `docs/` (`docs/index.html`, `docs/assets/...`) so GitHub Pages can deploy directly from `main` -> `/docs` without touching existing `docs/PLAN*.md` or `docs/adr/` files (or support optional `site/` -> `gh-pages` branch publish).

## 3. Page Structure & Killer Features
1. **Hero + Interactive "Triangle" Simulator:**
   - Headline: *"Live bi-directional AI engineering partner inside FreeCAD"*
   - 3 verified metrics pulled from local test suite (`163 unit` / `48 headless` / `11 GUI E2E` on FreeCAD 1.1.1).
   - Lightweight 3-panel interactive JS+SVG widget:
     - Left: Live FreeCAD DAG (`PartDesign::Body`, `VarSet`, `Sketch DoF=0`, `Pad`, `Fillet`, `state_revision`).
     - Center: Interactive 2D/isometric SVG part where the visitor can click a face (`Face7`) or drag `VarSet.Thickness` slider.
     - Right: W.A.L.T.E.R. console with scenario buttons: *"Add 4x M4 holes on selected face"*, *"Simulate Open Sketch (`BUSY_IN_EDIT_MODE`)"*, and *"Press `Ctrl+Z` (Atomic Undo)"*.
2. **Engineering Guarantees (5 Cards — Positive Framing Only):**
   - Real-time co-editing without restarts (`DocumentObserver` + `state_revision`).
   - Atomic `Ctrl+Z` & workflow protection (`WALTER:` transactions + `BUSY_IN_EDIT_MODE`).
   - Native parametric cleanliness (`PartDesign::Body`, `App::VarSet`, `DoF = 0`, `Origin`/`DatumPlane` anchoring).
   - Verified manufacturing exports (`STEP`, `3MF`, `STL`, `DXF` with 0.01 mm round-trip check).
   - Self-evolving `walter_tools/` library (hot-reload + AST safety gate).
3. **Architecture at a Glance:**
   - Clean technical SVG diagram: `AI Client ↔ walter_mcp (stdio) ↔ walter_bridge (127.0.0.1:43871, QTimer main-thread) ↔ Live FreeCAD DAG`.
4. **Interactive Capability & Tool Explorer:**
   - Filterable catalog of all 35 real MCP tools (`Modeling`, `Inspection`, `Audit & DFM`, `FEM`, `Assembly & SheetMetal`, `Export`) + 6 `walter_tools/` utilities, generated from actual repo files.
5. **Zero-Friction Quick Start Configurator:**
   - Interactive toggle for the FreeCAD install (`AppImage` / `Flatpak` / `System`).
   - Outputs the exact install command, then directs the user to one **Connect AI** button inside FreeCAD.
   - MCP registration is automatic; no JSON or manual client configuration is shown.
6. **Verification, Honest Scope & ADR Log:**
   - Real `verify_local.sh` status, transparent *"Current Scope & Limits"* section (linear static/modal FEM, geometric DFM heuristics, `127.0.0.1` loopback), and clickable ADR index (`ADR-0001`–`ADR-0006`).

## 4. Hard Constraints
- Never modify existing lines in `docs/adr/0001-*.md` through `0005-*.md` (append-only rule).
- Zero references to `build123d`, `CadQuery`, `Excalidraw`, or external CAD viewers.
- Every tool name, count, and metric displayed on the site must match the actual repository code.
