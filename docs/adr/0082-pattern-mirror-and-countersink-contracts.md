# ADR-0082: Pattern Mirror, MultiTransform, and Countersink Hole Contracts

- **Status:** Accepted
- **Date:** 2026-12-31
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0019](0019-dressup-insertion-rebase.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `docs`

## Context

Two core `PartDesign` modeling tools had functional gaps without requiring new
MCP core tools:

1. **`add_pattern`** only supported single-feature `LinearPattern` and
   `PolarPattern` along document-level Origin axes. It could not create
   `PartDesign::Mirrored` features, pattern multiple `Originals` in one step,
   reverse direction (`Reversed`), drive occurrence counts from `App::VarSet`
   expressions, or combine two transforms into a 2D `PartDesign::MultiTransform`.
2. **`add_countersunk_hole_pattern`** currently creates two `PartDesign::Pocket`
   features (forming a flat cylindrical counterbore rather than a true conical
   countersink), with no `hole_cut_type`, `through_all`, or `reversed` controls.

Two empirical spikes were run headless on FreeCAD 26.3.0 (both AppImage and
Flatpak) before locking these contracts:

- **Spike #1 (`PartDesign::Hole`):** Works reliably in headless mode with
  `DrillPoint="Flat"`, `HoleCutType="Countersink"`, `HoleCutCustomValues=True`,
  `DepthType` (`"Dimension"` / `"ThroughAll"`), `Reversed`, and `App::VarSet`
  expressions bound to `Diameter`, `Depth`, `HoleCutDiameter`, and
  `HoleCutCountersinkAngle`. Produces valid conical faces with the expected
  half-angle (45.0° for a 90° countersink).
- **Spike #2 (`PartDesign::MultiTransform` + `abortTransaction()`):** Creating
  child sub-transforms (`LinearPattern`, `PolarPattern`, `Mirrored`) via
  `body.newObject(...)` inside the `PartDesign::Body` (instead of
  `doc.addObject(...)`) and resolving Origin axes/planes from `body.Origin`
  eliminates *links are out of scope* warnings. Both `LinearPattern +
  LinearPattern` and `LinearPattern + Mirrored` (including `PartDesign::Plane`)
  plus `App::VarSet` expressions on `Occurrences` recompute cleanly. Calling
  `doc.abortTransaction()` removes `MultiTransform` and all child transforms
  with zero orphans left in `doc.Objects` or `body.Group`.

## Decision

1. **Zero new core MCP tools:**
   - Extend the existing `add_pattern` (this PR) and
     `add_countersunk_hole_pattern` (PR-0.3) tools with backward-compatible
     optional parameters.
   - Core MCP tool count remains **76** and `--toolsets local` remains **16**
     (`add_pattern` and `add_countersunk_hole_pattern` belong to `partdesign`,
     not `local`).

2. **`add_pattern` contract (PR-0.2):**
   - `pattern_type`: `"linear" | "polar" | "mirrored"` (default `"linear"`).
   - **Originals:** Accept either `original_name: str` OR
     `original_names: list[str]` (non-empty, unique, inside the target `Body`,
     no trailing dress-ups). Reject specifying neither or both with
     `INVALID_REQUEST`.
   - **Body-scoped Origin resolution:** Resolve `X_Axis`/`Y_Axis`/`Z_Axis` and
     `XY_Plane`/`XZ_Plane`/`YZ_Plane` from `body.Origin.OriginFeatures` (matching
     `Role`, then `Name`, falling back to `document.getObject(...)`) to avoid
     out-of-scope link warnings.
   - **Mirrored:** Resolve `mirror_plane_name` to a body Origin plane or a
     `PartDesign::Plane` inside the target `Body`. Reject `reversed=True` and
     `occurrences_expression` on `"mirrored"` transforms with `INVALID_REQUEST`.
   - **Linear / Polar extensions:** Support `reversed: bool = False` and
     `occurrences_expression: str | None = None` (bound to `Occurrences`).
   - **MultiTransform (`secondary_pattern`):** When `secondary_pattern` is
     provided, create a `PartDesign::MultiTransform` (`<object_name>`) whose
     child sub-transforms (`<object_name>Primary` and `<object_name>Secondary`)
     are created via `body.newObject(...)` inside `Body` (respecting ADR-0019
     dress-up insertion). Recompute, fail with `RECOMPUTE_FAILED` if `"Error"`
     is in `pattern.State` or `_assert_single_solid` / `_assert_feature_single_solid`
     fails, and rely on atomic `abortTransaction()` for orphan-free rollback.
   - **Backward-compatible response:** Always return `body`, `original` (first
     original), `originals`, and `dressup_insertion`. Single transforms return
     `pattern_type`, plus `axis` & `reversed` (linear/polar) or `mirror_plane`
     (mirrored). MultiTransforms return `pattern_type="multi_transform"`,
     `primary_pattern`, `secondary_pattern`, and `transformations`.

3. **`add_countersunk_hole_pattern` contract (locked for PR-0.3):**
   - Default `hole_cut_type: Literal["counterbore", "countersink"] = "counterbore"`
     preserves existing behavior.
   - When `hole_cut_type="countersink"`, use native `PartDesign::Hole` with
     `DrillPoint="Flat"`, `HoleCutType="Countersink"`, `HoleCutCustomValues=True`,
     `countersink_angle_deg` (default `90.0`), `through_all` (`bool`, default
     `False`), and `reversed` (`bool`, default `False`).

## Alternatives Considered

- **Add a separate `add_mirror` MCP tool:** Rejected to preserve the 76-tool
  core MCP budget and keep all `PartDesign` transform features under one
  unified `add_pattern` surface.
- **Create `MultiTransform` child sub-transforms with `doc.addObject(...)`:**
  Rejected because FreeCAD logs out-of-scope link warnings when child
  transforms and Origin references live outside `body.Group`.
- **Emulate countersinks with `Pocket` + `Chamfer`:** Rejected for PR-0.3
  because Spike #1 confirmed native `PartDesign::Hole` works cleanly headless
  on FreeCAD 26.3.0 with full `VarSet` expression support and true conical faces.

## Consequences

- **Positive:** Native `Mirrored`, multi-original, `Reversed`, parametric
  `occurrences_expression`, and 2D `MultiTransform` patterns work without raw
  Python escapes, out-of-scope warnings, or new MCP tool schemas.
- **Negative / Trade-offs:** `add_pattern` now accepts optional parameters for
  multiple transform modes; cross-mode invalid arguments (such as `reversed=True`
  on `"mirrored"`) are validated at runtime with `INVALID_REQUEST`.
- **Mitigations:** `SecondaryPatternSpec` enforces `extra="forbid"` and uses
  `exclude_unset=True` on serialization so unused defaults are not forwarded
  for mirrored secondary transforms.

## Verification & Acceptance Checks

- `tests/unit/test_pattern_contracts.py`: schema fields, `occurrences.minimum == 2`,
  unique MCP tool count == 76, `TOOLSETS["local"]` == 16 (`add_pattern` excluded),
  and RPC argument forwarding.
- `tests/headless/test_native_modeling.py`: `Mirrored` (`YZ_Plane` and
  `PartDesign::Plane`), `original_names`, `reversed`, `VarSet`-driven
  `occurrences_expression`, `MultiTransform` (`linear + linear` and
  `linear + mirrored`), insertion before trailing `Fillet`, atomic rollback
  with zero orphan objects on disconnected solids, and `REVISION_CONFLICT`.
- `uv run pytest tests/unit/ -q --tb=line` and `./scripts/verify_local.sh --summary`.
