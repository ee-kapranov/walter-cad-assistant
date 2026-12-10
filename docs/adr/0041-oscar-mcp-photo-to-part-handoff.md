# ADR-0041: OSCAR and W.A.L.T.E.R. Photo-to-Part MCP Handoff

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** Engineer / O.S.C.A.R. / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0001](0001-live-freecad-dag-source-of-truth.md), [ADR-0040](0040-bounded-topology-results-and-approval-metadata.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `skills`, `tests`, `docs`

## Context

O.S.C.A.R. and W.A.L.T.E.R. were discovered and registered as separate local
MCP servers, but the engineering handoff was incomplete. O.S.C.A.R. produced a
calibrated image path and physical plane size, while W.A.L.T.E.R. lacked a
typed native reference-image attachment operation. W.A.L.T.E.R. also returned
viewport images only as base64 payloads and deleted their temporary PNGs,
whereas O.S.C.A.R. comparison requires a readable persistent local PNG path.

## Decision

1. W.A.L.T.E.R. exposes `attach_reference_image` as a strict mutating MCP tool.
   It creates one native `Image::ImagePlane` in the active document using the
   calibrated asset path, physical width/height, orthographic plane, origin
   offset, and transparency. The operation uses the standard optimistic
   revision lock, edit-mode protection, atomic transaction, recompute check, and
   one-step Undo semantics.
   OSCAR's `origin_offset_mm` is the calibrated image bottom-left; W.A.L.T.E.R.
   translates FreeCAD's centered `ImagePlane` placement by the rotated local
   half-width/half-height so image-local `(0,0)` is exact.
2. `capture_viewport` remains a read-only-style streamed image tool when no
   output directory is supplied. When `output_dir` is supplied, it executes as
   a separately journaled external filesystem side effect, persists PNG assets
   atomically, and returns readable absolute `output_path` values without
   base64 duplication. Persistent captures may use up to 4096 pixels per
   dimension; in-memory captures retain the 2048-pixel frame limit.
   A persistent capture with `frame_object_name` selects an orthographic camera
   and derives center, camera height, and reported `pixel_scale_mm` from the
   attached calibrated image plane. The batch is staged before publication and
   rolled back if any destination replacement fails.
3. O.S.C.A.R. remains the sole owner of photo ingest, calibration, extraction,
   uncertainty inspection, engineer-confirmed context, and CAD-photo
   comparison. W.A.L.T.E.R. never reimplements image-processing decisions.
4. The mandatory photo-to-part sequence is:
   `ingest_photo_set` → `calibrate_plane` → `extract_part_features` →
   optional `inspect_feature_crop` → engineer-confirmed
   `update_part_context` → `attach_reference_image` → native parametric
   modeling → persistent orthographic `capture_viewport` → OSCAR
   `compare_cad_to_photo`.
5. The workflow is incomplete until OSCAR returns `passed = true`. Agents must
   correct native dimensions or confirmed context from the reported deviation;
   they must not raise the threshold, hide geometry, or accept a mismatched
   projection.
6. O.S.C.A.R. assets remain external read-only inputs. W.A.L.T.E.R. references
   the calibrated path but does not parse, edit, copy, or embed it through
   generated Python or shell code.

## Alternatives Considered

- **Move OSCAR functions into W.A.L.T.E.R.:** Rejected because image
  processing and native FreeCAD mutation have separate ownership and
  dependency lifecycles.
- **Always stream viewport PNGs as base64:** Rejected because OSCAR requires a
  stable local path and large calibrated views exceed practical inline payload
  sizes.
- **Trace the calibrated photo using ad-hoc generated code:** Rejected because
  it bypasses OSCAR's measured spec, strict MCP validation, and audit trail.
- **Treat persistent captures as read-only:** Rejected because publication and
  overwrite are external filesystem side effects requiring approval metadata.

## Consequences

- **Positive:** OSCAR measurements, W.A.L.T.E.R. native geometry, and visual
  comparison now form one typed MCP loop.
- **Positive:** Engineers retain one-step Undo for attached reference images and
  explicit approval for persistent viewport assets.
- **Positive:** No image-processing decision or file parsing is delegated to
  ad-hoc AI-generated code.
- **Negative / Trade-offs:** Persistent captures require a pre-existing local
  output directory and explicit overwrite permission.
- **Mitigations:** Atomic file publication, strict image signatures, bounded
  dimensions and full Pillow decode verification, revision locks, edit-mode
  checks, calibrated-camera framing, batch rollback, OSCAR path handoff, and
  machine-readable side-effect annotations.

## Verification & Acceptance Checks

- Unit tests cover strict `attach_reference_image` schema/forwarding, persistent
  viewport publication, overwrite rejection, and side-effect annotations.
- Headless FreeCAD validates native `Image::ImagePlane`, physical dimensions,
  origin placement, and revision advancement.
- OSCAR unit/E2E verification remains in the sibling OSCAR repository.
- W.A.L.T.E.R. unit, Ruff, generated site-data, ADR append-only, and headless
  suites pass.
