# ADR-0021: SheetMetal DFM Rule Contract

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0004](0004-verified-roundtrip-exports-and-native-fem.md), [ADR-0014](0014-fdm-dfm-audit-and-live-highlighting.md), [ADR-0020](0020-native-sheetmetal-workflow-and-unfold-contract.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `docs`

## Context

W.A.L.T.E.R. supports native SheetMetal creation and unfolding, but `audit_dfm`
only accepts FDM rules. A fabrication audit must not substitute a raw B-Rep
model for native SheetMetal features or mutate the live DAG merely to infer
manufacturing risk. SheetMetal workbench features expose different property
names and standards across releases, so every derived value must be traced to
an existing native property or recorded as a scope limitation.

## Decision

1. `audit_dfm` accepts `process: "sheet_metal"` alongside `"fdm"`. Process-specific
   parameters are validated independently; FDM wall and overhang measurements
   are not applied to SheetMetal audits.
2. A SheetMetal audit is read-only. It performs the existing native geometry
   validation first and must preserve document objects, `state_revision`,
   camera, visibility, and Undo history.
3. Material thickness and bend radius are read from native `Thickness`/`thickness`
   and `Radius`/`radius` properties. When a final bend lacks thickness, the
   audit follows the native `baseObject` link toward the originating base wall.
4. The bridge checks:
   - bend radius is at least `min_bend_radius_factor * material_thickness`;
   - ANSI K-factor is within `min_k_factor` and `max_k_factor`, normalizing a
     native `din` value by dividing by two when `KFactorStandard` is available;
   - the shortest distance from a cylindrical bend face to other cylindrical
     feature faces is at least `min_bend_feature_clearance`.
5. SheetMetal cylindrical faces representing the bend are identified only when
   their radius matches the native bend radius or `radius + thickness` within
   a documented numeric tolerance. Other cylindrical faces are treated as
   candidate holes or cutouts for clearance measurement. No generated face or
   raw shape is substituted to force a classification.
6. Findings use exact native `FaceN` references. A bend-radius violation
   identifies the matched bend face or, when no shape-level match is possible,
   records an empty sub-element list with a property-level scope limitation.
   Clearance violations identify both the bend face and feature face.
7. Missing thickness, radius, K-factor, or unclassifiable cylindrical topology
   is reported as a structured scope limitation. It is never silently assigned
   a default and must make the audit result invalid.
8. The existing `highlight` behavior applies to every violation with exact
   sub-elements, including SheetMetal findings, without selecting synthetic
   topology or changing document state.

## Alternatives Considered

- **Apply FDM wall and overhang rules to sheet metal:** Rejected because those
  measurements do not represent bend manufacturability and curved B-Rep
  support is intentionally outside the FDM rule contract.
- **Create an explicit scratch unfold for every audit:** Rejected because a
  read-only audit must not create objects or alter Undo history, and unfolding
  may require an optional workbench operation.
- **Require callers to identify every bend and hole face manually:** Rejected
  because native SheetMetal features already expose enough deterministic
  property and topology information for conservative automatic checks.
- **Support arbitrary planar cutouts in the first increment:** Rejected because
  distinguishing a design cutout from an exterior sheet boundary would require
  a separate provenance contract and can otherwise produce false violations.

## Consequences

- **Positive:** SheetMetal DFM findings are native, explainable, highlightable,
  revision-safe, and testable without external tooling.
- **Negative / Trade-offs:** Automatic bend-to-feature clearance is initially
  limited to cylindrical feature faces, and absent native metadata invalidates
  the audit rather than guessing.
- **Mitigations:** Scope limitations name the missing property or unsupported
  topology, while callers retain explicit control of thresholds.

## Verification & Acceptance Checks

- Unit tests cover native property traversal, DIN K-factor normalization,
  bend-radius and cylindrical clearance findings, exact face highlighting,
  invalid thresholds, and missing-metadata scope limitations.
- Headless FreeCAD tests create native SheetMetal features when the verified
  workbench is available and assert read-only audit behavior, including object
  count, revision, shape, and Undo invariants.
- MCP schema tests expose `sheet_metal`, all SheetMetal thresholds, and strict
  finite/range validation.
- Existing unit, native headless, Ruff, ADR append-only, and local pre-commit
  checks remain green. No GitHub Actions are added.
