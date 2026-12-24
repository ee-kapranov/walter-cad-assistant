# ADR-0064: Remove KiCad Integration

- **Status:** Accepted
- **Date:** 2026-12-24
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** ADR-0048
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `skills`, `scripts`, `tests`, `docs`

## Context

The project will no longer support KiCad as an integrated ECAD dependency. Keeping the bridge active expands the MCP protocol, toolset catalog, external tool diagnostics, site metadata, skills, and maintenance surface beyond the supported product scope.

## Decision

Remove the KiCad bridge implementation and all active registrations for PCB import, PCB mounting-feature generation, board-outline export, and KiCad CLI checks. Remove KiCad from diagnostics, toolsets, skill routing, tests, planning documents, and generated website assets. Preserve ADR-0048 as immutable historical context and mark it superseded.

## Alternatives Considered

- **Option A:** Disable the tools behind a feature flag. Rejected because the API, schemas, diagnostics, and maintenance burden would remain active.
- **Option B:** Keep generic ECAD functionality without KiCad naming. Rejected because the current implementation and contracts are specifically coupled to KiCad formats and coordinates.

## Consequences

- **Positive:** The supported surface is smaller and W.A.L.T.E.R. no longer probes, invokes, or exposes KiCad-specific behavior.
- **Negative / Trade-offs:** Existing clients using the four removed MCP methods must migrate away from the integration.
- **Mitigations:** Immutable ADR-0048 records the original decision, and ADR-0064 records the intentional removal and affected API surface.

## Verification & Acceptance Checks

Focused MCP and Phase 9 unit tests pass, the static website is regenerated, and an active-code reference audit finds KiCad references only in immutable architectural history.
