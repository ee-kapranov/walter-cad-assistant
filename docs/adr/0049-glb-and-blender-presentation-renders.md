# ADR-0049: GLB Manufacturing Export and Blender Presentation Renders

- **Status:** Accepted
- **Date:** 2026-12-12
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge/exporter.py`, `walter_mcp/server.py`, `walter_tools/tools/export`, `tests`

## Context

Web viewers and presentation workflows need a portable, color-bearing model and optional studio render automation.

## Decision

`export_manufacturing(format="glb")` writes a glTF 2.0 binary with native object names, mesh data, and bounded verification metadata. Blender rendering is an optional reusable tool that reports unavailable when Blender is absent.

## Alternatives Considered

- **Option A:** Treat STL as a GLB substitute. Rejected because STL has no glTF structure or object/material semantics.
- **Option B:** Require Blender for every export. Rejected because GLB must remain available as a local native export.

## Consequences

- **Positive:** GLB is immediately available to web viewers and Blender workflows.
- **Negative / Trade-offs:** Initial material/animation fidelity is limited to mesh nodes and names.
- **Mitigations:** Preserve source object names and expose an optional Blender turntable/still pipeline.

## Verification & Acceptance Checks

Validate the GLB `glTF` header, version 2, byte size, and bounding-box parity.
