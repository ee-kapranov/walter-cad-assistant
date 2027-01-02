"""Synchronous reconnecting JSON-RPC client for the live bridge."""

from __future__ import annotations

import itertools
import os
import socket
import threading
import time
from typing import Any
from uuid import uuid4

from walter_bridge.protocol import (
    MAX_FRAME_BYTES,
    PROTOCOL_VERSION,
    ProtocolViolation,
    decode_message,
    request_message,
)
from walter_bridge.runtime import read_bridge_token
from walter_mcp.audit import audit_log, result_summary
from walter_mcp.toolsets import normalize_agent_identifier

_RETRY_SAFE_METHODS = {
    "walter.hello",
    "walter.get_request_status",
    "get_workbench_capabilities",
    "inspect_document",
    "query_document",
    "query_sub_elements",
    "get_selection",
    "capture_viewport",
    "audit_geometry",
    "brep_local_clearance",
    "audit_dfm",
    "get_fem_capabilities",
    "search_reusable_tools",
    "get_background_job_status",
}
_MUTATING_METHODS = {
    "create_box",
    "resize_box",
    "cleanup_model_tree",
    "create_body",
    "attach_reference_image",
    "create_varset",
    "set_parameter",
    "set_object_property",
    "create_sketch",
    "add_sketch_geometry_and_constraints",
    "add_datum_plane",
    "add_pad",
    "add_pocket",
    "add_revolution",
    "add_loft",
    "add_pattern",
    "add_dressup",
    "add_countersunk_hole_pattern",
    "create_assembly",
    "add_assembly_component",
    "add_assembly_joint",
    "add_sheetmetal_base_wall",
    "add_sheetmetal_bend",
    "unfold_sheetmetal",
    "execute_freecad_python",
    "run_fem_analysis",
    "create_techdraw_page",
    "run_reusable_tool",
    "save_document_as",
    "create_document",
    "export_manufacturing",
    "export_semantic_snapshot",
    "export_techdraw_pdf",
    "open_document",
    "activate_document",
    "capture_viewport_asset",
    "create_cam_job",
    "add_cam_toolbit",
    "add_cam_operation",
    "export_gcode",
    "add_fastener",
    "add_fastener_to_holes",
    "export_robotics_model",
    "slice_for_3d_printing",
    "set_agent_status",
    "cancel_background_job",
}
_EXTERNAL_SIDE_EFFECT_METHODS = {
    "export_manufacturing",
    "export_semantic_snapshot",
    "export_techdraw_pdf",
    "capture_viewport_asset",
}


