"""Loopback NDJSON TCP server running outside the FreeCAD GUI thread."""

from __future__ import annotations

import hmac
import logging
import re
import secrets
import socketserver
import threading
from concurrent.futures import TimeoutError
from typing import Any

from walter_bridge.dispatcher import (
    SESSION_MODES,
    BridgeDispatcher,
    enforce_session_mode,
    is_mutating_method,
)
from walter_bridge.protocol import (
    INTERNAL_ERROR,
    MAX_FRAME_BYTES,
    ProtocolViolation,
    WalterRpcError,
    decode_request,
    error_message,
    result_message,
)

LOGGER = logging.getLogger(__name__)
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 43871
DISPATCH_TIMEOUT_SECONDS = 60.0
CREATE_DOCUMENT_DISPATCH_TIMEOUT_SECONDS = 185.0
_AGENT_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _validate_agent_identifier(value: Any, field_name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"walter.hello {field_name} must be a valid identifier",
            data={field_name: value},
        )
    stripped = value.strip()
    if not _AGENT_IDENTIFIER_RE.match(stripped):
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"walter.hello {field_name} must be a valid identifier",
            data={field_name: value},
        )
    return stripped


class WalterRequestHandler(socketserver.StreamRequestHandler):
    """Validate and enqueue one or more requests on a client connection."""

    server: WalterTCPServer

    def handle(self) -> None:
        session_mode = "write"
        agent_role: str | None = None
        agent_name: str | None = None
        handshake_complete = False
        while True:
            frame = self.rfile.readline(MAX_FRAME_BYTES + 2)
            if not frame:
                return
            if len(frame) > MAX_FRAME_BYTES:
                self._write(
                    error_message(
                        None,
                        {
                            "code": -32000,
                            "message": f"JSON-RPC frame exceeds {MAX_FRAME_BYTES} bytes",
                            "data": {"error_code": "INVALID_REQUEST"},
                        },
                    )
                )
                return
            request_id = None
            try:
                request = decode_request(frame)
                request_id = request.request_id
                if not request.auth_token or not hmac.compare_digest(
                    request.auth_token,
                    self.server.auth_token,
                ):
                    raise WalterRpcError(
                        "UNAUTHORIZED_BRIDGE_CLIENT",
                        "W.A.L.T.E.R. bridge rejected the unauthenticated or mismatched client",
                    )
                if request.method == "walter.hello":
                    requested_mode = request.params.get("session_mode", "write")
                    if requested_mode not in SESSION_MODES:
                        raise WalterRpcError(
                            "INVALID_REQUEST",
                            "walter.hello session_mode must be 'read_only' or 'write'",
                            data={"session_mode": requested_mode},
                        )
                    requested_role = _validate_agent_identifier(
                        request.params.get("agent_role"),
                        "agent_role",
                    )
                    requested_name = _validate_agent_identifier(
                        request.params.get("agent_name"),
                        "agent_name",
                    )
                    if handshake_complete and requested_mode != session_mode:
                        raise WalterRpcError(
                            "INVALID_REQUEST",
                            "Bridge session_mode cannot change after walter.hello",
                            data={"session_mode": requested_mode},
                        )
                    if handshake_complete and (
                        (
                            "agent_role" in request.params
                            and requested_role != agent_role
                        )
                        or (
                            "agent_name" in request.params
                            and requested_name != agent_name
                        )
                    ):
                        raise WalterRpcError(
                            "INVALID_REQUEST",
                            "Bridge agent identity cannot change after walter.hello",
                            data={
                                "agent_role": requested_role,
                                "agent_name": requested_name,
                            },
                        )
                    if not handshake_complete:
                        agent_role = requested_role
                        agent_name = requested_name
                    session_mode = requested_mode
                    handshake_complete = True
                elif not handshake_complete:
                    raise WalterRpcError(
                        "SESSION_HANDSHAKE_REQUIRED",
                        "walter.hello must be the first request on a bridge connection",
                    )
                enforce_session_mode(request.method, session_mode)
                if request.method == "walter.get_request_status":
                    result = self.server.dispatcher.get_request_status(
                        request.params.get("request_id")
                    )
                else:
                    submit_kwargs: dict[str, Any] = {"session_mode": session_mode}
                    if agent_role is not None:
                        submit_kwargs["agent_role"] = agent_role
                    if agent_name is not None:
                        submit_kwargs["agent_name"] = agent_name
                    future = self.server.dispatcher.submit(
                        request.method,
                        request.params,
                        **submit_kwargs,
                    )
                    try:
                        dispatch_timeout = (
                            CREATE_DOCUMENT_DISPATCH_TIMEOUT_SECONDS
                            if request.method == "create_document"
                            else DISPATCH_TIMEOUT_SECONDS
                        )
                        result = future.result(timeout=dispatch_timeout)
                    except TimeoutError as exc:
                        raise WalterRpcError(
                            "TIMEOUT_EXCEEDED",
                            f"Main-thread dispatch exceeded {dispatch_timeout:g} seconds",
                        ) from exc
                if request.method == "walter.hello":
                    supported_methods = result.get("supported_methods")
                    if session_mode == "read_only" and isinstance(
                        supported_methods, list
                    ):
                        supported_methods = [
                            method
                            for method in supported_methods
                            if not is_mutating_method(method)
                        ]
                    result = {
                        **result,
                        "session_mode": session_mode,
                        **({"agent_role": agent_role} if agent_role is not None else {}),
                        **({"agent_name": agent_name} if agent_name is not None else {}),
                        **(
                            {"supported_methods": supported_methods}
                            if isinstance(supported_methods, list)
                            else {}
                        ),
                    }
                self._write(result_message(request.request_id, result))
            except ProtocolViolation as exc:
                self._write(
                    error_message(
                        exc.request_id,
                        {
                            "code": exc.jsonrpc_code,
                            "message": str(exc),
                            "data": {"error_code": exc.error_code},
                        },
                    )
                )
            except WalterRpcError as exc:
                self._write(error_message(request_id, exc.to_error()))
            except Exception:
                LOGGER.exception("Unhandled bridge request failure")
                self._write(
                    error_message(
                        request_id,
                        {
                            "code": INTERNAL_ERROR,
                            "message": "Internal bridge failure",
                            "data": {"error_code": "INVALID_REQUEST"},
                        },
                    )
                )

    def _write(self, payload: bytes) -> None:
        try:
            self.wfile.write(payload)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return


