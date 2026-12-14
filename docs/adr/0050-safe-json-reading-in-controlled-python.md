# ADR-0050: Safe JSON Reading in Controlled Python

- **Status:** Accepted
- **Date:** 2026-12-13
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** _(None)_
- **Affected Modules:** `walter_bridge`, `tests`

## Context

The controlled Python escape hatch intentionally has no import, file, network,
or shell capabilities. Engineers and agents also need to consume existing JSON
configuration or session handoff files without weakening that restricted
namespace.

## Decision

Expose one `read_json_file(path)` function inside `execute_freecad_python`.
The helper will:

- Resolve relative paths against the configured W.A.L.T.E.R. workspace.
- Allow absolute or relative reads only within the workspace or
  `<COPILOT_HOME>/session-state`.
- Require a UTF-8 regular file.
- Reject symlinks and resolved paths outside the approved roots.
- Parse strict JSON and reject non-standard constants such as `NaN`.
- Return plain JSON values for assignment to the existing `result` dictionary.

The helper is read-only and does not expose Python file handles, directory
iteration, arbitrary filesystem attributes, or write operations.

## Alternatives Considered

- **Expose `json` plus `open`:** Rejected because it permits arbitrary file
  access and contradicts the controlled namespace boundary.
- **Expose `json.load`:** Rejected because it would still require a file object
  or equivalent filesystem primitive.
- **Keep JSON reads blocked:** Rejected because active sessions need a safe way
  to consume existing workspace and handoff JSON.

## Consequences

- **Positive:** Engineers can read known JSON inputs without generating raw
  import or file I/O code.
- **Negative:** Only workspace and Copilot session-state JSON is readable.
- **Mitigations:** Strict resolved-path checks, regular-file validation,
  UTF-8 decoding, standard JSON parsing, and focused unit tests.

## Verification & Acceptance Checks

- `PYTHONPATH=. pytest -q tests/unit/test_execution.py`
- Workspace, Copilot session-state, invalid JSON, and out-of-root reads must
  return or reject according to the ADR.
