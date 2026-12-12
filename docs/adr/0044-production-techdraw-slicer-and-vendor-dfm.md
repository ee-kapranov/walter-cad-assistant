# ADR-0044: Production TechDraw, OrcaSlicer, and Vendor DFM Contracts

- **Status:** Accepted
- **Date:** 2026-12-12
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** _(None)_
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `walter_tools`, `tests`, `docs`

## Context

Phase 7 closes the live CAD-to-fabrication gap. TechDraw sheets must become verified
production documents, OrcaSlicer must be treated as an optional local process, and
fabrication vendors must be selectable as declarative DFM rule profiles.

## Decision

- TechDraw page creation and PDF export remain native and live-DAG based.
- PDF export requires a recomputed page, a non-empty valid PDF, and a PNG preview.
- OrcaSlicer execution is optional; missing binaries return `SLICER_UNAVAILABLE`.
- Slicer results are parsed only from local CLI/G-code metadata and never fabricated.
- Vendor DFM rules are declarative JSON profiles loaded by name; violations retain
  native `FaceN`/`EdgeN` sub-elements for live highlighting.
- `audit_dfm` accepts `vendor_profile` and reports the resolved profile with its
  effective rules.

## Alternatives Considered

- **External CAD/factory viewer:** Rejected; geometry must remain anchored to FreeCAD.
- **Hard-coded vendor thresholds:** Rejected; profiles must be inspectable and extensible.
- **Synchronous unbounded slicing:** Rejected; OrcaSlicer is deadline-bounded.

## Consequences

- **Positive:** Deterministic drawings, print estimates, and vendor-aware violations.
- **Negative / Trade-offs:** Vendor behavior depends on profile maintenance and slicer version.
- **Mitigations:** Profile names are explicit, CLI availability is checked up front,
  and failures return structured diagnostics.

## Verification & Acceptance Checks

- `pytest tests/unit/`
- `freecadcmd -c "import pytest, sys; sys.exit(pytest.main(['tests/headless/', 'walter_tools/tests/']))"`
- `python scripts/check_adr_append_only.py`
- `./scripts/verify_local.sh`