class WalterClientError(RuntimeError):
    """A clear bridge-client or remote structured failure."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "BRIDGE_UNAVAILABLE",
        data: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.data = dict(data or {})


class WalterClient:
    """One persistent loopback connection with a single-request lock."""

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int | None = None,
        timeout: float | None = None,
        auth_token: str | None = None,
        session_mode: str = "write",
        agent_role: str | None = None,
        agent_name: str | None = None,
    ) -> None:
        if host != "127.0.0.1":
            raise ValueError("WalterClient connects only to 127.0.0.1")
        raw_port = port if port is not None else int(os.environ.get("WALTER_BRIDGE_PORT", "43871"))
        if not 1 <= raw_port <= 65535:
            raise ValueError(f"Invalid Walter bridge port: {raw_port}")
        resolved_timeout = (
            float(os.environ.get("WALTER_BRIDGE_TIMEOUT", "10.0"))
            if timeout is None
            else timeout
        )
        if resolved_timeout <= 0 or resolved_timeout > 60:
            raise ValueError("timeout must be greater than zero and at most 60 seconds")
        if session_mode not in {"read_only", "write"}:
            raise ValueError("session_mode must be 'read_only' or 'write'")
        normalized_role = normalize_agent_identifier(
            agent_role,
            field_name="agent_role",
        )
        normalized_name = normalize_agent_identifier(
            agent_name,
            field_name="agent_name",
        )
        self.host = host
        self.port = raw_port
        self.timeout = resolved_timeout
        self.auth_token = auth_token
        self.session_mode = session_mode
        self.agent_role = normalized_role
        self.agent_name = normalized_name
        self._auth_token_explicit = auth_token is not None
        self._socket: socket.socket | None = None
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._buffer = b""
        self.bridge_instance_id: str | None = None

    def close(self) -> None:
        with self._lock:
            self._close_unlocked()

    def _close_unlocked(self) -> None:
        self.bridge_instance_id = None
        if self._socket is not None:
            try:
                self._socket.close()
            finally:
                self._socket = None
                self._buffer = b""

    def _hello_params(self, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        params: dict[str, Any] = dict(extra or {})
        params.setdefault("session_mode", self.session_mode)
        if self.agent_role is not None:
            params.setdefault("agent_role", self.agent_role)
        if self.agent_name is not None:
            params.setdefault("agent_name", self.agent_name)
        return params

    def _connect_unlocked(self) -> None:
        if self.auth_token is None:
            self.auth_token = self._discover_auth_token()
        if self.auth_token is None:
            raise WalterClientError(
                "W.A.L.T.E.R. bridge token is unavailable. Restart the bridge "
                "from FreeCAD and refresh the MCP registration.",
                error_code="AUTHENTICATION_FAILED",
            )
        sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        sock.settimeout(self.timeout)
        self._socket = sock
        self._buffer = b""
        try:
            hello = self._exchange_unlocked(
                "walter.hello",
                self._hello_params(),
            )
        except WalterClientError as exc:
            if (
                exc.error_code == "UNAUTHORIZED_BRIDGE_CLIENT"
                and not self._auth_token_explicit
            ):
                self.auth_token = self._discover_auth_token()
                hello = self._exchange_unlocked(
                    "walter.hello",
                    self._hello_params(),
                )
            else:
                raise
        actual = hello.get("protocol_version")
        if actual != PROTOCOL_VERSION:
            self._close_unlocked()
            raise WalterClientError(
                "W.A.L.T.E.R. bridge protocol version is incompatible",
                error_code="PROTOCOL_VERSION_MISMATCH",
                data={
                    "expected_protocol_version": PROTOCOL_VERSION,
                    "actual_protocol_version": actual,
                },
            )
        self.bridge_instance_id = str(hello.get("bridge_instance_id") or "")

    @staticmethod
    def _discover_auth_token() -> str | None:
        try:
            return read_bridge_token()
        except ValueError as exc:
            raise WalterClientError(
                str(exc),
                error_code="AUTHENTICATION_FAILED",
            ) from exc

    def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        if timeout is not None and (timeout <= 0 or timeout > 240):
            raise ValueError("timeout must be greater than zero and at most 240 seconds")
        request_params = dict(params or {})
        if method == "walter.hello":
            request_params = self._hello_params(request_params)
        if method in _MUTATING_METHODS and self.session_mode == "read_only":
            raise WalterClientError(
                f"{method} is forbidden for a read-only W.A.L.T.E.R. role",
                error_code="ROLE_WRITE_FORBIDDEN",
                data={"method": method, "session_mode": self.session_mode},
            )
        request_id = None
        effective_timeout = timeout if timeout is not None else self.timeout
        if method in _MUTATING_METHODS:
            request_id = str(uuid4())
            request_params["request_id"] = request_id
            request_params["deadline_ms"] = int(
                (time.time() + effective_timeout) * 1000
            )
        with self._lock:
            if self._socket is None:
                try:
                    self._connect_unlocked()
                except OSError as exc:
                    self._close_unlocked()
                    raise WalterClientError(
                        f"Cannot connect to W.A.L.T.E.R. bridge at {self.host}:{self.port}. "
                        "Start WalterBridge in FreeCAD."
                    ) from exc
            previous_socket_timeout = None
            if timeout is not None and self._socket is not None:
                get_timeout = getattr(self._socket, "gettimeout", None)
                if callable(get_timeout):
                    previous_socket_timeout = get_timeout()
                self._socket.settimeout(timeout)
            try:
                return self._exchange_unlocked(method, request_params)
            except TimeoutError as exc:
                self._close_unlocked()
                if method not in _RETRY_SAFE_METHODS:
                    raise WalterClientError(
                        "W.A.L.T.E.R. request timed out after it was sent; the "
                        "operation outcome is uncertain and was not retried.",
                        error_code="TIMEOUT_EXCEEDED",
                        data={
                            "method": method,
                            "request_outcome": "unknown",
                            "request_id": request_id,
                        },
                    ) from exc
                raise WalterClientError(
                    f"W.A.L.T.E.R. bridge request {method!r} timed out after "
                    f"{effective_timeout:g}s; FreeCAD's main thread may still be busy. "
                    "Request was not retried to avoid queuing duplicate work.",
                    error_code="TIMEOUT_EXCEEDED",
                    data={
                        "method": method,
                        "timeout_seconds": effective_timeout,
                    },
                ) from exc
            except (ConnectionError, OSError) as exc:
                self._close_unlocked()
                if method not in _RETRY_SAFE_METHODS:
                    raise WalterClientError(
                        "W.A.L.T.E.R. connection failed after the request was sent; "
                        "the operation outcome is uncertain and was not retried.",
                        error_code="BRIDGE_UNAVAILABLE",
                        data={
                            "method": method,
                            "request_outcome": "unknown",
                            "request_id": request_id,
                        },
                    ) from exc
                try:
                    self._connect_unlocked()
                    if timeout is not None and self._socket is not None:
                        self._socket.settimeout(timeout)
                    return self._exchange_unlocked(method, request_params)
                except (ConnectionError, TimeoutError, OSError) as reconnect_exc:
                    self._close_unlocked()
                    raise WalterClientError(
                        "W.A.L.T.E.R. bridge disconnected and could not reconnect. "
                        "Start WalterBridge in FreeCAD and retry.",
                    ) from reconnect_exc
            finally:
                if (
                    self._socket is not None
                    and timeout is not None
                    and previous_socket_timeout is not None
                ):
                    self._socket.settimeout(previous_socket_timeout)

    def _exchange_unlocked(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if self._socket is None:
            raise ConnectionError("Walter client has no socket")
        request_id = next(self._ids)
        started = time.perf_counter()
        agent_fields: dict[str, Any] = {}
        if self.agent_role is not None:
            agent_fields["agent_role"] = self.agent_role
        if self.agent_name is not None:
            agent_fields["agent_name"] = self.agent_name
        try:
            try:
                self._socket.sendall(
                    request_message(
                        request_id,
                        method,
                        params,
                        auth_token=self.auth_token,
                    )
                )
            except TimeoutError as exc:
                raise TimeoutError("Walter bridge request timed out while sending") from exc
            response = self._read_unlocked()
            if response.get("id") != request_id:
                raise WalterClientError(
                    "Walter bridge response id did not match the request",
                    error_code="INVALID_REQUEST",
                    data={"expected_id": request_id, "actual_id": response.get("id")},
                )
            error = response.get("error")
            if isinstance(error, dict):
                data = error.get("data") if isinstance(error.get("data"), dict) else {}
                error_code = str(data.get("error_code") or "INVALID_REQUEST")
                message = str(error.get("message") or "Walter bridge request failed")
                if error_code == "UNAUTHORIZED_BRIDGE_CLIENT":
                    message = (
                        f"{message}. Re-run 'walter mcp --pair-bridge' from the "
                        "same user profile, then restart or rotate the FreeCAD "
                        "bridge pairing token."
                    )
                raise WalterClientError(
                    message,
                    error_code=error_code,
                    data=data,
                )
            result = response.get("result")
            if not isinstance(result, dict):
                raise WalterClientError(
                    "Walter bridge result must be a JSON object",
                    error_code="INVALID_REQUEST",
                )
        except BaseException as exc:
            audit_log.record(
                "bridge_call",
                status="error",
                duration_ms=(time.perf_counter() - started) * 1000,
                bridge_request_id=request_id,
                method=method,
                mutates_live_document=(
                    method in _MUTATING_METHODS
                    and method not in _EXTERNAL_SIDE_EFFECT_METHODS
                ),
                has_external_side_effect=(
                    method in _EXTERNAL_SIDE_EFFECT_METHODS
                ),
                params=params,
                error_type=type(exc).__name__,
                error_code=getattr(exc, "error_code", None),
                error=str(exc),
                **agent_fields,
            )
            raise
        audit_log.record(
            "bridge_call",
            status="ok",
            duration_ms=(time.perf_counter() - started) * 1000,
            bridge_request_id=request_id,
            method=method,
            mutates_live_document=(
                method in _MUTATING_METHODS
                and method not in _EXTERNAL_SIDE_EFFECT_METHODS
            ),
            has_external_side_effect=method in _EXTERNAL_SIDE_EFFECT_METHODS,
            params=params,
            result_id=audit_log.store_result(
                method=method,
                bridge_request_id=request_id,
                result=result,
            ),
            result=result_summary(result),
            **agent_fields,
        )
        return result

    def _read_unlocked(self) -> dict[str, Any]:
        if self._socket is None:
            raise ConnectionError("Walter client has no socket")
        while b"\n" not in self._buffer:
            try:
                chunk = self._socket.recv(65536)
            except TimeoutError as exc:
                raise TimeoutError("Walter bridge request timed out") from exc
            if not chunk:
                raise ConnectionError("Walter bridge closed the connection")
            self._buffer += chunk
            if len(self._buffer) > MAX_FRAME_BYTES:
                raise WalterClientError(
                    f"Walter bridge response exceeded {MAX_FRAME_BYTES} bytes",
                    error_code="INVALID_REQUEST",
                )
        line, self._buffer = self._buffer.split(b"\n", 1)
        try:
            response = decode_message(line)
        except ProtocolViolation as exc:
            raise WalterClientError(
                f"Malformed Walter bridge response: {exc}",
                error_code="INVALID_REQUEST",
            ) from exc
        if response.get("jsonrpc") != "2.0":
            raise WalterClientError(
                "Malformed Walter bridge response version",
                error_code="INVALID_REQUEST",
            )
        return response
