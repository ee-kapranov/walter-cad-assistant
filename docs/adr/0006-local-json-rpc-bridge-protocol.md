# ADR-0006: Local JSON-RPC Bridge Protocol

- **Status:** Accepted
- **Date:** 2026-12-02
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`

## Context

ADR-0002 establishes an in-process, main-thread bridge and a thin external MCP proxy, but Sprint 1 also needs a precise transport contract. Framing, endpoint discovery, size limits, structured failures, request deadlines, and image encoding must be deterministic for both independent testing and safe live co-editing. FreeCAD and the MCP process may be installed or sandboxed independently, so the connection must be loopback-only and require no external service.

## Decision

1. `walter_bridge` exposes a TCP server bound only to `127.0.0.1`. The default port is `43871`; the `WALTER_BRIDGE_PORT` environment variable may override it. A port conflict is a startup error, never a silent fallback to another port.
2. Each TCP connection exchanges UTF-8 newline-delimited JSON-RPC 2.0 messages. Exactly one complete request or response is permitted per line; JSON-RPC batches are unsupported. The bridge rejects blank lines and messages larger than 16 MiB.
3. The MCP client discovers readiness by calling `walter.hello`. Its result includes the protocol version, bridge version, FreeCAD version, process ID, supported methods, active documents, and the active document's `state_revision`. No file-system discovery record is required.
4. Every request includes JSON-RPC `id`, `method`, and `params`. Every mutating method requires `expected_revision` and an optional `doc_name`. Read calls default `doc_name` to the active document.
5. Errors use JSON-RPC error responses plus a structured `data` object. `data.error_code` is one of `BRIDGE_UNAVAILABLE`, `NO_ACTIVE_DOCUMENT`, `BUSY_IN_EDIT_MODE`, `REVISION_MISMATCH`, `RECOMPUTE_FAILED`, `INVALID_REQUEST`, or `TIMEOUT_EXCEEDED`; native diagnostics, object states, console output, and the current revision are included when available.
6. The client enforces a 10-second default request deadline and a 60-second maximum unless a tool declares a stricter deadline. Network failures and timeouts are surfaced with remediation; the client reconnects explicitly but never fabricates successful results.
7. `capture_viewport` results carry PNG images as base64 strings alongside MIME type, view name, width, height, and SHA-256 digest. The MCP layer converts these payloads to MCP image content. A response must stay below the framing limit.
8. Network code only validates, queues, serializes, and waits on `concurrent.futures.Future`; all FreeCAD document, selection, GUI, camera, and Qt access occurs on the GUI thread through the QTimer dispatcher.
9. Phase 1 exposes `walter.hello`, `inspect_document`, `get_selection`, `capture_viewport`, `create_box`, and `resize_box`. Future methods require this ADR to remain compatible or a superseding ADR before release.

## Alternatives Considered

- **Unix Domain Socket:** Rejected for Sprint 1 because Flatpak/AppImage sandbox paths and cross-process discovery differ across installations; loopback TCP is consistently reachable.
- **Length-Prefixed JSON:** Rejected because newline-delimited JSON-RPC is easier to inspect, reproduce, and test while images remain size-bounded.
- **Raw PNG File Transfer:** Rejected because lifecycle, path permissions, and cleanup add failure modes; base64 payloads are sufficient for bounded viewport captures.
- **Dynamic Port Discovery File:** Rejected because sandboxed `XDG_RUNTIME_DIR` and home-directory mappings make a shared file location unreliable. An explicit fixed/overridden port plus `walter.hello` is simpler and observable.

## Consequences

- **Positive:** The protocol is inspectable, testable without FreeCAD, portable across local package formats, and extensible through one explicit versioned handshake.
- **Negative / Trade-offs:** Base64 expands image payloads, and a single fixed port prevents independently running multiple bridge instances unless one instance is explicitly configured differently.
- **Mitigations:** Enforce the 16 MiB limit and image resolution caps; allow an environment-variable port override and fail loudly on bind conflicts.

## Verification & Acceptance Checks

- `pytest -q tests/unit/test_protocol.py` verifies NDJSON framing, invalid JSON, JSON-RPC validation, size limits, and image payload validation.
- `pytest -q tests/unit/test_client.py` verifies handshake, timeout, reconnect, and structured disconnect errors without FreeCAD.
- Headless `FreeCADCmd` tests verify native writes are serialized through the dispatcher and preserve transaction/revision semantics.
- The live GUI smoke harness verifies 50 rapid mutations, one-step `Std_Undo`, `BUSY_IN_EDIT_MODE`, selection provenance, and exact camera restoration.

## Append-Only Log

- **2026-12-10 — Extended by ADR-0036:** Loopback TCP requests must carry a per-user authentication token in a top-level JSON-RPC field. Unauthenticated requests are rejected before dispatcher submission.
