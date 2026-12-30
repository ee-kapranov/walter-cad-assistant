"""JSON-RPC 2.0 framing shared by bridge tests and the local transport."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

MAX_FRAME_BYTES = 16 * 1024 * 1024
PROTOCOL_VERSION = "2"

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
WALTER_ERROR = -32000

REQUEST_ID_TYPES = (str, int)

ErrorCode = Literal[
    "BRIDGE_UNAVAILABLE",
    "NO_ACTIVE_DOCUMENT",
    "BUSY_IN_EDIT_MODE",
    "REVISION_MISMATCH",
    "SKETCH_CONFLICT",
    "RECOMPUTE_FAILED",
    "INVALID_REQUEST",
    "EXPORT_FAILED",
    "VERIFICATION_FAILED",
    "WORKBENCH_UNAVAILABLE",
    "SOLVER_UNAVAILABLE",
    "MESH_FAILED",
    "SOLVER_FAILED",
    "TIMEOUT_EXCEEDED",
    "VERIFIER_UNAVAILABLE",
    "REGISTRY_LOCK_TIMEOUT",
    "TOOL_SOURCE_MISMATCH",
    "PROTOCOL_VERSION_MISMATCH",
    "DOCUMENT_IO_FAILED",
    "PARTIAL_DOCUMENT",
    "ASSET_NOT_FOUND",
    "AUTHENTICATION_FAILED",
    "UNAUTHORIZED_BRIDGE_CLIENT",
    "CANCELLED",
]


class ProtocolViolation(ValueError):
    """A malformed request or response frame."""

    def __init__(
        self,
        message: str,
        *,
        jsonrpc_code: int = INVALID_REQUEST,
        error_code: ErrorCode = "INVALID_REQUEST",
        request_id: str | int | None = None,
    ) -> None:
        super().__init__(message)
        self.jsonrpc_code = jsonrpc_code
        self.error_code = error_code
        self.request_id = request_id


class WalterRpcError(RuntimeError):
    """A structured W.A.L.T.E.R. RPC failure."""

    def __init__(
        self,
        error_code: ErrorCode,
        message: str,
        *,
        data: Mapping[str, Any] | None = None,
        jsonrpc_code: int = WALTER_ERROR,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.data = dict(data or {})
        self.jsonrpc_code = jsonrpc_code

    def to_error(self) -> dict[str, Any]:
        return {
            "code": self.jsonrpc_code,
            "message": self.message,
            "data": {"error_code": self.error_code, **self.data},
        }


@dataclass(frozen=True, slots=True)
class JsonRpcRequest:
    """A validated non-batch JSON-RPC request."""

    request_id: str | int
    method: str
    params: dict[str, Any]
    auth_token: str | None


def encode_message(message: Mapping[str, Any]) -> bytes:
    """Encode one JSON object as a bounded NDJSON frame."""
    try:
        payload = json.dumps(
            dict(message),
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ProtocolViolation(f"JSON serialization failed: {exc}") from exc
    if len(payload) + 1 > MAX_FRAME_BYTES:
        raise ProtocolViolation(
            f"JSON-RPC frame exceeds {MAX_FRAME_BYTES} bytes",
        )
    return payload + b"\n"


def decode_message(frame: bytes) -> dict[str, Any]:
    """Decode one bounded NDJSON frame."""
    if len(frame) > MAX_FRAME_BYTES:
        raise ProtocolViolation(f"JSON-RPC frame exceeds {MAX_FRAME_BYTES} bytes")
    if frame.endswith(b"\n"):
        frame = frame[:-1]
    if not frame:
        raise ProtocolViolation("Empty JSON-RPC frame")
    if b"\n" in frame or b"\r" in frame:
        raise ProtocolViolation("JSON-RPC framing must contain one object per line")
    try:
        value = json.loads(frame.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise ProtocolViolation("JSON-RPC frame is not valid UTF-8") from exc
    except json.JSONDecodeError as exc:
        raise ProtocolViolation(
            f"Invalid JSON: {exc.msg}",
            jsonrpc_code=PARSE_ERROR,
        ) from exc
    if not isinstance(value, dict):
        raise ProtocolViolation("JSON-RPC batches and non-object values are unsupported")
    return value


def decode_request(frame: bytes) -> JsonRpcRequest:
    """Decode and validate a supported request."""
    value = decode_message(frame)
    request_id = value.get("id")
    if (
        value.get("jsonrpc") != "2.0"
        or not isinstance(value.get("method"), str)
        or not value["method"]
        or "id" not in value
        or isinstance(request_id, bool)
        or not isinstance(request_id, REQUEST_ID_TYPES)
    ):
        raise ProtocolViolation(
            "Request must be JSON-RPC 2.0 with a string/integer id and non-empty method",
            request_id=request_id if isinstance(request_id, REQUEST_ID_TYPES) else None,
        )
    params = value.get("params", {})
    if not isinstance(params, dict):
        raise ProtocolViolation(
            "Request params must be a JSON object",
            jsonrpc_code=INVALID_PARAMS,
            request_id=request_id,
        )
    auth_token = value.get("auth")
    if auth_token is not None and not isinstance(auth_token, str):
        raise ProtocolViolation(
            "Request auth field must be a string",
            jsonrpc_code=INVALID_PARAMS,
            request_id=request_id,
        )
    return JsonRpcRequest(
        request_id=request_id,
        method=value["method"],
        params=params,
        auth_token=auth_token,
    )


def request_message(
    request_id: str | int,
    method: str,
    params: Mapping[str, Any],
    *,
    auth_token: str | None = None,
) -> bytes:
    """Build a JSON-RPC request frame."""
    message: dict[str, Any] = {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": method,
        "params": dict(params),
    }
    if auth_token is not None:
        message["auth"] = auth_token
    return encode_message(message)


def result_message(request_id: str | int, result: Any) -> bytes:
    """Build a successful JSON-RPC response frame."""
    return encode_message({"jsonrpc": "2.0", "id": request_id, "result": result})


def error_message(
    request_id: str | int | None,
    error: Mapping[str, Any],
) -> bytes:
    """Build an unsuccessful JSON-RPC response frame."""
    return encode_message(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": dict(error),
        }
    )
