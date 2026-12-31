# FreeCAD TNP-Safe Modeling Patterns

Practical reference card for building stable parametric `PartDesign::Body` trees in FreeCAD 1.1+/26.3+ without Topological Naming Problem (TNP) breakages.

## 1. Anchor Strategy (Never Attach to Generated Faces)
- **Primary rule:** Attach every `Sketcher::SketchObject` to a `Body.Origin` plane (`XY_Plane`, `XZ_Plane`, `YZ_Plane`) or a `DatumPlane` referencing `Origin` + an `App::VarSet` offset expression.
- **Avoid:** Attaching sketches to generated `FaceN` / `EdgeN` topology whenever an offset from `Origin` can express the same plane.
- **Body-scoped Origin links:** Reference axes/planes inside `body.Origin.OriginFeatures` (not document-level Origin) for `LinearPattern`, `PolarPattern`, `Mirrored`, and `MultiTransform` to eliminate out-of-scope link warnings.

## 2. Parametric Control with `App::VarSet`
- Store primary driving dimensions (`wall_t`, `bolt_dia`, `hole_pitch`, `clearance_mm`, `pattern_count`) in a single `App::VarSet`.
- Derive dependent values via expressions (`Pad.Length`, `DatumPlane.AttachmentOffset.Base.z`, `Hole.Diameter`, `Pattern.Occurrences`).
- Prefer geometric Sketch constraints (`Coincident`, `Symmetric`, `Equal`, `Concentric`, `Tangent`) over duplicated numeric expressions inside sketches.

## 3. Feature Order & Dress-Up Discipline
1. Base cross-section (for uniform-thickness 2.5D parts, put outer contour and inner through-holes/cutouts in **1 Sketch + 1 Pad**).
2. Primary additive/subtractive features (`Pad`, `Pocket`, `Revolution`, `Hole`, `Loft`).
3. Patterns (`LinearPattern`, `PolarPattern`, `Mirrored`, `MultiTransform`).
4. **Final leaf features:** Cosmetic `Fillet` and `Chamfer` dress-ups go at the very end of the `Body` tree (never before downstream sketches or patterns unless geometrically required for a load path).

## 4. Safe Edits on Existing Models
- Before modifying an existing base `Sketch`, inspect live DAG dependents (`Parents`, `Fillet`/`Chamfer`/`Draft`, `SubShapeBinder`, `Assembly`, `TechDraw`).
- If downstream `FaceN`/`EdgeN` consumers exist, adding or removing sketch loops can renumber topology; flag the TNP risk and either re-bind dress-ups explicitly or add an `Origin`-plane sketch + `ThroughAll` `Pocket`.
- Always check `doc.recompute()` for `"Error"` states and confirm `audit_geometry` (BOPCheck) stays valid after parameter sweeps.
