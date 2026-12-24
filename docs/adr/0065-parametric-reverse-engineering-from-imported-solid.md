# ADR-0065: Parametric Reverse Engineering from an Imported Solid

- **Status:** Accepted
- **Date:** 2026-12-24
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge`, `skills`, `docs`

## Context

An imported `Part::Feature` can provide a valid geometric reference but remains a
dumb solid: its dimensions, topology, and feature intent cannot be edited
parametrically. Replacing it by scaling or wrapping the imported B-rep would keep
the same limitation and would violate the native-first modeling contract.

The live model may also be too complex for a bounded inspection response within a
single MCP timeout. Visual captures, document identity, and later geometry audits
must therefore be treated as separate evidence sources rather than reasons to
guess hidden dimensions.

## Decision

When reverse-engineering an imported solid into an editable model:

1. Preserve the original `Part::Feature` unchanged and hide it only after a native
   replacement exists. The imported object is a comparison reference, never the
   primary design geometry.
2. Store all driving dimensions in one `App::VarSet` with semantic names and
   explicit units. Do not encode critical dimensions only as literal sketch
   values or feature expressions.
3. Build the replacement with native `PartDesign::Body`, fully constrained
   `Sketcher::SketchObject`, and native features. Each generated sketch must have
   `DoF == 0` with no redundant or conflicting constraints.
4. Attach sketches to Origin planes or parameterized DatumPlanes. Generated
   `FaceN` attachments require a documented TNP override.
5. Keep topological fidelity separate from dimensional fidelity. Visual
   reconstruction may establish the feature intent, but it is not proof that the
   source envelope or interfaces match within the acceptance tolerance.
6. Before hiding the reference, verify one valid solid, no recompute errors, and a
   successful parameter sweep. Any unavailable source measurement must remain an
   explicit residual constraint rather than a fabricated value.

## Alternatives Considered

- **Wrap or scale the imported B-rep with expressions:** Rejected because the
  topology remains dumb and key dimensions cannot be edited as native features.
- **Delete the source and rebuild from memory:** Rejected because it removes the
  only durable comparison reference and makes later fidelity checks ambiguous.
- **Generate raw OpenCASCADE shapes with external Python:** Rejected because it
  produces non-native geometry and bypasses the live DAG feature contract.

## Consequences

- **Positive:** Engineers receive editable dimensions and stable native feature
  history while retaining the imported source for visual and geometric
  comparison.
- **Negative / Trade-offs:** Faithful reconstruction takes more work than scaling
  an import, and some dimensions may require later measurement or engineer input.
- **Mitigations:** Use an explicit baseline VarSet, keep missing measurements as
  constraints, and gate final acceptance on native geometry and parameter-sweep
  checks.

## Verification & Acceptance Checks

- Every generated sketch reports `DoF == 0` and zero redundant/conflicting
  constraints.
- The replacement Body reports exactly one valid solid.
- A ±20% parameter sweep produces zero recompute errors and remains one solid.
- `audit_geometry` reports valid topology with no object-level failure.
- Front, right, top, and isometric viewport captures are reviewed against the
  hidden source reference.
- The original imported object remains unchanged until the replacement passes
  these checks.
