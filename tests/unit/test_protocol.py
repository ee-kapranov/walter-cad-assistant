from __future__ import annotations

import pytest

from walter_bridge.protocol import (
    MAX_FRAME_BYTES,
    PARSE_ERROR,
    ProtocolViolation,
    decode_request,
    encode_message,
    request_message,
    result_message,
)


def test_ndjson_request_round_trip() -> None:
    request = decode_request(
        request_message(
            7,
            "inspect_document",
            {"depth": 1},
            auth_token="test-token",
        )
    )

    assert request.request_id == 7
    assert request.method == "inspect_document"
    assert request.params == {"depth": 1}
    assert request.auth_token == "test-token"


@pytest.mark.parametrize(
    "frame",
    [
        b"[]\n",
        b'{"jsonrpc":"2.0","id":1,"method":"inspect_document","params":[]}\n',
        b'{"jsonrpc":"1.0","id":1,"method":"inspect_document"}\n',
        b'{"jsonrpc":"2.0","id":true,"method":"inspect_document"}\n',
        b'{"jsonrpc":"2.0","id":1,"method":""}\n',
    ],
)
def test_request_validation_rejects_unsupported_shapes(frame: bytes) -> None:
    with pytest.raises(ProtocolViolation):
        decode_request(frame)


def test_invalid_json_uses_jsonrpc_parse_error() -> None:
    with pytest.raises(ProtocolViolation) as exc_info:
        decode_request(b"{\n")

    assert exc_info.value.jsonrpc_code == PARSE_ERROR


def test_frame_size_limit_is_inclusive_of_newline() -> None:
    with pytest.raises(ProtocolViolation, match="exceeds"):
        encode_message({"text": "x" * MAX_FRAME_BYTES})


def test_messages_are_single_line_and_serialize_nan_safely() -> None:
    payload = result_message("req", {"ok": True})
    assert payload.endswith(b"\n")
    assert payload.count(b"\n") == 1

    with pytest.raises(ProtocolViolation, match="serialization"):
        encode_message({"value": float("nan")})
