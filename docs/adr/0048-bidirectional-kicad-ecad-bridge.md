# ADR-0048: Bidirectional KiCad MCAD and ECAD Bridge

- **Status:** Accepted
- **Date:** 2026-12-12
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge/ecad.py`, `walter_mcp/server.py`, `walter_tools/tools/ecad`, `skills`, `tests`

## Context

KiCad and FreeCAD use opposite Y-axis conventions and independent native PCB/enclosure representations.

## Decision

The KiCad bridge imports board mounting holes and outlines as native FreeCAD objects, generates native mounting standoffs, exports 1:1 DXF edge cuts, and optionally invokes `kicad-cli`. Coordinate conversion is explicit and hole centers are verified within 0.01 mm.

## Alternatives Considered

- **Option A:** Import KiCad geometry as dumb STEP solids. Rejected because it loses native hole and enclosure editability.
- **Option B:** Implicitly assume matching coordinates. Rejected because it corrupts Y-down to Y-up mappings.

## Consequences

- **Positive:** Mechanical and ECAD geometry remain synchronized through explicit native objects.
- **Negative / Trade-offs:** Full footprint/component STEP import depends on available KiCad CLI and FreeCAD STEP capabilities.
- **Mitigations:** The first implementation imports board holes/outlines and mounting features with bounded, explicit contracts.

## Verification & Acceptance Checks

Import a PCB with four mounting holes, generate standoffs, run `audit_geometry`, and assert hole-center alignment below 0.01 mm.

## Append-Only Log

- **2026-12-24 — Superseded:** Superseded by ADR-0064 (`0064-remove-kicad-integration.md`). The KiCad integration is removed from active code, MCP surfaces, diagnostics, routing, tests, and current planning.
