# ADR-0066: LM Studio Stdio MCP Worker Loop

- **Status:** Proposed
- **Date:** 2026-12-24
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Affected Modules:** `walter_swarm`, `walter_mcp`, `tests`, `docs`

## Context

The `lmstudio_api` swarm backend currently sends one text-only
`/v1/chat/completions` request and returns a `WorkerVerdict` from the final
text. This keeps the request local, but it does not let MCP-enabled workers
inspect the live FreeCAD state or perform their role-authorized actions.
Passing an MCP configuration to a generic OpenAI-compatible HTTP client is
not sufficient because LM Studio communicates only with the HTTP model
endpoint; the swarm process must own the MCP lifecycle and tool-call loop.

The HTTP backend must remain loopback-only, must not add cloud behavior, and
must preserve the zero-MCP guarantee for roles with `access_mode="none"`.
MCP-enabled roles must retain the existing role toolset filtering and the
bridge's second read-only enforcement rather than bypassing either layer.
Tool output can include snapshots or base64 data, so an unbounded conversation
loop could exhaust a local model context or strand a child process.

## Decision

1. `lmstudio_api` is a role-isolated worker with an explicit stdio MCP
   lifecycle. For MCP-enabled roles, the swarm backend resolves the
   installed `walter` command independently of the project working directory
   and starts exactly one `walter mcp --role <role_id>` child with a sanitized
   AppImage/Flatpak environment. No child is started for
   `access_mode="none"` roles.
2. The stdio client uses standard JSON-RPC 2.0 MCP framing. It sends
   `initialize`, then `notifications/initialized`, and supports `tools/list`
   and sequential `tools/call` requests. Requests have per-call deadlines;
   concurrent tool calls are forbidden so only one FreeCAD operation is in
   flight.
3. MCP tool definitions are converted to OpenAI-compatible function tools.
   `tools/list` remains the authoritative role capability surface exposed by
   `walter_mcp`. The existing MCP role dispatch check and bridge session-mode
   check remain the Defense-in-Depth double lock, including
   `ROLE_WRITE_FORBIDDEN` for read-only mutation attempts.
4. Roles with `access_mode="none"` send exactly one chat-completions request,
   omit the `tools` field entirely, spawn no `walter mcp` process, and require
   a strictly valid final `WorkerVerdict`.
5. MCP-enabled roles use a bounded conversation loop. The trusted user
   configuration may set `max_tool_turns`, with a backward-compatible default
   of 16. The existing total `timeout_seconds` is the absolute budget for the
   complete worker step, including HTTP, stdio, and tool execution.
6. Each model-returned tool call is executed in order. Its result is sanitized
   and truncated before insertion into the next `role="tool"` message so
   image, snapshot, or base64 payloads cannot consume the local context
   window. Repeated identical failing calls are aborted after three
   consecutive occurrences with structured diagnostics.
7. Final assistant output is accepted only when there are no tool calls and
   the content strictly validates as the packet's `WorkerVerdict`, including
   role and process-profile identity.
8. Structured errors distinguish at least `LMSTUDIO_UNREACHABLE`,
   `LMSTUDIO_NO_MODEL_LOADED`, and
   `LMSTUDIO_TOOL_CALLING_UNSUPPORTED`. The backend never starts or restarts
   LM Studio implicitly.
9. LM Studio endpoints are independently revalidated at runtime and must be
   HTTP(S) URLs on `127.0.0.1`, `localhost`, or `::1`, without credentials,
   query parameters, or fragments. The 100% local invariant applies to every
   backend call, not only config-file parsing.
10. Child cleanup runs in `finally`: close stdin, call `terminate()`, wait for
    a bounded interval, then call `kill()` if still alive. Timeout, protocol,
    HTTP, tool, and verdict failures must leave no orphan `walter mcp`
    process.
11. `walter swarm doctor` reports the LM Studio backend as
    `stdio MCP tool-call loop over loopback HTTP API` and performs a
    non-blocking live probe for HTTP reachability, loaded-model count, and
    `lms` availability. Its offline remediation hint is
    `lms server start --bind 127.0.0.1 --port 1234`.

## Alternatives Considered

- **Keep text-only LM Studio verdicts:** Rejected because role-isolated MCP
  workers cannot inspect or modify the live CAD document through their
  approved toolset.
- **Run an MCP gateway as a network service:** Rejected because it adds a
  listener, a second lifecycle, broader attack surface, and unnecessary state
  outside the one-worker lease.
- **Let the model call arbitrary tools by prompt text:** Rejected because it
  would be untyped, unverifiable, and unable to preserve the role-filtered
  MCP boundary.
- **Start LM Studio implicitly on first use:** Rejected because a worker
  must diagnose missing local infrastructure, not mutate the engineer's host
  process state without explicit instruction.
- **Permit unlimited tool turns until timeout:** Rejected because repetitive
  failures can burn tokens and leave the conversation active for the entire
  timeout budget.

## Consequences

- **Positive:** LM Studio becomes a full swarm worker while preserving the
  same role isolation and defense-in-depth controls as CLI backends.
- **Positive:** Tool-call behavior is deterministic, sequential, bounded, and
  testable without a live model or FreeCAD GUI.
- **Positive:** The no-MCP roles retain stronger isolation and have no child
  process or tool schema in their request.
- **Negative / Trade-offs:** The swarm backend now owns MCP framing,
  subprocess deadlines, tool-result shaping, and teardown correctness.
- **Negative / Trade-offs:** Some LM Studio-compatible models may advertise
  OpenAI responses but reject function tools; these models fail clearly rather
  than silently falling back to unverified text behavior.
- **Mitigations:** Use only the Python standard library, reuse existing role
  toolsets and environment sanitization, keep all mutations inside existing
  bridge transactions, and cover success and every failure/cleanup path with
  offline unit tests.

## Verification & Acceptance Checks

- `PYTHONPATH=. pytest tests/unit/test_swarm.py -v` covers multi-turn tool
  calling, zero-MCP roles, double-lock rejection, turn and repeated-error
  guards, unsupported tool calling, offline LM Studio, loopback enforcement,
  and subprocess cleanup on success, failure, and timeout.
- `./scripts/verify_local.sh` remains the repository-wide acceptance check.
- The `local` MCP toolset remains exactly 16 tools; this decision adds no MCP
  tool.
- `walter swarm doctor` reports the stdio MCP tool-call loop mode and a
  non-blocking live loopback probe.
- No `.github/workflows` files are added or modified, and no existing ADR
  content is edited.

## Append-Only Log

- **2026-12-27:** Superseded by [ADR-0071](0071-native-antigravity-custom-agents-and-domain-profiles.md). Replaced standalone `walter_swarm/` orchestration with native Gemini Antigravity custom agents and on-demand `knowledge/domains/` profiles while preserving the defense-in-depth read-only MCP/Bridge lock.