class WalterTCPServer(socketserver.ThreadingTCPServer):
    """Threaded socket server carrying a single main-thread dispatcher."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        address: tuple[str, int],
        dispatcher: BridgeDispatcher,
        auth_token: str,
    ) -> None:
        self.dispatcher = dispatcher
        self.auth_token = auth_token
        super().__init__(address, WalterRequestHandler)


class WalterBridgeServer:
    """Own the dispatcher timer and the daemon network server."""

    def __init__(
        self,
        dispatcher: BridgeDispatcher,
        *,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        auth_token: str | None = None,
    ) -> None:
        if host != DEFAULT_HOST:
            raise ValueError("WalterBridge may bind only to 127.0.0.1")
        self.dispatcher = dispatcher
        self.host = host
        self.port = port
        self.auth_token = (
            secrets.token_urlsafe(32) if auth_token is None else auth_token
        )
        if not isinstance(self.auth_token, str) or len(self.auth_token) < 32:
            raise ValueError("W.A.L.T.E.R. bridge auth token must be at least 32 characters")
        self._tcp_server: WalterTCPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def bound_port(self) -> int:
        if self._tcp_server is None:
            return self.port
        return int(self._tcp_server.server_address[1])

    def start(self) -> None:
        if self.running:
            return
        self.dispatcher.start()
        try:
            self._tcp_server = WalterTCPServer(
                (self.host, self.port),
                self.dispatcher,
                self.auth_token,
            )
            self._thread = threading.Thread(
                target=self._tcp_server.serve_forever,
                name="walter-rpc-server",
                daemon=True,
            )
            self._thread.start()
        except Exception:
            if self._tcp_server is not None:
                self._tcp_server.server_close()
            self._tcp_server = None
            self._thread = None
            self.dispatcher.stop()
            raise

    def stop(self) -> None:
        if self._tcp_server is not None:
            self._tcp_server.shutdown()
            self._tcp_server.server_close()
        self._tcp_server = None
        self._thread = None
        self.dispatcher.stop()

    def status(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "host": self.host,
            "port": self.bound_port,
            "recent_transactions": self.dispatcher.recent_transactions,
            "active_ai_requests": self.dispatcher.active_requests,
            "agent_status": (
                self.dispatcher.agent_status.snapshot()
                if getattr(self.dispatcher, "agent_status", None) is not None
                else None
            ),
            "background_jobs": [
                request.get("method")
                for request in self.dispatcher.active_requests
                if request.get("method") == "run_fem_analysis"
            ],
        }


def environment_port() -> int:
    import os

    raw = os.environ.get("WALTER_BRIDGE_PORT", str(DEFAULT_PORT))
    try:
        port = int(raw)
    except ValueError as exc:
        raise ValueError(f"WALTER_BRIDGE_PORT must be an integer, got {raw!r}") from exc
    if not 1 <= port <= 65535:
        raise ValueError(f"WALTER_BRIDGE_PORT must be from 1 to 65535, got {port}")
    return port


_active_server: WalterBridgeServer | None = None


def start_bridge(
    app: Any,
    gui: Any | None = None,
    *,
    port: int | None = None,
    auth_token: str | None = None,
) -> WalterBridgeServer:
    """Start the process singleton from FreeCAD's Qt main thread."""
    global _active_server
    if _active_server is not None and _active_server.running:
        return _active_server
    if auth_token is None:
        from walter_bridge.runtime import ensure_bridge_token

        auth_token = ensure_bridge_token()
    _active_server = WalterBridgeServer(
        BridgeDispatcher(app, gui),
        port=environment_port() if port is None else port,
        auth_token=auth_token,
    )
    _active_server.start()
    return _active_server


def stop_bridge() -> None:
    """Stop the process singleton if it is running."""
    global _active_server
    if _active_server is not None:
        _active_server.stop()
        _active_server = None


def active_bridge() -> WalterBridgeServer | None:
    return _active_server if _active_server is not None and _active_server.running else None
