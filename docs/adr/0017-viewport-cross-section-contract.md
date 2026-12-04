# ADR-0017: Viewport Cross-Section Capture Contract

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0001](0001-live-freecad-dag-source-of-truth.md), [ADR-0002](0002-in-process-qtimer-bridge-and-thin-mcp.md), [ADR-0006](0006-local-json-rpc-bridge-protocol.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `docs`

## Context

Phase 1 requires standardized viewport captures with optional cross-section
clipping, but viewport capture must not disturb the engineer's camera, display
state, or an existing clip plane. FreeCAD 1.1 exposes global Coin3D clipping
through the active view's `toggleClippingPlane` API and can report whether a
clip plane is active, but it does not expose enough state to restore an
engineer's arbitrary pre-existing clip placement exactly.

## Decision

1. `capture_viewport` accepts an optional `clip_plane` object with exactly two
   three-component vectors: `point` and `normal`. Both are interpreted in
   document world-space millimetres; the normal is normalized before use.
2. Zero-length, non-finite, malformed, or extra clip-plane fields return
   `INVALID_REQUEST` before the active view is changed.
3. A requested clip plane is installed with FreeCAD's native
   `toggleClippingPlane(..., noManip=True, placement=...)` on the Qt main
   thread. The returned capture metadata includes the normalized point and
   normal used for the section.
4. If the engineer already has a clipping plane enabled, the request fails with
   `INVALID_REQUEST` instead of hiding or replacing it. FreeCAD does not expose
   the existing plane placement, so any temporary replacement could not meet
   the exact-restoration invariant.
5. A W.A.L.T.E.R.-installed temporary plane is disabled in the viewport
   `finally` path, including image, protocol-frame, or FreeCAD errors. Camera,
   animation, visibility, display mode, and active document restoration follow
   the same path as ordinary captures.
6. Cross-section capture remains read-only with respect to the FreeCAD document:
   it must not open a transaction, change `state_revision`, alter the DAG, or
   create persistent viewport geometry.

## Alternatives Considered

- **Hide and later re-enable an existing plane:** Rejected because FreeCAD does
  not provide the active plane placement, so an engineer-defined section could
  not be restored exactly.
- **Create temporary Part/Coin3D geometry for the cut:** Rejected because it
  risks document contamination and does not match native viewport clipping.
- **Allow only axis-aligned named sections:** Rejected because world-space
  point/normal planes cover orthogonal and arbitrary sections without a second
  representation.

## Consequences

- **Positive:** Cross-section captures use the native viewport pipeline while
  retaining exact scene restoration and deterministic validation.
- **Negative / Trade-offs:** Section capture is unavailable while the engineer
  already has a clip plane active, and the behavior depends on the installed
  FreeCAD view exposing `toggleClippingPlane`.
- **Mitigations:** Return an actionable structured error without changing the
  scene, and cover inactive, malformed, exceptional, and cleanup paths in unit
  and live GUI tests.

## Verification & Acceptance Checks

- Unit validation rejects malformed, non-finite, zero-length, and extra clip
  plane data without toggling the view.
- MCP schema and forwarding tests expose the strict `clip_plane` contract.
- A live GUI Phase 1 smoke captures a temporary world-space section, restores an
  inactive clipping state, preserves exact camera/display state, and leaves the
  document revision and geometry unchanged.
- A pre-existing active plane is not modified.
- Unit, FreeCAD headless, Ruff, append-only ADR, local pre-commit, and live Phase
  1 checks pass.
