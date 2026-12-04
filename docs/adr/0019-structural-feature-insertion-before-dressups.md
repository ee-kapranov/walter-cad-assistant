# ADR-0019: Safe Structural Feature Insertion Before Dress-Ups

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0002](0002-in-process-qtimer-bridge-and-thin-mcp.md), [ADR-0003](0003-native-parametric-hygiene-and-varset.md), [ADR-0008](0008-advanced-native-modeling-and-controlled-python.md)
- **Affected Modules:** `walter_bridge`, `tests`, `docs`

## Context

Native PartDesign `Fillet`, `Chamfer`, and `Draft` features must remain at the
tail of a Body. Structural MCP operations can become necessary after an
engineer or W.A.L.T.E.R. has already added one of those dress-ups. Rejecting
every such operation protects the tree but prevents collaborative repair and
reinforcement after visual review.

Merely changing `Body.Tip` is insufficient. A structural insertion must preserve
the full trailing dress-up chain, rebase the oldest retained dress-up onto the
new structural tip, and keep its selected topology. If edge or face identities
are removed, split, or become ambiguous, silently choosing a nearby sub-element
could produce an unsafe engineering model.

## Decision

1. Native structural writes for Pad, Pocket, Revolution, Pattern, and
   countersunk hole patterns detect a trailing chain of `PartDesign::Fillet`,
   `PartDesign::Chamfer`, or `PartDesign::Draft` objects from the current
   `Body.Tip`.
2. The bridge temporarily sets `Body.Tip` to the structural feature immediately
   before that chain, creates the complete requested structural result, and
   validates its one-solid geometry before restoring the dress-up chain.
3. The oldest dress-up in the chain is rebound to the inserted final structural
   feature. Downstream dress-ups retain their native links to the preceding
   dress-up, and the original final tip is restored.
4. Each original `EdgeN` or `FaceN` reference is matched only to one candidate
   on the inserted feature with the same geometric length or area and zero
   distance within `1e-7` in native geometry units. Center, bounds, and edge
   endpoint geometry must also match. FreeCAD's internal `?EdgeN` or `?FaceN`
   persisted-link prefix is normalized for matching; external input remains
   `EdgeN`/`FaceN`. Zero matches and multiple matches are both unsafe and abort
   the insertion.
5. A sketch, support, or original feature that directly depends on a member of
   the trailing dress-up chain is rejected rather than forming a dependency
   cycle.
6. The RPC response may include `dressup_insertion` metadata containing the
   retained dress-up names, restored tip, and before/after sub-element names.
   Existing clients that ignore this additive field remain compatible.
7. Every insertion stays inside the existing atomic `WALTER:` transaction,
   revision lock, modal-edit protection, recompute diagnostics, and one-step
   native Undo behavior. On failure, the dispatcher removes newly created
   objects and explicitly restores the previous Body tip and every pre-existing
   dress-up Base link before recomputing.
8. No B-Rep substitute or external geometry wrapper is used. Existing
   `PartDesign` features and native `Base` links remain the source of truth.

## Alternatives Considered

- **Continue rejecting structural features after dress-ups:** Rejected because
  it prevents routine iterative reinforcement and repair after review.
- **Keep a new structural feature after the dress-up tip:** Rejected because it
  violates the established native feature-ordering invariant and produces a
  body tree that does not represent the requested design history.
- **Choose the nearest or same-numbered sub-element:** Rejected because
  topological numbering can change after a boolean and a near-but-wrong edge or
  face is an unsafe silent model mutation.
- **Recreate dress-ups from scratch:** Rejected because it would lose native
  expressions, object identity, labels, downstream references, and Undo
  fidelity.

## Consequences

- **Positive:** Engineers can continue structural work after adding dress-ups
  while retaining a clean native PartDesign tail, atomic Undo, and auditable
  topological rebasing.
- **Negative / Trade-offs:** Insertions that consume, split, or merge a
  dress-up's selected sub-element are rejected even when a human could
  manually reinterpret the intended edge or face.
- **Mitigations:** The bridge returns structured mapping candidates, preserves
  the complete prior tree on failure, and supports explicit reconstruction by a
  later transaction if the engineer chooses a new topology.

## Verification & Acceptance Checks

- A headless FreeCAD test inserts a native Pad before an existing Fillet,
  verifies the dress-up references the new Pad, confirms group order, BOP
  validity, one solid, and returned mapping metadata.
- A headless rollback test adds a boss that splits the selected edge, verifies
  `RECOMPUTE_FAILED`, and proves revision, geometry, Tip, Base links, and object
  set are restored exactly.
- Existing unit, modeling, DFM, FEM, export, tool, and E2E-local coverage remains
  green.
- Ruff, the ADR append-only checker, the configured local pre-commit hook, and
  the forbidden-legacy scan pass. No GitHub Actions are added.
