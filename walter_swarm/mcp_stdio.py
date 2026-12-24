"""Minimal role-isolated MCP stdio client for LM Studio swarm workers."""

from __future__ import annotations

import json
import math
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from contextlib import suppress
from pathlib import Path
from typing import IO, Any

from walter_bridge.runtime import sanitize_launch_environment

MCP_PROTOCOL_VERSION = "2025-06-18"
MAX_STDIO_MESSAGE_BYTES = 8 * 1024 * 1024


class MCPStdioError(RuntimeError):
    """A bounded MCP transport or protocol failure."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str,
        details: Any | None = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.details = details


def resolve_walter_mcp_command(role_id: str) -> list[str]:
    """Resolve the installed CLI without depending on the project CWD."""
    executable = shutil.which("walter")
    if executable is not None:
        return [executable, "mcp", "--role", role_id]
    package_root = Path(__file__).resolve().parents[1]
    if (package_root / "walter_mcp" / "__main__.py").is_file():
        return [sys.executable, "-m", "walter_mcp", "--role", role_id]
    raise MCPStdioError(
        "W.A.L.T.E.R. MCP command could not be resolved",
        error_code="MCP_COMMAND_NOT_FOUND",
        details={"command": "walter mcp", "role": role_id},
    )


class MCPStdioClient:
    """Synchronously drive one stdio MCP child with strict lifecycle bounds."""

    def __init__(
        self,
        role_id: str,
        *,
        cwd: Path | None = None,
        total_deadline: float | None = None,
        handshake_timeout: float = 10.0,
        command: list[str] | None = None,
        shutdown_timeout: float = 2.0,
    ) -> None:
        self.role_id = role_id
        self.cwd = cwd
        self.total_deadline = total_deadline
        self.handshake_timeout = handshake_timeout
        self.command = list(command or resolve_walter_mcp_command(role_id))
        self.shutdown_timeout = shutdown_timeout
        self.process: subprocess.Popen[str] | None = None
        self._events: queue.Queue[tuple[str, object]] = queue.Queue()
        self._stderr: deque[str] = deque(maxlen=100)
        self._reader_threads: list[threading.Thread] = []
        self._next_id = 1
        self._closed = False

    def __enter__(self) -> MCPStdioClient:
        self.start()
        return self

    def __exit__(
        self,
        _exc_type: object,
        _exc_value: object,
        _traceback: object,
    ) -> None:
        self.close()

    def start(self) -> None:
        if self.process is not None:
            raise MCPStdioError(
                "MCP client is already started",
                error_code="MCP_PROTOCOL_ERROR",
            )
        environment = sanitize_launch_environment(os.environ)
        environment["WALTER_SWARM_ROLE"] = self.role_id
        try:
            self.process = subprocess.Popen(
                self.command,
                cwd=self.cwd,
                env=environment,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="strict",
                bufsize=1,
                start_new_session=os.name != "nt",
            )
        except OSError as exc:
            raise MCPStdioError(
                "MCP stdio process could not be started",
                error_code="MCP_START_FAILED",
                details={"command": self.command[0], "role": self.role_id},
            ) from exc
        try:
            self._reader_threads = [
                threading.Thread(
                    target=self._read_stdout,
                    args=(self.process.stdout,),
                    daemon=True,
                    name="walter-mcp-stdout",
                ),
                threading.Thread(
                    target=self._read_stderr,
                    args=(self.process.stderr,),
                    daemon=True,
                    name="walter-mcp-stderr",
                ),
            ]
            for thread in self._reader_threads:
                thread.start()
            initialized = self._request(
                "initialize",
                {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {
                        "name": "walter-swarm",
                        "version": "1.0",
                    },
                },
                timeout=self.handshake_timeout,
            )
            if (
                not isinstance(initialized, dict)
                or initialized.get("protocolVersion") != MCP_PROTOCOL_VERSION
            ):
                raise MCPStdioError(
                    "MCP server negotiated an incompatible protocol version",
                    error_code="MCP_PROTOCOL_ERROR",
                    details=initialized,
                )
            self._notify("notifications/initialized", {})
        except BaseException:
            self.close()
            raise

    def list_tools(self, *, timeout: float | None = None) -> list[dict[str, Any]]:
        result = self._request("tools/list", {}, timeout=timeout)
        tools = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(tools, list) or not all(
            isinstance(tool, dict) for tool in tools
        ):
            raise MCPStdioError(
                "MCP tools/list returned an invalid result",
                error_code="MCP_PROTOCOL_ERROR",
                details=result,
            )
        return list(tools)

    def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        result = self._request(
            "tools/call",
            {"name": name, "arguments": arguments},
            timeout=timeout,
        )
        if not isinstance(result, dict):
            raise MCPStdioError(
                "MCP tools/call returned an invalid result",
                error_code="MCP_PROTOCOL_ERROR",
                details=result,
            )
        return result

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        process = self.process
        if process is None:
            return
        if process.stdin is not None and not process.stdin.closed:
            with suppress(BrokenPipeError, OSError):
                process.stdin.close()
        if process.poll() is None:
            if os.name == "nt":
                with suppress(OSError):
                    process.terminate()
            else:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=self.shutdown_timeout)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    with suppress(OSError):
                        process.kill()
                else:
                    with suppress(ProcessLookupError):
                        os.killpg(process.pid, signal.SIGKILL)
                with suppress(subprocess.TimeoutExpired):
                    process.wait(timeout=self.shutdown_timeout)
        for thread in self._reader_threads:
            thread.join(timeout=0.25)

    def _deadline(self, timeout: float | None) -> float:
        request_deadline = (
            time.monotonic() + timeout if timeout is not None else float("inf")
        )
        deadline = min(request_deadline, self.total_deadline or float("inf"))
        if deadline <= time.monotonic():
            raise MCPStdioError(
                "MCP request deadline expired",
                error_code="MCP_TIMEOUT",
                details={"role": self.role_id, "command": self.command[0]},
            )
        return deadline

    def _send(self, message: dict[str, Any]) -> None:
        process = self.process
        if process is None or process.stdin is None:
            raise MCPStdioError(
                "MCP process is not available",
                error_code="MCP_PROCESS_EXITED",
            )
        encoded = json.dumps(message, ensure_ascii=False, separators=(",", ":"))
        if len(encoded.encode("utf-8")) > MAX_STDIO_MESSAGE_BYTES:
            raise MCPStdioError(
                "MCP request exceeds the stdio frame limit",
                error_code="MCP_FRAME_TOO_LARGE",
                details={"bytes": len(encoded.encode("utf-8"))},
            )
        try:
            process.stdin.write(encoded + "\n")
            process.stdin.flush()
        except (BrokenPipeError, OSError, ValueError) as exc:
            raise MCPStdioError(
                "MCP process closed stdin",
                error_code="MCP_PROCESS_EXITED",
                details=self.stderr_text(),
            ) from exc

    def _notify(self, method: str, params: dict[str, Any]) -> None:
        self._send(
            {"jsonrpc": "2.0", "method": method, "params": params}
        )

    def _request(
        self,
        method: str,
        params: dict[str, Any],
        *,
        timeout: float | None,
    ) -> Any:
        request_id = self._next_id
        self._next_id += 1
        deadline = self._deadline(timeout)
        self._send(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": method,
                "params": params,
            }
        )
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise MCPStdioError(
                    f"MCP {method} timed out",
                    error_code="MCP_TIMEOUT",
                    details={"method": method, "role": self.role_id},
                )
            try:
                event, value = self._events.get(
                    timeout=None if math.isinf(deadline) else remaining
                )
            except queue.Empty as exc:
                raise MCPStdioError(
                    f"MCP {method} timed out",
                    error_code="MCP_TIMEOUT",
                    details={"method": method, "role": self.role_id},
                ) from exc
            if event == "error":
                raise MCPStdioError(
                    str(value),
                    error_code="MCP_PROTOCOL_ERROR",
                    details=self.stderr_text(),
                )
            if event == "exit":
                raise MCPStdioError(
                    "MCP process exited before responding",
                    error_code="MCP_PROCESS_EXITED",
                    details={"method": method, "stderr": self.stderr_text()},
                )
            if event != "message" or not isinstance(value, dict):
                continue
            if value.get("id") != request_id:
                continue
            if value.get("jsonrpc") != "2.0":
                raise MCPStdioError(
                    "MCP response has an invalid JSON-RPC version",
                    error_code="MCP_PROTOCOL_ERROR",
                    details=value,
                )
            if "error" in value:
                error = value["error"]
                raise MCPStdioError(
                    f"MCP {method} failed",
                    error_code="MCP_RPC_ERROR",
                    details=error,
                )
            if "result" not in value:
                raise MCPStdioError(
                    "MCP response has no result",
                    error_code="MCP_PROTOCOL_ERROR",
                    details=value,
                )
            return value["result"]

    def _read_stdout(self, stream: IO[str] | None) -> None:
        if stream is None:
            self._events.put(("exit", None))
            return
        try:
            while True:
                line = stream.readline(MAX_STDIO_MESSAGE_BYTES + 1)
                if not line:
                    break
                if len(line.encode("utf-8")) > MAX_STDIO_MESSAGE_BYTES:
                    self._events.put(
                        ("error", "MCP response exceeded the stdio frame limit")
                    )
                    break
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    decoded = json.loads(stripped)
                except (json.JSONDecodeError, UnicodeError) as exc:
                    self._events.put(("error", f"Invalid MCP JSON: {exc}"))
                    break
                if not isinstance(decoded, dict):
                    self._events.put(
                        ("error", "MCP response must be a JSON object")
                    )
                    break
                self._events.put(("message", decoded))
        finally:
            self._events.put(("exit", None))

    def _read_stderr(self, stream: IO[str] | None) -> None:
        if stream is None:
            return
        try:
            for line in stream:
                cleaned = line.rstrip()
                if cleaned:
                    self._stderr.append(cleaned)
        except (OSError, ValueError):
            pass

    def stderr_text(self) -> str:
        return "\n".join(self._stderr)[-8000:]
