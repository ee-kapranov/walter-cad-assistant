# Architecture Decision Records (ADR)

Moved verbatim from `AGENTS.md` (§6). All significant architectural, protocol, and CAD-workflow decisions in `walter-cad-assistant` MUST be tracked in `docs/adr/`.

## When to Create a New ADR (Mandatory Triggers)

Create a new ADR **before or alongside** implementing any change that:

- Modifies the `walter_bridge` <-> `walter_mcp` RPC protocol, error schema, or threading/transaction model.
- Changes how FreeCAD objects, `VarSet` / `Spreadsheet` bindings, sketches, or TNP strategies are structured.
- Adds or changes external solver/workbench dependencies (`Gmsh`, `CalculiX`, `Assembly`, `SheetMetal`, FreeCAD version baseline).
- Alters the `walter_tools/` registry schema, hot-reloading mechanism, or AST security gate rules.
- Introduces a breaking change to any of the 5 skills in `skills/` or revises an invariant in Section 2.

_(Do NOT create ADRs for routine bug fixes, typo corrections, minor refactors, or individual CAD model edits.)_

## Naming, Lifecycle & Strict Append-Only Immutability

- **Filename:** `docs/adr/NNNN-short-kebab-title.md` (zero-padded 4-digit monotonic number, e.g., `0006-unix-socket-transport.md`).
- **Strict Append-Only Rule (Hard Invariant):** Once an ADR file (`0001-*.md` and higher) is committed, **ZERO edits, deletions, or reformatting are permitted anywhere inside existing lines** — including the header, typos, formatting, or the `Status:` field.
- **Allowed Appends Only:** New information (status transitions such as `Accepted`, `Deprecated`, `Superseded by ADR-YYYY`, or clarifying addenda) MAY ONLY be appended strictly to the **very end (EOF)** of the file under a dated `## Append-Only Log` entry.
- **Superseding Workflow:**
  1. Create the new ADR (`docs/adr/YYYY-new-decision.md`) referencing `Supersedes: ADR-XXXX`.
  2. Append a timestamped entry at the bottom of `docs/adr/XXXX-old-decision.md` (without touching any prior lines).
  3. Update the current status column in `docs/adr/README.md` (the index table is mutable; ADR files are append-only).
- **Automated Enforcement:** CI and pre-commit hooks run `scripts/check_adr_append_only.py` to reject any commit that modifies or deletes existing lines in `docs/adr/[0-9][0-9][0-9][0-9]-*.md` (excluding `0000-template.md`).
