# ADR-0047: Robotics URDF, SRDF, and MJCF Export

- **Status:** Accepted
- **Date:** 2026-12-12
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge/robotics.py`, `walter_mcp/server.py`, `skills`, `tests`

## Context

Robotics links require meter-based geometry and inertia tensors even though FreeCAD stores lengths in millimeters and common densities in mm-compatible units.

## Decision

W.A.L.T.E.R. exports native assembly shapes as URDF, SRDF, or MJCF XML, converts link lengths to meters, density to kg/m³, and validates positive-definite inertia tensors before writing files.

## Alternatives Considered

- **Option A:** Preserve FreeCAD units directly in URDF. Rejected because URDF/MJCF consumers require SI units.
- **Option B:** Generate mesh-only models without inertia. Rejected because simulation consumers require valid inertial metadata.

## Consequences

- **Positive:** Exported models have validated SI units and joint metadata.
- **Negative / Trade-offs:** Detailed joint limits and mesh origins require explicit future assembly metadata.
- **Mitigations:** Export exact link names and enforce a bounded revolute-axis contract.

## Verification & Acceptance Checks

Parse exported XML and assert positive-definite inertia, SI units, exact object names, and successful round-trip content checks.
