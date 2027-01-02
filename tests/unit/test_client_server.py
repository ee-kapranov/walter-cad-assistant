from __future__ import annotations

import asyncio
import base64
import json
import socket
import threading
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from walter_bridge.protocol import request_message
from walter_bridge.server import WalterBridgeServer
from walter_mcp.audit import AuditMiddleware, McpAuditLog
from walter_mcp.client import WalterClient, WalterClientError
from walter_mcp.project_memory import ProjectMemoryError
from walter_mcp.server import ClipPlaneInput
from walter_mcp.server import activate_document as activate_document_tool
from walter_mcp.server import add_assembly_component as add_assembly_component_tool
from walter_mcp.server import append_project_memory as append_project_memory_tool
from walter_mcp.server import attach_reference_image as attach_reference_image_tool
from walter_mcp.server import audit_dfm as audit_dfm_tool
from walter_mcp.server import audit_geometry as audit_geometry_tool
from walter_mcp.server import capture_viewport as capture_viewport_tool
from walter_mcp.server import create_document as create_document_tool
from walter_mcp.server import create_techdraw_page as create_techdraw_page_tool
from walter_mcp.server import export_manufacturing as export_manufacturing_tool
from walter_mcp.server import export_semantic_snapshot as export_semantic_snapshot_tool
from walter_mcp.server import get_background_job_status as get_background_job_status_tool
from walter_mcp.server import get_project_memory as get_project_memory_tool
from walter_mcp.server import get_verification_results as get_verification_results_tool
from walter_mcp.server import open_document as open_document_tool
from walter_mcp.server import query_document as query_document_tool
from walter_mcp.server import query_verification_results as query_verification_results_tool
from walter_mcp.server import record_engineering_lesson as record_lesson_tool
from walter_mcp.server import record_verification_result as record_verification_result_tool
from walter_mcp.server import run_fem_analysis as run_fem_analysis_tool
from walter_mcp.server import run_reusable_tool as run_reusable_tool_tool
from walter_mcp.server import save_document_as as save_document_as_tool
from walter_mcp.server import (
    search_engineering_knowledge as search_knowledge_tool,
)
from walter_mcp.server import server as mcp_server
from walter_mcp.server import set_object_property as set_object_property_tool


class EchoDispatcher:
    def __init__(self) -> None:
        self.started = False
        self.submitted: list[tuple[str, dict[str, object]]] = []

    def start(self) -> None:
        self.started = True

    def stop(self) -> None:
        self.started = False

    @property
    def active_requests(self) -> list[dict[str, object]]:
        return []

    @property
    def recent_transactions(self) -> list[dict[str, object]]:
        return []

    def submit(
        self,
        method: str,
        params: dict[str, object],
        *,
        session_mode: str = "write",
    ) -> Future[dict[str, object]]:
        assert session_mode in {"read_only", "write"}
        self.submitted.append((method, params))
        future: Future[dict[str, object]] = Future()
        future.set_result(
            {
                "method": method,
                "params": params,
                "protocol_version": "2",
                "bridge_version": "test",
            }
        )
        return future


@pytest.fixture
def bridge_server():
    server = WalterBridgeServer(EchoDispatcher(), port=0)  # type: ignore[arg-type]
    server.start()
    yield server
    server.stop()


def test_client_handshake_and_persistent_connection(bridge_server: WalterBridgeServer) -> None:
    client = WalterClient(
        port=bridge_server.bound_port,
        auth_token=bridge_server.auth_token,
    )
    try:
        first = client.call("inspect_document", {"depth": 2})
        second = client.call("get_selection", {})
    finally:
        client.close()

    assert first["method"] == "inspect_document"
    assert first["params"] == {"depth": 2}
    assert second["method"] == "get_selection"


def test_bridge_status_exposes_live_ai_requests() -> None:
    dispatcher = EchoDispatcher()
    server = WalterBridgeServer(dispatcher)  # type: ignore[arg-type]

    assert server.status()["active_ai_requests"] == []


@pytest.mark.parametrize("auth_token", [None, "wrong-token"])
def test_bridge_rejects_unauthenticated_requests_before_dispatch(
    bridge_server: WalterBridgeServer,
    auth_token: str | None,
) -> None:
    with socket.create_connection(("127.0.0.1", bridge_server.bound_port)) as sock:
        sock.sendall(
            request_message(
                1,
                "inspect_document",
                {},
                auth_token=auth_token,
            )
        )
        response = json.loads(sock.makefile("rb").readline())

    assert response["id"] == 1
    assert response["error"]["data"]["error_code"] == "UNAUTHORIZED_BRIDGE_CLIENT"
    assert bridge_server.dispatcher.submitted == []  # type: ignore[attr-defined]


def test_client_reports_unauthorized_bridge_client(bridge_server: WalterBridgeServer) -> None:
    client = WalterClient(
        port=bridge_server.bound_port,
        auth_token="w" * 32,
    )
    with pytest.raises(WalterClientError) as exc_info:
        client.call("inspect_document")

    assert exc_info.value.error_code == "UNAUTHORIZED_BRIDGE_CLIENT"


def test_client_reports_actionable_connection_failure(bridge_server: WalterBridgeServer) -> None:
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    unavailable_port = int(probe.getsockname()[1])
    probe.close()

    client = WalterClient(
        port=unavailable_port,
        timeout=0.1,
        auth_token="t" * 32,
    )
    with pytest.raises(WalterClientError, match="Start WalterBridge") as exc_info:
        client.call("walter.hello")

    assert exc_info.value.error_code == "BRIDGE_UNAVAILABLE"


def test_bridge_start_failure_stops_dispatcher() -> None:
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    probe.listen()
    dispatcher = EchoDispatcher()
    server = WalterBridgeServer(dispatcher, port=int(probe.getsockname()[1]))  # type: ignore[arg-type]
    try:
        with pytest.raises(OSError):
            server.start()
    finally:
        probe.close()

    assert dispatcher.started is False
    assert server.running is False


def test_bridge_rejects_explicit_empty_auth_token() -> None:
    with pytest.raises(ValueError, match="at least 32"):
        WalterBridgeServer(EchoDispatcher(), auth_token="")  # type: ignore[arg-type]


def _socket_response(response: dict[str, Any] | bytes) -> WalterClient:
    client_socket, server_socket = socket.socketpair()
    client = WalterClient(auth_token="t" * 32)
    client._socket = client_socket

    def respond() -> None:
        with server_socket:
            request = json.loads(server_socket.makefile("rb").readline())
            if isinstance(response, bytes):
                payload = response
            else:
                payload = (
                    json.dumps({**response, "id": request["id"]}, separators=(",", ":")).encode()
                    + b"\n"
                )
            server_socket.sendall(payload)

    threading.Thread(target=respond, daemon=True).start()
    return client


def test_client_rejects_malformed_bridge_response() -> None:
    client = _socket_response(b"{\n")
    try:
        with pytest.raises(WalterClientError, match="Malformed") as exc_info:
            client.call("inspect_document")
    finally:
        client.close()

    assert exc_info.value.error_code == "INVALID_REQUEST"


def test_client_preserves_remote_structured_error() -> None:
    client = _socket_response(
        {
            "jsonrpc": "2.0",
            "error": {
                "code": -32000,
                "message": "FreeCAD is editing a Sketch",
                "data": {
                    "error_code": "BUSY_IN_EDIT_MODE",
                    "state_revision": 7,
                },
            },
        }
    )
    try:
        with pytest.raises(WalterClientError, match="editing a Sketch") as exc_info:
            client.call("resize_box")
    finally:
        client.close()

    assert exc_info.value.error_code == "BUSY_IN_EDIT_MODE"
    assert exc_info.value.data["state_revision"] == 7


def test_audit_log_records_bridge_call_without_exposing_python_code(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    audit = McpAuditLog(tmp_path / "audit.jsonl")
    monkeypatch.setattr("walter_mcp.client.audit_log", audit)
    client = _socket_response(
        {
            "jsonrpc": "2.0",
            "result": {"status": "committed", "state_revision": 4},
        }
    )
    try:
        result = client.call(
            "execute_freecad_python",
            {
                "expected_revision": 3,
                "code": "App.ActiveDocument.addObject('PartDesign::Body', 'Body')",
                "content": "A durable project decision",
                "password": "not-for-the-log",
            },
        )
    finally:
        client.close()

    assert result["status"] == "committed"
    summary = audit.summary()
    assert summary["event_count"] == 1
    event = summary["recent"][0]
    assert event["event_type"] == "bridge_call"
    assert event["mutates_live_document"] is True
    assert event["params"]["code"]["redacted"] is True
    assert event["params"]["content"]["redacted"] is True
    assert "A durable project decision" not in json.dumps(event)
    assert event["params"]["password"] == "<redacted>"
    assert event["result"]["state_revision"] == 4
    assert audit.path.stat().st_mode & 0o777 == 0o600


def test_audit_middleware_distinguishes_tool_and_resource_reads(
    tmp_path: Path,
) -> None:
    audit = McpAuditLog(tmp_path / "audit.jsonl")
    middleware = AuditMiddleware(audit)

    async def call_next(context: Any) -> SimpleNamespace:
        audit.record(
            "bridge_call",
            status="ok",
            method=context.params.get("name", "resource_read"),
        )
        return SimpleNamespace(is_error=False, content=[])

    asyncio.run(
        middleware(
            SimpleNamespace(
                method="tools/call",
                request_id=1,
                params={"name": "inspect_document", "arguments": {"depth": 2}},
            ),
            call_next,
        )
    )
    asyncio.run(
        middleware(
            SimpleNamespace(
                method="resources/read",
                request_id=2,
                params={"uri": "file:///tmp/design.FCStd"},
            ),
            call_next,
        )
    )

    summary = audit.summary()
    assert summary["event_counts"] == {
        "bridge_call": 2,
        "mcp_resource_read": 1,
        "mcp_tool_call": 1,
    }
    assert summary["observability"]["external_ai_file_reads"] == ("not_observable_by_mcp_server")
    assert summary["recent"][0]["trace_id"] == summary["recent"][1]["trace_id"]
    assert summary["recent"][1]["tool_name"] == "inspect_document"
    assert summary["recent"][2]["trace_id"] == summary["recent"][3]["trace_id"]
    assert summary["recent"][3]["uri"] == "file:///tmp/design.FCStd"
    assert summary["recent"][0]["trace_id"] != summary["recent"][2]["trace_id"]


def test_audit_query_filters_sanitized_events_and_paginates(tmp_path: Path) -> None:
    audit = McpAuditLog(tmp_path / "audit.jsonl")
    audit.record(
        "mcp_tool_call",
        status="ok",
        tool_name="query_document",
        arguments={"name_contains": "Rover", "fields": ["properties"]},
    )
    audit.record(
        "bridge_call",
        status="ok",
        method="query_document",
        params={"doc_name": "Rover"},
    )
    audit.record(
        "mcp_tool_call",
        status="error",
        tool_name="execute_freecad_python",
        arguments={"code": "forbidden code", "reason": "inspect"},
    )

    result = audit.query(
        tool_names=["query_document"],
        statuses=["ok"],
        contains="rover",
        offset=0,
        limit=1,
    )

    assert result["total_count"] == 1
    assert result["returned_count"] == 1
    assert result["events"][0]["tool_name"] == "query_document"
    assert "forbidden code" not in json.dumps(result)

    bridge_events = audit.query(methods=["query_document"])
    assert bridge_events["total_count"] == 1
    assert bridge_events["events"][0]["method"] == "query_document"


def test_audit_query_rejects_invalid_bounds_and_time_range(tmp_path: Path) -> None:
    audit = McpAuditLog(tmp_path / "audit.jsonl")

    with pytest.raises(ValueError, match="limit"):
        audit.query(limit=201)
    with pytest.raises(ValueError, match="since"):
        audit.query(
            since="2026-12-10T12:00:00Z",
            until="2026-12-10T11:00:00Z",
        )


def test_audit_result_store_retrieves_bounded_structured_result(
    tmp_path: Path,
) -> None:
    audit = McpAuditLog(tmp_path / "audit.jsonl")
    result_id = audit.store_result(
        method="audit_dfm",
        bridge_request_id=42,
        result={
            "violations": [
                {
                    "code": "MIN_WALL_THICKNESS",
                    "object_name": "PayloadCradle",
                    "measured": 0.65,
                }
            ],
            "secret": "not-for-storage",
            "password": "not-for-storage",
        },
    )

    retrieved = audit.get_result(result_id=result_id)

    assert result_id is not None
    assert retrieved["found"] is True
    assert retrieved["record"]["bridge_request_id"] == 42
    assert retrieved["record"]["result"]["violations"][0]["measured"] == 0.65
    assert retrieved["record"]["result"]["secret"] == "<redacted>"
    assert retrieved["record"]["result"]["password"] == "<redacted>"
    assert audit.get_result(bridge_request_id=999)["found"] is False
    with pytest.raises(ValueError, match="exactly one"):
        audit.get_result(result_id=result_id, bridge_request_id=42)


def test_client_reconnects_once_after_connection_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    client = WalterClient()
    attempts = 0

    class FakeSocket:
        def close(self) -> None:
            return None

    client._socket = FakeSocket()  # type: ignore[assignment]

    def exchange(_method: str, _params: dict[str, Any]) -> dict[str, Any]:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ConnectionError("connection dropped")
        return {"reconnected": True}

    def connect() -> None:
        client._socket = FakeSocket()  # type: ignore[assignment]

    monkeypatch.setattr(client, "_exchange_unlocked", exchange)
    monkeypatch.setattr(client, "_connect_unlocked", connect)

    assert client.call("inspect_document") == {"reconnected": True}
    assert attempts == 2


@pytest.mark.parametrize(
    ("failure", "error_code"),
    [
        (TimeoutError("timed out"), "TIMEOUT_EXCEEDED"),
        (ConnectionError("connection dropped"), "BRIDGE_UNAVAILABLE"),
    ],
)
def test_client_does_not_retry_uncertain_mutation(
    monkeypatch: pytest.MonkeyPatch,
    failure: OSError,
    error_code: str,
) -> None:
    client = WalterClient()
    attempts = 0

    class FakeSocket:
        def close(self) -> None:
            return None

    client._socket = FakeSocket()  # type: ignore[assignment]

    def exchange(_method: str, _params: dict[str, Any]) -> dict[str, Any]:
        nonlocal attempts
        attempts += 1
        raise failure

    def reconnect() -> None:
        client._socket = FakeSocket()  # type: ignore[assignment]

    monkeypatch.setattr(client, "_exchange_unlocked", exchange)
    monkeypatch.setattr(client, "_connect_unlocked", reconnect)

    with pytest.raises(WalterClientError, match="not retried") as exc_info:
        client.call("create_box", {"expected_revision": 0})

    assert exc_info.value.error_code == error_code
    assert exc_info.value.data == {
        "method": "create_box",
        "request_outcome": "unknown",
        "request_id": exc_info.value.data["request_id"],
    }
    assert attempts == 1
    assert exc_info.value.data["request_id"]


def test_client_marks_mutations_with_deadline_and_request_id(
    bridge_server: WalterBridgeServer,
) -> None:
    client = WalterClient(
        port=bridge_server.bound_port,
        timeout=5.0,
        auth_token=bridge_server.auth_token,
    )
    try:
        result = client.call("create_box", {"expected_revision": 3})
    finally:
        client.close()
    assert result["params"]["expected_revision"] == 3
    assert result["params"]["request_id"]
    assert result["params"]["deadline_ms"] > 0


@pytest.mark.parametrize(
    ("method", "params"),
    [
        (
            "save_document_as",
            {"output_path": "/tmp/copy.FCStd", "expected_revision": 1},
        ),
        ("open_document", {"file_path": "/tmp/source.FCStd"}),
        ("activate_document", {"doc_name": "Source"}),
    ],
)
def test_document_lifecycle_calls_are_not_retried_as_safe_reads(
    bridge_server: WalterBridgeServer,
    method: str,
    params: dict[str, Any],
) -> None:
    client = WalterClient(
        port=bridge_server.bound_port,
        timeout=5.0,
        auth_token=bridge_server.auth_token,
    )
    try:
        result = client.call(method, params)
    finally:
        client.close()

    assert result["method"] == method
    assert result["params"]["request_id"]
    assert result["params"]["deadline_ms"] > 0


def test_client_rejects_protocol_version_mismatch(monkeypatch: pytest.MonkeyPatch) -> None:
    client = WalterClient(auth_token="t" * 32)

    class FakeSocket:
        def settimeout(self, _timeout: float) -> None:
            return None

        def close(self) -> None:
            return None

    monkeypatch.setattr(
        "walter_mcp.client.socket.create_connection",
        lambda *_args, **_kwargs: FakeSocket(),
    )
    monkeypatch.setattr(
        client,
        "_exchange_unlocked",
        lambda _method, _params: {
            "protocol_version": "999",
            "bridge_instance_id": "wrong",
        },
    )
    with pytest.raises(WalterClientError) as exc_info:
        client._connect_unlocked()
    assert exc_info.value.error_code == "PROTOCOL_VERSION_MISMATCH"


def test_mcp_tools_publish_expected_strict_schemas() -> None:
    assert "W.A.L.T.E.R. is the only interface" in mcp_server.instructions
    assert "Never read, unzip, parse, edit, save" in mcp_server.instructions
    assert "never run shell, Python" in mcp_server.instructions
    assert "not observable in the MCP audit log" in mcp_server.instructions
    assert "get_project_memory" in mcp_server.instructions
    assert "append_project_memory" in mcp_server.instructions
    assert "record it directly with append_project_memory" in mcp_server.instructions
    assert "start the W.A.L.T.E.R. bridge" in mcp_server.instructions

    tools = {tool.name: tool for tool in asyncio.run(mcp_server.list_tools())}

    assert set(tools) == {
        "bridge_hello",
        "list_toolsets",
        "open_document",
        "activate_document",
        "create_document",
        "save_document_as",
        "get_request_status",
        "set_agent_status",
        "get_agent_status",
        "get_background_job_status",
        "cancel_background_job",
        "get_mcp_audit_summary",
        "query_mcp_audit",
        "get_mcp_result",
        "query_mcp_result",
        "get_project_memory",
        "query_project_memory",
        "append_project_memory",
        "get_project_handoff",
        "save_project_handoff",
        "get_verification_results",
        "query_verification_results",
        "record_verification_result",
        "get_workbench_capabilities",
        "get_fem_capabilities",
        "inspect_document",
        "query_document",
        "query_sub_elements",
        "audit_geometry",
        "audit_dfm",
        "export_manufacturing",
        "export_semantic_snapshot",
        "create_techdraw_page",
        "export_techdraw_pdf",
        "slice_for_3d_printing",
        "run_fem_analysis",
        "get_selection",
        "brep_local_clearance",
        "capture_viewport",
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
        "search_reusable_tools",
        "search_engineering_knowledge",
        "record_engineering_lesson",
        "run_reusable_tool",
        "get_cam_capabilities",
        "create_cam_job",
        "add_cam_toolbit",
        "add_cam_operation",
        "inspect_cam_job",
        "export_gcode",
        "add_fastener",
        "add_fastener_to_holes",
        "export_robotics_model",
    }
    assert tools["create_box"].input_schema["required"] == ["expected_revision"]
    assert tools["save_document_as"].input_schema["required"] == [
        "output_path",
        "expected_revision",
    ]
    assert tools["save_document_as"].input_schema["properties"]["overwrite"] == {
        "default": False,
        "title": "Overwrite",
        "type": "boolean",
    }
    assert tools["open_document"].input_schema["required"] == ["file_path"]
    assert tools["activate_document"].input_schema["required"] == ["doc_name"]
    assert tools["activate_document"].input_schema["properties"]["load_partial"] == {
        "default": True,
        "title": "Load Partial",
        "type": "boolean",
    }
    assert tools["create_document"].input_schema.get("required", []) == []
    assert tools["create_document"].input_schema["properties"][
        "use_file_dialog"
    ] == {
        "default": False,
        "title": "Use File Dialog",
        "type": "boolean",
    }
    assert all(tool.input_schema["additionalProperties"] is False for tool in tools.values())
    assert tools["query_document"].annotations.read_only_hint is True
    assert tools["query_document"].input_schema["properties"]["limit"]["maximum"] == 200
    assert tools["query_document"].input_schema["properties"]["fields"]["anyOf"][0] == {
        "items": {
            "enum": [
                "identity",
                "properties",
                "expressions",
                "shape",
                "sketch",
                "sketch_summary",
                "sketch_dimensions",
                "spatial",
                "plane_basis",
            ],
            "type": "string",
        },
        "maxItems": 9,
        "minItems": 1,
        "type": "array",
    }
    assert tools["query_mcp_audit"].annotations.read_only_hint is True
    assert tools["query_mcp_audit"].input_schema["properties"]["limit"]["maximum"] == 200
    assert tools["query_sub_elements"].annotations.read_only_hint is True
    assert tools["query_sub_elements"].input_schema["properties"]["limit"]["maximum"] == 500
    assert tools["get_mcp_result"].annotations.read_only_hint is True
    assert tools["query_mcp_result"].annotations.read_only_hint is True
    assert tools["query_mcp_result"].input_schema["properties"]["limit"]["maximum"] == 200
    assert tools["query_project_memory"].annotations.read_only_hint is True
    assert tools["get_project_handoff"].annotations.read_only_hint is True
    assert tools["get_project_handoff"].annotations.idempotent_hint is True
    assert tools["save_project_handoff"].annotations.read_only_hint is False
    assert tools["save_project_handoff"].annotations.open_world_hint is True
    assert "get_project_handoff" in mcp_server.instructions
    assert "save_project_handoff" in mcp_server.instructions
    assert "transcript*.jsonl" in mcp_server.instructions
    assert tools["get_verification_results"].annotations.read_only_hint is True
    assert tools["query_verification_results"].annotations.read_only_hint is True
    assert tools["record_verification_result"].annotations.read_only_hint is False
    assert tools["record_verification_result"].annotations.open_world_hint is True
    assert tools["attach_reference_image"].annotations.read_only_hint is False
    assert tools["attach_reference_image"].annotations.destructive_hint is False
    assert tools["capture_viewport"].annotations.read_only_hint is False
    assert tools["capture_viewport"].annotations.open_world_hint is True
    assert tools["export_manufacturing"].annotations.read_only_hint is False
    assert tools["export_manufacturing"].annotations.open_world_hint is True
    assert tools["cleanup_model_tree"].annotations.read_only_hint is False
    assert tools["cleanup_model_tree"].annotations.destructive_hint is True
    assert tools["append_project_memory"].annotations.open_world_hint is True
    assert tools["append_project_memory"].input_schema["properties"][
        "confirmation_token"
    ]["anyOf"] == [
        {"minLength": 1, "type": "string"},
        {"type": "null"},
    ]
    assert tools["search_engineering_knowledge"].annotations.read_only_hint is True
    assert tools["search_engineering_knowledge"].input_schema["required"] == ["query"]
    assert tools["search_engineering_knowledge"].input_schema["properties"]["limit"][
        "maximum"
    ] == 50
    assert tools["record_engineering_lesson"].annotations.read_only_hint is False
    assert tools["record_engineering_lesson"].annotations.open_world_hint is True
    assert tools["record_engineering_lesson"].input_schema["required"] == [
        "title",
        "process",
        "material",
        "lesson",
    ]
    assert tools["audit_geometry"].input_schema["required"] == ["object_names"]
    assert tools["audit_geometry"].input_schema["properties"]["object_names"]["minItems"] == 1
    assert (
        tools["audit_geometry"].input_schema["properties"]["interference_threshold"]["minimum"] == 0
    )
    assert tools["audit_dfm"].input_schema["required"] == ["object_names"]
    assert tools["audit_dfm"].input_schema["properties"]["max_overhang_angle"]["maximum"] == 90
    assert tools["audit_dfm"].input_schema["properties"]["max_overhang_angle"]["minimum"] == 0
    assert tools["export_manufacturing"].input_schema["required"] == [
        "format",
        "object_names",
        "output_path",
    ]
    assert tools["export_manufacturing"].input_schema["properties"]["format"]["enum"] == [
        "step",
        "3mf",
        "stl",
        "dxf",
        "glb",
    ]
    assert tools["export_manufacturing"].input_schema["properties"]["object_names"]["minItems"] == 1
    assert tools["export_semantic_snapshot"].input_schema["properties"]["overwrite"] == {
        "default": False,
        "title": "Overwrite",
        "type": "boolean",
    }
    snapshot_annotations = tools["export_semantic_snapshot"].annotations
    assert snapshot_annotations is not None
    assert snapshot_annotations.read_only_hint is False
    assert snapshot_annotations.destructive_hint is True
    assert snapshot_annotations.idempotent_hint is True
    assert snapshot_annotations.open_world_hint is True
    assert tools["create_techdraw_page"].input_schema["required"] == [
        "object_names",
        "expected_revision",
    ]
    assert tools["create_techdraw_page"].input_schema["properties"]["projection_standard"][
        "enum"
    ] == ["first_angle", "third_angle"]
    assert (
        tools["export_manufacturing"].input_schema["properties"]["mesh_volume_relative_tolerance"][
            "minimum"
        ]
        == 0
    )
    assert tools["resize_box"].input_schema["required"] == ["object_name", "expected_revision"]
    assert tools["create_box"].input_schema["properties"]["expected_revision"]["minimum"] == 0
    assert tools["capture_viewport"].input_schema["properties"]["views"]["anyOf"][0] == {
        "items": {"type": "string"},
        "type": "array",
    }
    clip_schema = tools["capture_viewport"].input_schema
    assert clip_schema["properties"]["preset"]["enum"] == [
        "custom",
        "qa_ortho",
        "qa_assembly_section",
    ]
    assert clip_schema["properties"]["section_axis"]["anyOf"][0]["enum"] == ["x", "y", "z"]
    clip_plane = clip_schema["$defs"]["ClipPlaneInput"]
    assert clip_plane["additionalProperties"] is False
    assert clip_plane["required"] == ["point", "normal"]
    modeling = tools["add_sketch_geometry_and_constraints"].input_schema
    assert modeling["required"] == ["object_name", "expected_revision", "geometry", "constraints"]
    assert modeling["properties"]["geometry"]["items"]["discriminator"] == {
        "mapping": {
            "arc": "#/$defs/ArcGeometry",
            "circle": "#/$defs/CircleGeometry",
            "line": "#/$defs/LineGeometry",
            "point": "#/$defs/PointGeometry",
        },
        "propertyName": "type",
    }
    assert modeling["properties"]["constraints"]["items"]["discriminator"]["mapping"][
        "tangent"
    ] == "#/$defs/TangentConstraint"
    tangent_schema = modeling["$defs"]["TangentConstraint"]
    assert tangent_schema["required"] == ["type", "first_geometry", "second_geometry"]
    assert tangent_schema["properties"]["first_position"] == {
        "anyOf": [
            {"maximum": 3, "minimum": 1, "type": "integer"},
            {"type": "null"},
        ],
        "default": None,
        "title": "First Position",
    }
    arc_schema = modeling["$defs"]["ArcGeometry"]
    assert arc_schema["required"] == [
        "type",
        "center",
        "radius",
        "start_angle",
        "end_angle",
    ]
    assert tools["create_sketch"].input_schema["properties"]["allow_generated_face"] == {
        "default": False,
        "title": "Allow Generated Face",
        "type": "boolean",
    }
    assert tools["add_pattern"].input_schema["properties"]["occurrences"]["minimum"] == 2
    assert tools["add_assembly_joint"].input_schema["properties"]["references"]["minItems"] == 2
    assert tools["add_assembly_joint"].input_schema["properties"]["references"]["maxItems"] == 2
    assert tools["add_assembly_component"].input_schema["required"] == [
        "component_name",
        "expected_revision",
    ]
    assert "source_doc_name" in tools["add_assembly_component"].input_schema["properties"]
    assert (
        "source_doc_name"
        not in tools["add_assembly_component"].input_schema["required"]
    )
    assert (
        "replace_link_name" in tools["add_assembly_component"].input_schema["properties"]
    )
    assert (
        "replace_link_name"
        not in tools["add_assembly_component"].input_schema["required"]
    )
    assert tools["add_assembly_component"].input_schema["properties"]["strict_joints"] == {
        "default": True,
        "title": "Strict Joints",
        "type": "boolean",
    }
    assert (
        "strict_joints" not in tools["add_assembly_component"].input_schema["required"]
    )
    countersunk = tools["add_countersunk_hole_pattern"].input_schema
    assert countersunk["properties"]["centers"]["minItems"] == 1
    assert countersunk["properties"]["allow_generated_face"]["default"] is False
    dfm = tools["audit_dfm"].input_schema
    assert dfm["properties"]["process"]["enum"] == [
        "fdm",
        "sheet_metal",
        "cnc",
        "injection_molding",
    ]
    assert dfm["properties"]["min_k_factor"]["maximum"] == 1
    assert dfm["properties"]["min_bend_feature_clearance"]["minimum"] == 0
    assert dfm["properties"]["min_internal_corner_radius"]["minimum"] == 0
    assert dfm["properties"]["max_tool_reach"]["minimum"] == 0
    assert dfm["properties"]["stock_object_name"]["anyOf"][0]["minLength"] == 1
    assert dfm["properties"]["stock_allowance"]["anyOf"][0]["minimum"] == 0
    assert dfm["properties"]["fixture_object_names"]["anyOf"][0]["minItems"] == 1
    assert dfm["properties"]["tool_diameter"]["anyOf"][0]["exclusiveMinimum"] == 0
    assert dfm["properties"]["holder_diameter"]["anyOf"][0]["exclusiveMinimum"] == 0
    assert dfm["properties"]["tool_stickout"]["anyOf"][0]["exclusiveMinimum"] == 0
    taper_schema = dfm["properties"]["tool_taper_angle"]["anyOf"][0]
    assert taper_schema["minimum"] == 0
    assert taper_schema["maximum"] == 89.999
    assert dfm["properties"]["tool_axis"]["anyOf"][0]["minItems"] == 3
    assert dfm["properties"]["tool_axis"]["anyOf"][0]["maxItems"] == 3
    assert dfm["properties"]["lateral_toolpath_points"]["anyOf"][0]["minItems"] == 2
    assert tools["add_sheetmetal_base_wall"].input_schema["required"] == [
        "body_name",
        "sketch_name",
        "thickness",
        "expected_revision",
    ]
    assert "thickness_expression" in tools["add_sheetmetal_base_wall"].input_schema["properties"]
    assert tools["unfold_sheetmetal"].input_schema["required"] == [
        "object_name",
        "face_sub_element",
        "expected_revision",
    ]
    assert tools["execute_freecad_python"].input_schema["required"] == [
        "code",
        "reason",
        "expected_revision",
    ]
    cleanup = tools["cleanup_model_tree"].input_schema
    assert cleanup["required"] == ["expected_revision"]
    assert cleanup["properties"]["hide_object_names"]["anyOf"][0]["minItems"] == 1
    assert cleanup["properties"]["delete_object_names"]["anyOf"][0]["minItems"] == 1
    assert tools["search_reusable_tools"].input_schema["properties"]["category"]["anyOf"][0][
        "enum"
    ] == ["modeling", "analysis", "dfm", "export", "inspection"]
    assert tools["run_reusable_tool"].input_schema["required"] == [
        "tool_id",
        "params",
        "expected_revision",
    ]
    reusable_timeout = tools["run_reusable_tool"].input_schema["properties"][
        "timeout_seconds"
    ]
    assert reusable_timeout["default"] == 60.0
    assert reusable_timeout["maximum"] == 235
    loft_schema = tools["add_loft"].input_schema
    assert loft_schema["required"] == [
        "body_name",
        "profile_sketch_name",
        "section_sketch_names",
        "expected_revision",
    ]
    assert loft_schema["properties"]["loft_type"]["enum"] == [
        "additive",
        "subtractive",
    ]
    assert loft_schema["properties"]["section_sketch_names"]["minItems"] == 1
    fem = tools["run_fem_analysis"].input_schema
    assert fem["required"] == [
        "object_name",
        "fixed_sub_elements",
        "expected_revision",
    ]
    assert fem["properties"]["analysis_type"]["enum"] == ["static", "frequency"]
    assert fem["properties"]["timeout_seconds"]["maximum"] == 55
    tool_model = mcp_server._tool_manager._tools["create_box"].fn_metadata.arg_model
    with pytest.raises(ValueError):
        tool_model.model_validate({"expected_revision": 0, "unknown": True})
    property_tool = tools["set_object_property"]
    assert property_tool.input_schema["required"] == [
        "object_name",
        "property_name",
        "mode",
        "expected_revision",
    ]
    assert property_tool.input_schema["properties"]["mode"]["enum"] == [
        "value",
        "expression",
        "clear_expression",
        "reference",
    ]
    ref_schema = property_tool.input_schema["$defs"]["ObjectPropertyReference"]
    assert "source_doc_name" in ref_schema["properties"]
    assert "source_doc_name" not in ref_schema.get("required", [])


def test_mcp_set_object_property_forwards_each_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda method, params: calls.append((method, params)) or {"ok": True},
    )

    assert set_object_property_tool(
        "Pad",
        "Length",
        "expression",
        4,
        expression="Parameters.Depth",
        doc_name="Model",
    ) == {"ok": True}
    assert set_object_property_tool(
        "Pad",
        "Length",
        "clear_expression",
        5,
        doc_name="Model",
    ) == {"ok": True}
    assert set_object_property_tool(
        "Pad",
        "Profile",
        "reference",
        6,
        references=[{"object_name": "ReplacementSketch"}],
        doc_name="Model",
    ) == {"ok": True}
    assert set_object_property_tool(
        "Pad",
        "Reversed",
        "value",
        7,
        value=False,
        doc_name="Model",
    ) == {"ok": True}

    assert calls == [
        (
            "set_object_property",
            {
                "expected_revision": 4,
                "object_name": "Pad",
                "property_name": "Length",
                "mode": "expression",
                "expression": "Parameters.Depth",
                "doc_name": "Model",
            },
        ),
        (
            "set_object_property",
            {
                "expected_revision": 5,
                "object_name": "Pad",
                "property_name": "Length",
                "mode": "clear_expression",
                "doc_name": "Model",
            },
        ),
        (
            "set_object_property",
            {
                "expected_revision": 6,
                "object_name": "Pad",
                "property_name": "Profile",
                "mode": "reference",
                "references": [{"object_name": "ReplacementSketch"}],
                "doc_name": "Model",
            },
        ),
        (
            "set_object_property",
            {
                "expected_revision": 7,
                "object_name": "Pad",
                "property_name": "Reversed",
                "mode": "value",
                "value": False,
                "doc_name": "Model",
            },
        ),
    ]


def test_mcp_cross_document_link_tools_forward_source_doc_and_hash_syntax(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda method, params: calls.append((method, params)) or {"ok": True},
    )

    assert add_assembly_component_tool(
        "Body",
        10,
        assembly_name="Assembly",
        object_name="StopperLink",
        source_doc_name="PcbStopperLeft",
        doc_name="Assembly_v2",
    ) == {"ok": True}
    assert add_assembly_component_tool(
        "PcbStopperRight#Body",
        11,
        assembly_name="Assembly",
        object_name="StopperRightLink",
        doc_name="Assembly_v2",
    ) == {"ok": True}
    assert add_assembly_component_tool(
        "PcbStopperV2#Body",
        12,
        assembly_name="Assembly",
        replace_link_name="StopperLink",
        strict_joints=True,
        doc_name="Assembly_v2",
    ) == {"ok": True}
    assert add_assembly_component_tool(
        "PcbStopperV3#Body",
        13,
        assembly_name="Assembly",
        replace_link_name="StopperLink",
        strict_joints=False,
        doc_name="Assembly_v2",
    ) == {"ok": True}
    assert set_object_property_tool(
        "StopperLink",
        "LinkedObject",
        "reference",
        14,
        references=[{"object_name": "Body", "source_doc_name": "PcbStopperLeft"}],
        doc_name="Assembly_v2",
    ) == {"ok": True}
    assert set_object_property_tool(
        "StopperRightLink",
        "LinkedObject",
        "reference",
        15,
        references=[{"object_name": "PcbStopperRight#Body"}],
        doc_name="Assembly_v2",
    ) == {"ok": True}

    assert calls == [
        (
            "add_assembly_component",
            {
                "expected_revision": 10,
                "assembly_name": "Assembly",
                "component_name": "Body",
                "object_name": "StopperLink",
                "source_doc_name": "PcbStopperLeft",
                "strict_joints": True,
                "doc_name": "Assembly_v2",
            },
        ),
        (
            "add_assembly_component",
            {
                "expected_revision": 11,
                "assembly_name": "Assembly",
                "component_name": "PcbStopperRight#Body",
                "object_name": "StopperRightLink",
                "strict_joints": True,
                "doc_name": "Assembly_v2",
            },
        ),
        (
            "add_assembly_component",
            {
                "expected_revision": 12,
                "assembly_name": "Assembly",
                "component_name": "PcbStopperV2#Body",
                "object_name": "ComponentLink",
                "replace_link_name": "StopperLink",
                "strict_joints": True,
                "doc_name": "Assembly_v2",
            },
        ),
        (
            "add_assembly_component",
            {
                "expected_revision": 13,
                "assembly_name": "Assembly",
                "component_name": "PcbStopperV3#Body",
                "object_name": "ComponentLink",
                "replace_link_name": "StopperLink",
                "strict_joints": False,
                "doc_name": "Assembly_v2",
            },
        ),
        (
            "set_object_property",
            {
                "expected_revision": 14,
                "object_name": "StopperLink",
                "property_name": "LinkedObject",
                "mode": "reference",
                "references": [
                    {"object_name": "Body", "source_doc_name": "PcbStopperLeft"}
                ],
                "doc_name": "Assembly_v2",
            },
        ),
        (
            "set_object_property",
            {
                "expected_revision": 15,
                "object_name": "StopperRightLink",
                "property_name": "LinkedObject",
                "mode": "reference",
                "references": [{"object_name": "PcbStopperRight#Body"}],
                "doc_name": "Assembly_v2",
            },
        ),
    ]


def test_mcp_document_tools_forward_controlled_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda method, params: calls.append((method, params)) or {"ok": True},
    )

    assert save_document_as_tool(
        "/tmp/bracket-copy.FCStd",
        7,
        overwrite=True,
        doc_name="Document",
    ) == {"ok": True}
    assert open_document_tool("/tmp/bracket-copy.FCStd") == {"ok": True}
    assert activate_document_tool("BracketCopy") == {"ok": True}

    assert calls == [
        (
            "save_document_as",
            {
                "output_path": "/tmp/bracket-copy.FCStd",
                "expected_revision": 7,
                "overwrite": True,
                "doc_name": "Document",
            },
        ),
        ("open_document", {"file_path": "/tmp/bracket-copy.FCStd"}),
        ("activate_document", {"doc_name": "BracketCopy", "load_partial": True}),
    ]


def test_mcp_create_document_uses_extended_dialog_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, dict[str, Any], float | None]] = []

    def call(
        method: str,
        params: dict[str, Any],
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        calls.append((method, params, timeout))
        return {"created": True}

    monkeypatch.setattr("walter_mcp.server.client.call", call)

    assert create_document_tool(
        name="NewModel",
        use_file_dialog=True,
    ) == {"created": True}
    assert create_document_tool(
        file_path="/tmp/new-model",
    ) == {"created": True}
    assert calls == [
        (
            "create_document",
            {"name": "NewModel", "use_file_dialog": True},
            190.0,
        ),
        (
            "create_document",
            {"file_path": "/tmp/new-model", "use_file_dialog": False},
            None,
        ),
    ]


def test_project_memory_requires_active_path_confirmation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = tmp_path / "active" / "Bracket.FCStd"
    document.parent.mkdir()
    document.write_bytes(b"saved")
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda method: {"file_path": str(document)}
        if method == "inspect_document"
        else {},
    )

    appended = append_project_memory_tool(
        category="decision",
        content="Use a common manufacturing datum strategy.",
    )

    assert appended["status"] == "appended"
    assert appended["active_document_path"] == str(document)
    assert appended["project_memory_path"] == str(
        document.parent / "walter_docs" / "decisions.json"
    )
    assert appended["document_ref"] == "Bracket.FCStd"
    assert appended["part_ref"] == "*"
    assert Path(appended["path"]).is_file()


def test_project_memory_supports_part_ref_and_supersedes_confirmation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = tmp_path / "cad" / "01_parts" / "Bracket.FCStd"
    document.parent.mkdir(parents=True)
    document.write_bytes(b"saved")
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda method: {"file_path": str(document)}
        if method == "inspect_document"
        else {},
    )

    first = append_project_memory_tool(
        category="decision",
        content="Use PETG for the clamp.",
        part_ref="Body_Clamp",
    )
    second = append_project_memory_tool(
        category="decision",
        content="Switch clamp material to ABS for thermal stability.",
        part_ref="Body_Clamp",
        supersedes=first["entry_id"],
        confirmation_token="legacy-optional-token",
    )
    assert second["status"] == "appended"
    assert second["supersedes"] == first["entry_id"]
    assert second["part_ref"] == "Body_Clamp"


def test_verification_tools_and_auto_recording(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = tmp_path / "project" / "01_parts" / "Bracket.FCStd"
    document.parent.mkdir(parents=True)
    document.write_bytes(b"saved")

    def fake_call(
        method: str,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        del params, timeout
        if method == "walter.hello":
            return {
                "active_document": "Bracket",
                "active_document_file_path": str(document),
                "state_revision": 6,
            }
        if method == "inspect_document":
            return {"file_path": str(document)}
        if method == "audit_geometry":
            return {
                "doc_name": "Bracket",
                "file_path": str(document),
                "state_revision": 2,
                "valid_geometry": True,
                "interference": False,
                "objects": [{"Name": "Body_Bracket", "valid_geometry": True}],
                "pairs": [],
                "warnings": [],
            }
        if method == "audit_dfm":
            return {
                "doc_name": "Bracket",
                "file_path": str(document),
                "state_revision": 3,
                "process": "fdm",
                "valid": False,
                "geometry": {"valid_geometry": True, "interference": False},
                "violations": [
                    {
                        "code": "MIN_WALL",
                        "severity": "major",
                        "object_name": "Body_Bracket",
                        "sub_element": "Face1",
                        "message": "Thin wall",
                        "measured": 0.5,
                        "limit": 0.8,
                    }
                ],
                "scope_limitations": [],
            }
        if method == "run_fem_analysis":
            return {
                "doc_name": "Bracket",
                "file_path": str(document),
                "state_revision": 4,
                "analysis_type": "static",
                "solved": True,
                "sources": [{"Name": "Body_Bracket"}],
                "results": {
                    "max_von_mises_mpa": 110.2,
                    "max_displacement_mm": 0.04,
                    "safety_factor": 2.3,
                },
                "heatmap": {"data_base64": base64.b64encode(b"png").decode("ascii")},
            }
        if method == "get_background_job_status":
            return {
                "job_id": "fem-job-9",
                "status": "completed",
                "result": {
                    "doc_name": "Bracket",
                    "file_path": str(document),
                    "state_revision": 5,
                    "analysis_type": "static",
                    "solved": True,
                    "sources": [{"Name": "Body_Bracket"}],
                    "results": {"max_von_mises_mpa": 98.0, "safety_factor": 2.6},
                },
            }
        if method == "export_manufacturing":
            return {
                "doc_name": "Bracket",
                "file_path": str(document),
                "state_revision": 6,
                "format": "step",
                "output_path": str(tmp_path / "Bracket.step"),
                "byte_size": 1024,
                "sha256": "abc123",
                "verified": True,
                "verification": {"passed": True, "max_bbox_delta_mm": 0.001},
            }
        raise AssertionError(f"Unexpected method: {method}")

    monkeypatch.setattr("walter_mcp.server.client.call", fake_call)

    geom = audit_geometry_tool(object_names=["Body_Bracket"])
    dfm = audit_dfm_tool(object_names=["Body_Bracket"], process="fdm")
    fem = run_fem_analysis_tool(
        object_name="Body_Bracket",
        fixed_sub_elements=["Face1"],
        expected_revision=3,
    )
    job_first = get_background_job_status_tool(job_id="fem-job-9")
    job_second = get_background_job_status_tool(job_id="fem-job-9")
    exported = export_manufacturing_tool(
        format="step",
        object_names=["Body_Bracket"],
        output_path=str(tmp_path / "Bracket.step"),
    )
    manual = record_verification_result_tool(
        check_type="visual_qa",
        status="pass",
        summary="Isometric and ortho views match specification.",
        part_ref="Body_Bracket",
        state_revision=6,
        source="agent:walter-qa",
    )

    assert "verification_record_id" in geom
    assert "verification_record_id" in dfm
    assert "verification_record_id" in fem[0]
    assert (
        job_first["result"]["verification_record_id"]
        == job_second["result"]["verification_record_id"]
    )
    assert "verification_record_id" in exported
    assert manual["record_status"] == "recorded"

    all_results = get_verification_results_tool()
    assert all_results["entry_count"] == 6
    assert all_results["path"] == str(
        tmp_path / "project" / "walter_docs" / "verification.json"
    )
    assert Path(all_results["markdown_path"]).is_file()
    failed_dfm = query_verification_results_tool(
        check_types=["dfm"],
        statuses=["fail"],
        part_ref="Body_Bracket",
    )
    assert failed_dfm["total_count"] == 1
    assert failed_dfm["entries"][0]["state_revision"] == 3


def test_project_handoff_mcp_tools_round_trip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from walter_mcp.server import get_project_handoff as get_project_handoff_tool
    from walter_mcp.server import save_project_handoff as save_project_handoff_tool

    doc_path = tmp_path / "project" / "01_parts" / "Bracket.FCStd"
    doc_path.parent.mkdir(parents=True)
    doc_path.write_bytes(b"FCStd")

    class _FakeClient:
        def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
            assert method == "walter.hello"
            return {
                "active_document": "Bracket",
                "active_document_file_path": str(doc_path),
                "state_revision": 12,
            }

    monkeypatch.setattr("walter_mcp.server.client", _FakeClient())

    saved = save_project_handoff_tool(
        goal="Finish Bracket ribs before FEM",
        completed=["Base pad extruded"],
        next_steps=["Add gusset pad", "Run audit_geometry"],
        state_revision=12,
        agent="codex",
    )
    assert saved["status"] == "saved"
    assert saved["entry"]["document_ref"] == "01_parts/Bracket.FCStd"

    fetched = get_project_handoff_tool()
    assert fetched["has_handoff"] is True
    assert fetched["current"]["goal"] == "Finish Bracket ribs before FEM"
    assert fetched["current"]["agent"] == "codex"
    assert fetched["current"]["state_revision"] == 12
    assert Path(fetched["markdown_path"]).is_file()


def test_auto_record_skips_when_file_path_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda _method, _params: {
            "doc_name": "Unsaved",
            "state_revision": 0,
            "valid_geometry": True,
            "interference": False,
            "objects": [],
            "pairs": [],
            "warnings": [],
        },
    )
    result = audit_geometry_tool(object_names=["Body"])
    assert "verification_record_id" not in result
    assert list(tmp_path.iterdir()) == []


def test_project_memory_reads_from_active_document_not_mcp_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = tmp_path / "cad" / "Active.FCStd"
    document.parent.mkdir()
    document.write_bytes(b"saved")
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda method: {"file_path": str(document)}
        if method == "inspect_document"
        else {},
    )

    memory = get_project_memory_tool()

    assert memory["path"] == str(
        document.parent / "walter_docs" / "decisions.json"
    )


def test_project_memory_routes_append_to_current_active_document(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = tmp_path / "first" / "First.FCStd"
    second = tmp_path / "second" / "Second.FCStd"
    for document in (first, second):
        document.parent.mkdir()
        document.write_bytes(b"saved")
    active = {"path": first}
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda method: {"file_path": str(active["path"])}
        if method == "inspect_document"
        else {},
    )

    first_entry = append_project_memory_tool(
        category="workflow",
        content="Run manufacturing review after the native model is stable.",
    )
    active["path"] = second
    second_entry = append_project_memory_tool(
        category="decision",
        content="Use stainless fasteners for the second project.",
    )

    assert first_entry["project_memory_path"] == str(
        first.parent / "walter_docs" / "decisions.json"
    )
    assert second_entry["project_memory_path"] == str(
        second.parent / "walter_docs" / "decisions.json"
    )
    assert (first.parent / "walter_docs" / "decisions.json").is_file()
    assert (second.parent / "walter_docs" / "decisions.json").is_file()


def test_mcp_viewport_preserves_image_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    response = {
        "doc_name": "Document",
        "display_mode": "rendered",
        "images": [
            {
                "view": "iso",
                "mime_type": "image/png",
                "width": 1,
                "height": 1,
                "data_base64": base64.b64encode(b"png").decode("ascii"),
                "sha256": "digest",
            }
        ],
    }
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda _method, _params: response,
    )

    content = capture_viewport_tool()

    assert content[0]["images"][0] == {
        "view": "iso",
        "mime_type": "image/png",
        "width": 1,
        "height": 1,
        "sha256": "digest",
    }
    assert getattr(content[1], "data", None) == b"png"


def test_mcp_viewport_forwards_clip_plane(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []
    response = {
        "doc_name": "Document",
        "display_mode": "rendered",
        "clip_plane": {
            "point": [5.0, 0.0, 0.0],
            "normal": [1.0, 0.0, 0.0],
        },
        "images": [],
    }
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda method, params: calls.append((method, params)) or response,
    )

    capture_viewport_tool(
        clip_plane=ClipPlaneInput(
            point=(5.0, 0.0, 0.0),
            normal=(2.0, 0.0, 0.0),
        )
    )

    assert calls[0][0] == "capture_viewport"
    assert calls[0][1]["clip_plane"] == {
        "point": (5.0, 0.0, 0.0),
        "normal": (2.0, 0.0, 0.0),
    }


def test_mcp_viewport_persists_oscar_asset(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []
    response = {
        "doc_name": "Document",
        "display_mode": "wireframe",
        "images": [
            {
                "view": "top",
                "mime_type": "image/png",
                "width": 2100,
                "height": 2970,
                "output_path": "/tmp/Document-wireframe-top.png",
                "sha256": "digest",
            }
        ],
    }
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda method, params: calls.append((method, params)) or response,
    )

    content = capture_viewport_tool(
        views=["top"],
        display_mode="wireframe",
        resolution=[2100, 2970],
        output_dir="/tmp",
        overwrite=True,
        frame_object_name="OscarReferenceImage",
    )

    assert calls[0][0] == "capture_viewport_asset"
    assert calls[0][1]["output_dir"] == "/tmp"
    assert calls[0][1]["overwrite"] is True
    assert calls[0][1]["frame_object_name"] == "OscarReferenceImage"
    assert content[0]["images"][0]["output_path"].endswith("top.png")
    assert len(content) == 1


def test_mcp_viewport_stages_for_oscar_without_inline_images(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WALTER_OSCAR_HANDOFF_DIR", str(tmp_path / "handoff"))
    calls: list[tuple[str, dict[str, Any]]] = []
    response = {
        "doc_name": "Document",
        "display_mode": "rendered",
        "images": [
            {
                "view": "iso",
                "mime_type": "image/png",
                "width": 100,
                "height": 100,
                "data_base64": base64.b64encode(b"pngbytes").decode("ascii"),
                "sha256": "digest",
            }
        ],
    }
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda method, params: calls.append((method, params)) or response,
    )

    content = capture_viewport_tool(stage_for_oscar=True)

    assert calls[0][0] == "capture_viewport"
    assert len(content) == 1
    staged_path = Path(content[0]["images"][0]["output_path"])
    assert staged_path.is_file()
    assert staged_path.read_bytes() == b"pngbytes"


@pytest.mark.parametrize("preset", ["qa_ortho", "qa_assembly_section"])
def test_mcp_viewport_qa_presets_default_to_staged_no_inline_images(
    preset: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WALTER_OSCAR_HANDOFF_DIR", str(tmp_path / "handoff"))
    calls: list[tuple[str, dict[str, Any]]] = []
    response = {
        "doc_name": "Document",
        "display_mode": "rendered",
        "preset": preset,
        "images": [
            {
                "view": "iso",
                "mime_type": "image/png",
                "width": 100,
                "height": 100,
                "data_base64": base64.b64encode(b"pngbytes").decode("ascii"),
                "sha256": "digest",
            }
        ],
    }
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda method, params: calls.append((method, params)) or response,
    )

    content = capture_viewport_tool(preset=preset)  # type: ignore[arg-type]

    assert calls[0][0] == "capture_viewport"
    assert calls[0][1]["preset"] == preset
    assert "views" not in calls[0][1]
    assert len(content) == 1
    assert "data_base64" not in content[0]["images"][0]
    staged_path = Path(content[0]["images"][0]["output_path"])
    assert staged_path.is_file()
    assert staged_path.read_bytes() == b"pngbytes"


def test_mcp_viewport_qa_preset_return_images_override(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WALTER_OSCAR_HANDOFF_DIR", str(tmp_path / "handoff"))
    response = {
        "doc_name": "Document",
        "display_mode": "rendered",
        "preset": "qa_assembly_section",
        "images": [
            {
                "view": "iso",
                "mime_type": "image/png",
                "width": 100,
                "height": 100,
                "data_base64": base64.b64encode(b"pngbytes").decode("ascii"),
                "sha256": "digest",
            }
        ],
    }
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda _method, _params: response,
    )

    content = capture_viewport_tool(
        preset="qa_assembly_section",
        section_axis="z",
        return_images=True,
    )

    assert len(content) == 2
    assert getattr(content[1], "data", None) == b"pngbytes"


def test_mcp_export_forwards_strict_options(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda method, params: calls.append((method, params)) or {"verified": True},
    )

    result = export_manufacturing_tool(
        "dxf",
        ["Pad"],
        "/tmp/pad.dxf",
        face_sub_element="Face6",
        dimensional_tolerance=0.005,
        overwrite=True,
        doc_name="Document",
    )

    assert result == {"verified": True}
    assert calls == [
        (
            "export_manufacturing",
            {
                "doc_name": "Document",
                "format": "dxf",
                "object_names": ["Pad"],
                "output_path": "/tmp/pad.dxf",
                "face_sub_element": "Face6",
                "mesh_deviation": 0.05,
                "dimensional_tolerance": 0.005,
                "mesh_volume_relative_tolerance": 0.01,
                "overwrite": True,
            },
        )
    ]


def test_mcp_documentation_tools_forward_strict_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda method, params: calls.append((method, params)) or {"ok": True},
    )

    snapshot = export_semantic_snapshot_tool(
        "/tmp/model.fcstd.snapshot.json",
        overwrite=True,
        doc_name="Document",
    )
    drawing = create_techdraw_page_tool(
        ["Body"],
        7,
        page_name="AssemblyDrawing",
        projection_standard="third_angle",
        scale=0.5,
        doc_name="Document",
    )
    attached = attach_reference_image_tool(
        "/tmp/rectified.png",
        "XY",
        210.0,
        297.0,
        (0.0, 0.0, 0.0),
        12,
        transparency=60.0,
        object_name="PhotoReference",
        doc_name="Document",
    )
    query = query_document_tool(
        object_names=["RoverParams"],
        fields=["properties", "expressions"],
        property_names=["wheelbase"],
        offset=2,
        limit=5,
        doc_name="Document",
    )

    assert snapshot == {"ok": True}
    assert drawing == {"ok": True}
    assert query == {"ok": True}
    assert attached == {"ok": True}
    assert calls == [
        (
            "export_semantic_snapshot",
            {
                "doc_name": "Document",
                "output_path": "/tmp/model.fcstd.snapshot.json",
                "overwrite": True,
            },
        ),
        (
            "create_techdraw_page",
            {
                "doc_name": "Document",
                "object_names": ["Body"],
                "expected_revision": 7,
                "page_name": "AssemblyDrawing",
                "page_label": "WALTER Drawing",
                "projection_standard": "third_angle",
                "scale": 0.5,
                "deadline_ms": 30000,
            },
        ),
        (
            "attach_reference_image",
            {
                "doc_name": "Document",
                "image_path": "/tmp/rectified.png",
                "plane": "XY",
                "width_mm": 210.0,
                "height_mm": 297.0,
                "origin_offset_mm": (0.0, 0.0, 0.0),
                "transparency": 60.0,
                "expected_revision": 12,
                "object_name": "PhotoReference",
                "label": "O.S.C.A.R. Reference Image",
            },
        ),
        (
            "query_document",
            {
                "doc_name": "Document",
                "object_names": ["RoverParams"],
                "fields": ["properties", "expressions"],
                "property_names": ["wheelbase"],
                "compact": True,
                "offset": 2,
                "limit": 5,
            },
        ),
    ]


def test_mcp_dfm_forwards_strict_options(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda method, params: calls.append((method, params)) or {"valid": False},
    )

    result = audit_dfm_tool(
        ["ThinBox"],
        min_wall_thickness=0.6,
        max_overhang_angle=40.0,
        highlight=True,
        doc_name="Document",
    )

    assert result == {"valid": False}
    assert calls == [
        (
            "audit_dfm",
            {
                "doc_name": "Document",
                "object_names": ["ThinBox"],
                "process": "fdm",
                "min_wall_thickness": 0.6,
                "max_overhang_angle": 40.0,
                "interference_threshold": 0.05,
                "highlight": True,
            },
        )
    ]


def test_mcp_cnc_dfm_forwards_corner_radius(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda method, params: calls.append((method, params)) or {"valid": True},
    )

    result = audit_dfm_tool(
        ["Bracket"],
        process="cnc",
        min_internal_corner_radius=2.5,
        max_tool_reach=30.0,
        stock_object_name="RawStock",
        stock_allowance=1.5,
        fixture_object_names=["Fixture"],
        tool_diameter=3.0,
        holder_diameter=8.0,
        tool_stickout=12.0,
        tool_taper_angle=7.5,
        tool_axis=(0.0, 0.0, 1.0),
        lateral_toolpath_points=[(5.0, 5.0), (15.0, 5.0)],
        doc_name="Document",
    )

    assert result == {"valid": True}
    assert calls == [
        (
            "audit_dfm",
            {
                "doc_name": "Document",
                "object_names": ["Bracket"],
                "process": "cnc",
                "min_internal_corner_radius": 2.5,
                "max_tool_reach": 30.0,
                "stock_object_name": "RawStock",
                "stock_allowance": 1.5,
                "fixture_object_names": ["Fixture"],
                "tool_diameter": 3.0,
                "holder_diameter": 8.0,
                "tool_stickout": 12.0,
                "tool_taper_angle": 7.5,
                "tool_axis": (0.0, 0.0, 1.0),
                "lateral_toolpath_points": [(5.0, 5.0), (15.0, 5.0)],
                "interference_threshold": 0.05,
                "highlight": False,
            },
        )
    ]


def test_mcp_fem_forwards_deadline_and_streams_heatmap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, dict[str, Any], float]] = []
    response = {
        "solved": True,
        "heatmap": {
            "data_base64": base64.b64encode(b"png").decode("ascii"),
            "view": "iso",
            "sha256": "digest",
        },
    }

    def call(method: str, params: dict[str, Any], *, timeout: float) -> dict[str, Any]:
        calls.append((method, params, timeout))
        return response.copy()

    monkeypatch.setattr("walter_mcp.server.client.call", call)

    content = run_fem_analysis_tool(
        "Beam",
        ["Face1"],
        7,
        loads=[
            {
                "type": "force",
                "references": ["Face2"],
                "force_n": 100.0,
                "direction_sub_element": "Edge1",
            }
        ],
        yield_strength_mpa=250.0,
        check_convergence=True,
        timeout_seconds=30.0,
        capture_heatmap=True,
        doc_name="Document",
    )

    assert content[0]["solved"] is True
    assert content[0]["heatmap"] == {"view": "iso", "sha256": "digest"}
    assert getattr(content[1], "data", None) == b"png"
    assert calls[0][0] == "run_fem_analysis"
    assert calls[0][2] == 35.0
    assert calls[0][1]["expected_revision"] == 7
    assert calls[0][1]["loads"][0]["force_n"] == 100.0
    assert calls[0][1]["check_convergence"] is True


def test_mcp_run_reusable_tool_forwards_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, dict[str, Any], float]] = []

    def call(method: str, params: dict[str, Any], *, timeout: float) -> dict[str, Any]:
        calls.append((method, params, timeout))
        return {"ok": True}

    monkeypatch.setattr("walter_mcp.server.client.call", call)

    default_result = run_reusable_tool_tool(
        "mesh_to_brep_deviation",
        {"body_name": "Body", "mesh_object_name": "Mesh", "tolerance_mm": 0.5},
        3,
    )
    custom_result = run_reusable_tool_tool(
        "mesh_to_brep_deviation",
        {"body_name": "Body", "mesh_object_name": "Mesh", "tolerance_mm": 0.5},
        4,
        timeout_seconds=120.0,
        doc_name="Box",
    )

    assert default_result == {"ok": True}
    assert custom_result == {"ok": True}
    assert calls[0][0] == "run_reusable_tool"
    assert calls[0][2] == 65.0
    assert "timeout_seconds" not in calls[0][1]
    assert calls[0][1]["expected_revision"] == 3
    assert calls[1][0] == "run_reusable_tool"
    assert calls[1][2] == 125.0
    assert "timeout_seconds" not in calls[1][1]
    assert calls[1][1]["expected_revision"] == 4
    assert calls[1][1]["doc_name"] == "Box"


def test_client_applies_and_restores_per_call_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeSocket:
        def __init__(self) -> None:
            self.timeout = 10.0

        def gettimeout(self) -> float:
            return self.timeout

        def settimeout(self, value: float) -> None:
            self.timeout = value

        def close(self) -> None:
            return None

    client = WalterClient()
    client._socket = FakeSocket()  # type: ignore[assignment]
    observed: list[float] = []

    def exchange(_method: str, _params: dict[str, Any]) -> dict[str, Any]:
        observed.append(client._socket.gettimeout())  # type: ignore[union-attr]
        return {"solved": True}

    monkeypatch.setattr(client, "_exchange_unlocked", exchange)

    assert client.call("run_fem_analysis", timeout=50.0) == {"solved": True}
    assert observed == [50.0]
    assert client._socket.gettimeout() == 10.0  # type: ignore[union-attr]


def test_project_knowledge_tools_resolve_active_saved_document(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    document = tmp_path / "project" / "01_parts" / "bracket.FCStd"
    document.parent.mkdir(parents=True)
    calls: list[dict[str, Any]] = []

    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda method, params=None, **_kwargs: (
            {
                "active_document": "bracket",
                "active_document_file_path": str(document),
                "state_revision": 1,
            }
            if method == "walter.hello"
            else pytest.fail(f"Unexpected method: {method} ({params})")
        ),
    )

    def search(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        assert args == ("bracket coating",)
        calls.append(kwargs)
        return []

    monkeypatch.setattr(
        "walter_mcp.server.search_local_engineering_knowledge",
        search,
    )

    assert search_knowledge_tool("bracket coating", scope="project") == []
    assert calls[0]["document_path"] == str(document)

    monkeypatch.setattr(
        "walter_mcp.server.record_local_engineering_lesson",
        lambda **kwargs: calls.append(kwargs) or {"recorded": True},
    )
    assert record_lesson_tool(
        "Coating choice",
        "general",
        "aluminum",
        "Use the approved local coating supplier.",
        scope="project",
    ) == {"recorded": True}
    assert calls[-1]["document_path"] == str(document)


def test_client_does_not_retry_read_on_timeout_but_retries_on_disconnect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = WalterClient(timeout=2.5)
    attempts = 0

    class FakeSocket:
        def settimeout(self, _timeout: float) -> None:
            return None

        def close(self) -> None:
            return None

    client._socket = FakeSocket()  # type: ignore[assignment]

    def timeout_exchange(_method: str, _params: dict[str, Any]) -> dict[str, Any]:
        nonlocal attempts
        attempts += 1
        raise TimeoutError("timed out")

    def reconnect() -> None:
        client._socket = FakeSocket()  # type: ignore[assignment]

    monkeypatch.setattr(client, "_exchange_unlocked", timeout_exchange)
    monkeypatch.setattr(client, "_connect_unlocked", reconnect)

    with pytest.raises(WalterClientError, match="not retried") as exc_info:
        client.call("query_document", {"fields": ["shape"]})

    assert attempts == 1
    assert exc_info.value.error_code == "TIMEOUT_EXCEEDED"
    assert exc_info.value.data == {
        "method": "query_document",
        "timeout_seconds": 2.5,
    }

    attempts = 0
    client._socket = FakeSocket()  # type: ignore[assignment]

    def flaky_exchange(_method: str, _params: dict[str, Any]) -> dict[str, Any]:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ConnectionError("dropped")
        return {"ok": True}

    monkeypatch.setattr(client, "_exchange_unlocked", flaky_exchange)

    assert client.call("query_document", {"fields": ["identity"]}) == {"ok": True}
    assert attempts == 2


@pytest.mark.parametrize(
    ("exc", "expected_code", "expected_message"),
    [
        (
            WalterClientError(
                "views must be a list containing: iso, front, top, right",
                error_code="INVALID_REQUEST",
                data={"views": ["back"]},
            ),
            "INVALID_REQUEST",
            "views must be a list containing: iso, front, top, right",
        ),
        (
            ProjectMemoryError("A saved active FCStd document is required"),
            "PROJECT_MEMORY_ERROR",
            "A saved active FCStd document is required",
        ),
        (
            ValueError("bad argument"),
            "INVALID_REQUEST",
            "bad argument",
        ),
    ],
)
def test_mcp_server_surfaces_structured_errors(
    monkeypatch: pytest.MonkeyPatch,
    exc: BaseException,
    expected_code: str,
    expected_message: str,
) -> None:
    def failing_call(
        _method: str,
        _params: dict[str, Any] | None = None,
        **_kwargs: Any,
    ) -> dict[str, Any]:
        raise exc

    monkeypatch.setattr("walter_mcp.server.client.call", failing_call)
    result = asyncio.run(
        mcp_server._handle_call_tool(
            SimpleNamespace(),  # type: ignore[arg-type]
            SimpleNamespace(name="query_document", arguments={}),  # type: ignore[arg-type]
        )
    )

    assert result.is_error is True
    text = result.content[0].text
    assert expected_code in text
    assert expected_message in text
    payload = json.loads(text.split(": ", 1)[1])
    assert payload["error_code"] == expected_code
    assert payload["message"] == expected_message


def test_audit_middleware_marks_mapping_and_object_errors(
    tmp_path: Path,
) -> None:
    audit = McpAuditLog(tmp_path / "audit.jsonl")
    middleware = AuditMiddleware(audit)

    async def return_mapping(_context: Any) -> dict[str, Any]:
        return {"isError": True, "content": []}

    async def return_object(_context: Any) -> SimpleNamespace:
        return SimpleNamespace(is_error=True, content=[])

    context = SimpleNamespace(
        method="tools/call",
        request_id=1,
        params={"name": "audit_geometry", "arguments": {}},
    )
    asyncio.run(middleware(context, return_mapping))
    asyncio.run(middleware(context, return_object))

    events = audit.summary()["recent"]
    assert len(events) == 2
    assert events[0]["status"] == "error"
    assert events[0]["result"]["isError"] is True
    assert events[1]["status"] == "error"


def test_audit_query_compact_returns_concise_rows(tmp_path: Path) -> None:
    audit = McpAuditLog(tmp_path / "audit.jsonl")
    audit.record(
        "mcp_tool_call",
        tool_name="query_sub_elements",
        status="ok",
        duration_ms=12.345,
        result={"result_id": "res-123", "summary": "large payload omitted"},
    )
    audit.record(
        "bridge_call",
        method="set_parameter",
        status="error",
        duration_ms=4.567,
        error="REVISION_MISMATCH",
    )

    page = audit.query(compact=True, limit=10)
    assert page["filters"]["compact"] is True
    assert page["returned_count"] == 2
    err_row, ok_row = page["events"]
    assert err_row["method"] == "set_parameter"
    assert err_row["duration_ms"] == 4.6
    assert err_row["error"] == "REVISION_MISMATCH"
    assert ok_row["tool_name"] == "query_sub_elements"
    assert ok_row["duration_ms"] == 12.3
    assert ok_row["result_id"] == "res-123"
    assert "result" not in ok_row


def test_audit_query_result_filters_projects_and_sorts(tmp_path: Path) -> None:
    audit = McpAuditLog(tmp_path / "audit.jsonl")
    result_id = audit.store_result(
        method="query_sub_elements",
        bridge_request_id=42,
        result={
            "sub_elements": [
                {
                    "sub_element": "Face1",
                    "area": 50.0,
                    "bounding_box": {"z_min": 0.0, "z_max": 0.0},
                    "geometry_type": "plane",
                },
                {
                    "sub_element": "Face2",
                    "area": 250.0,
                    "bounding_box": {"z_min": 80.0, "z_max": 80.0},
                    "geometry_type": "plane",
                },
                {
                    "sub_element": "Face3",
                    "area": 120.0,
                    "bounding_box": {"z_min": 75.0, "z_max": 75.0},
                    "geometry_type": "cylinder",
                },
            ]
        },
    )
    assert result_id is not None

    # Auto-detects sub_elements list, filters by nested dot-path, sorts, and projects
    filtered = audit.query_result(
        result_id=result_id,
        where=[
            {"field": "bounding_box.z_min", "op": "gte", "value": 70.0},
            {"field": "geometry_type", "op": "contains", "value": "PLAN"},
        ],
        select=["sub_element", "area", "bounding_box.z_min"],
        sort_by="area",
        descending=True,
    )
    assert filtered["found"] is True
    assert filtered["item_path"] == "sub_elements"
    assert filtered["total_count"] == 3
    assert filtered["matched_count"] == 1
    assert filtered["items"] == [
        {"sub_element": "Face2", "area": 250.0, "bounding_box.z_min": 80.0}
    ]

    # Explicit in/exists/ne operators and missing sort key pushed to end
    with_ne = audit.query_result(
        bridge_request_id=42,
        item_path="sub_elements",
        where=[
            {"field": "sub_element", "op": "in", "value": ["Face1", "Face3"]},
            {"field": "missing_key", "op": "exists", "value": False},
        ],
        sort_by="area",
        descending=False,
        limit=1,
        offset=1,
    )
    assert with_ne["matched_count"] == 2
    assert with_ne["returned_count"] == 1
    assert with_ne["items"][0]["sub_element"] == "Face3"

    # Non-existent item_path raises ValueError
    with pytest.raises(ValueError, match="item_path"):
        audit.query_result(result_id=result_id, item_path="does_not_exist")

    # Invalid dot-path raises ValueError
    with pytest.raises(ValueError, match="dot-path"):
        audit.query_result(result_id=result_id, select=["bad..path"])


def test_audit_query_result_supports_bracket_array_indexing_on_batch_query_document(
    tmp_path: Path,
) -> None:
    audit = McpAuditLog(tmp_path / "audit.jsonl")
    result_id = audit.store_result(
        method="query_document",
        bridge_request_id=77,
        result={
            "batch": True,
            "count": 4,
            "results": [
                {"doc_name": "Doc0", "objects": [{"Name": "Part0", "TypeId": "PartDesign::Body"}]},
                {"doc_name": "Doc1", "objects": [{"Name": "Part1", "TypeId": "PartDesign::Body"}]},
                {"doc_name": "Doc2", "objects": [{"Name": "Part2", "TypeId": "App::VarSet"}]},
                {
                    "doc_name": "Assembly___Full",
                    "objects": [
                        {"Name": "Frame", "TypeId": "App::Link", "volume": 120.0},
                        {"Name": "Toolhead_COTS_STEP", "TypeId": "Part::Feature", "volume": 450.0},
                        {"Name": "Gantry", "TypeId": "App::Link", "volume": 310.0},
                    ],
                },
            ],
        },
    )
    assert result_id is not None

    # Bracket indexing on batched query_document result
    queried = audit.query_result(
        result_id=result_id,
        item_path="results[3].objects",
        where=[{"field": "volume", "op": "gte", "value": 200.0}],
        select=["Name", "TypeId", "volume"],
        sort_by="volume",
        descending=True,
    )
    assert queried["found"] is True
    assert queried["item_path"] == "results[3].objects"
    assert queried["total_count"] == 3
    assert queried["matched_count"] == 2
    assert queried["items"] == [
        {"Name": "Toolhead_COTS_STEP", "TypeId": "Part::Feature", "volume": 450.0},
        {"Name": "Gantry", "TypeId": "App::Link", "volume": 310.0},
    ]

    # Deep chained bracket indexing
    nested_name = audit.query_result(
        result_id=result_id,
        item_path="results[3].objects[0].Name",
    )
    assert nested_name["value"] == "Frame"

    # Backward-compatible dot-numeric indexing
    dot_numeric = audit.query_result(
        result_id=result_id,
        item_path="results.3.objects",
    )
    assert dot_numeric["total_count"] == 3

    # Out-of-bounds index raises ValueError matching item_path
    with pytest.raises(ValueError, match="item_path"):
        audit.query_result(result_id=result_id, item_path="results[99].objects")

    # Malformed bracket syntax raises ValueError matching dot-path
    for bad_path in ("results[]", "results[-1]", "results[abc]", "results[0", "results[0]extra"):
        with pytest.raises(ValueError, match="dot-path"):
            audit.query_result(result_id=result_id, item_path=bad_path)


def _make_compact_faces_payload(count: int) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "doc_name": "Assembly_v2",
        "untrusted_model_metadata": True,
        "state_revision": 2115,
        "object": {"Name": "Body005", "Label": "Pusher", "TypeId": "App::Link"},
        "coordinate_space": "object_shape",
        "filters": {"sub_element_types": ["face"], "compact": True},
        "total_count": count,
        "returned_count": count,
        "offset": 0,
        "limit": 500,
        "sub_elements": [
            {
                "sub_element": f"Face{i}",
                "geometry_type": "plane",
                "bbox": [45.5773, 4.7215, -291.2259, 50.2773, 4.7215, -288.7259],
                "area": 11.75,
                "normal": [0.0, 1.0, 0.0],
            }
            for i in range(1, count + 1)
        ],
    }


def test_call_tool_minifies_compact_faces_without_truncation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = _make_compact_faces_payload(38)
    assert len(json.dumps(payload, indent=2).encode("utf-8")) > 8500
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda *_args, **_kwargs: payload,
    )
    monkeypatch.delenv("WALTER_MAX_INLINE_BYTES", raising=False)

    result = asyncio.run(
        mcp_server.call_tool(
            "query_sub_elements",
            {"object_name": "Body005", "sub_element_types": ["face"], "compact": True},
        )
    )

    assert result.is_error is False
    raw = result.content[0].text
    assert len(raw.encode("utf-8")) <= 8500
    parsed = json.loads(raw)
    assert "truncated_for_inline" not in parsed
    assert len(parsed["sub_elements"]) == 38
    assert "\n  " not in raw


def test_call_tool_trims_oversized_result_and_links_full_stored_record(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    temp_audit = McpAuditLog(tmp_path / "audit.jsonl")
    payload = _make_compact_faces_payload(150)

    def fake_call(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        temp_audit.store_result(
            method="query_sub_elements",
            bridge_request_id=99,
            result=payload,
        )
        return payload

    monkeypatch.setattr("walter_mcp.server.audit_log", temp_audit)
    monkeypatch.setattr("walter_mcp.server.client.call", fake_call)
    monkeypatch.delenv("WALTER_MAX_INLINE_BYTES", raising=False)

    result = asyncio.run(
        mcp_server.call_tool(
            "query_sub_elements",
            {"object_name": "Body005", "sub_element_types": ["face"], "compact": True},
        )
    )

    assert result.is_error is False
    raw = result.content[0].text
    assert len(raw.encode("utf-8")) <= 8500
    parsed = json.loads(raw)
    assert parsed["truncated_for_inline"] is True
    kept = parsed["inline_returned_count"]
    assert 0 < kept < 150
    assert parsed["returned_count"] == kept
    assert parsed["next_offset"] == kept
    assert result.structured_content["truncated_for_inline"] is True
    assert len(result.structured_content["sub_elements"]) == kept
    stored_id = parsed["result_id"]
    assert isinstance(stored_id, str) and stored_id

    # query_mcp_result must still see all 150 untruncated faces
    full_query = temp_audit.query_result(
        result_id=stored_id,
        where=[{"field": "sub_element", "op": "eq", "value": "Face150"}],
    )
    assert full_query["found"] is True
    assert full_query["total_count"] == 150
    assert full_query["matched_count"] == 1
    assert full_query["items"][0]["sub_element"] == "Face150"


def test_call_tool_inline_budget_disabled_with_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = _make_compact_faces_payload(38)
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda *_args, **_kwargs: payload,
    )
    monkeypatch.setenv("WALTER_MAX_INLINE_BYTES", "0")

    result = asyncio.run(
        mcp_server.call_tool(
            "query_sub_elements",
            {"object_name": "Body005", "sub_element_types": ["face"], "compact": True},
        )
    )

    assert len(result.content[0].text.encode("utf-8")) > 8500


def test_default_compact_true_for_query_and_audit_tools() -> None:
    tools = {tool.name: tool for tool in asyncio.run(mcp_server.list_tools())}
    assert tools["query_document"].input_schema["properties"]["compact"]["default"] is True
    assert tools["query_sub_elements"].input_schema["properties"]["compact"]["default"] is True
    assert tools["query_mcp_audit"].input_schema["properties"]["compact"]["default"] is True
    assert tools["audit_dfm"].input_schema["properties"]["compact"]["default"] is True
    assert "since_revision" in tools["inspect_document"].input_schema["properties"]


def test_audit_query_defaults_to_compact_and_preserves_full(tmp_path: Path) -> None:
    audit = McpAuditLog(tmp_path / "audit.jsonl")
    audit.record("mcp_tool_call", tool_name="query_document", status="ok", arguments={"x": 1})
    default_page = audit.query(limit=10)
    assert default_page["filters"]["compact"] is True
    assert "arguments" not in default_page["events"][0]

    full_page = audit.query(compact=False, limit=10)
    assert full_page["filters"]["compact"] is False
    assert full_page["events"][0]["arguments"] == {"x": 1}


def test_mcp_audit_dfm_compact_groups_and_preserves_full_result(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    temp_audit = McpAuditLog(tmp_path / "audit.jsonl", enabled=True)
    raw_violations = [
        {
            "code": "MAX_OVERHANG_ANGLE",
            "severity": "error",
            "object_name": "Body",
            "sub_elements": [f"Face{i}"],
            "measured": 50.123456 + i * 0.0001,
            "limit": 45.0,
        }
        for i in range(1, 6)
    ] + [
        {
            "code": "MIN_WALL_THICKNESS",
            "severity": "warning",
            "object_name": "Rib",
            "sub_elements": ["Face9"],
            "measured": 0.4,
            "limit": 0.8,
        }
    ]
    raw_payload = {
        "doc_name": "Doc",
        "file_path": None,
        "state_revision": 4,
        "process": "fdm",
        "valid": False,
        "violation_count": len(raw_violations),
        "violations": raw_violations,
        "scope_limitations": [],
        "geometry": {"valid_geometry": True, "interference": False},
    }
    def fake_call(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        temp_audit.store_result(
            method="audit_dfm",
            bridge_request_id=101,
            result=raw_payload,
        )
        return raw_payload

    monkeypatch.setattr("walter_mcp.server.audit_log", temp_audit)
    monkeypatch.setattr("walter_mcp.server.client.call", fake_call)

    compact_call = asyncio.run(
        mcp_server.call_tool("audit_dfm", {"object_names": ["Body", "Rib"], "process": "fdm"})
    )
    assert compact_call.is_error is False
    compact_res = compact_call.structured_content
    assert compact_res["compact"] is True
    assert compact_res["violation_count"] == 6
    assert compact_res["rule_count"] == 2
    assert len(compact_res["violations"]) == 2
    overhang_group = next(
        g for g in compact_res["violations"] if g["code"] == "MAX_OVERHANG_ANGLE"
    )
    assert overhang_group["count"] == 5
    assert overhang_group["object_names"] == ["Body"]
    assert len(overhang_group["examples"]) == 3
    assert overhang_group["examples"][0]["measured"] == 50.1236
    assert "result_id" in compact_res
    assert "hint" in compact_res

    stored = temp_audit.query_result(
        result_id=compact_res["result_id"],
        item_path="violations",
    )
    assert stored["found"] is True
    assert stored["total_count"] == 6

    full_call = asyncio.run(
        mcp_server.call_tool(
            "audit_dfm",
            {"object_names": ["Body", "Rib"], "process": "fdm", "compact": False},
        )
    )
    assert full_call.is_error is False
    full_res = full_call.structured_content
    assert full_res["compact"] is False
    assert len(full_res["violations"]) == 6
    assert full_res["violations"][0]["sub_elements"] == ["Face1"]


def test_call_tool_minifies_small_read_only_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = _make_compact_faces_payload(3)
    assert len(json.dumps(payload, indent=2).encode("utf-8")) < 8500
    monkeypatch.setattr(
        "walter_mcp.server.client.call",
        lambda *_args, **_kwargs: payload,
    )
    monkeypatch.delenv("WALTER_MAX_INLINE_BYTES", raising=False)

    result = asyncio.run(
        mcp_server.call_tool(
            "query_sub_elements",
            {"object_name": "Body005", "sub_element_types": ["face"], "compact": True},
        )
    )

    assert result.is_error is False
    raw = result.content[0].text
    assert "\n  " not in raw
    assert json.loads(raw)["sub_elements"][0]["sub_element"] == "Face1"


def test_query_document_batch_schema_and_inline_results_trimming(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[tuple[str, dict[str, Any]]] = []
    temp_audit = McpAuditLog(tmp_path / "audit.jsonl")
    oversized_batch = {
        "schema_version": 1,
        "batch": True,
        "untrusted_model_metadata": True,
        "query_count": 10,
        "results": [
            {
                "schema_version": 1,
                "document": {
                    "Name": f"Doc{i}",
                    "Label": f"Doc{i}",
                    "FileName": "",
                    "saved": True,
                    "state_revision": 1,
                },
                "untrusted_model_metadata": True,
                "objects": [
                    {
                        "Name": f"Obj{i}_{j}",
                        "TypeId": "PartDesign::Pad",
                        "untrusted_model_metadata": True,
                        "shape": {"volume": 100.0 + j, "face_count": 6},
                    }
                    for j in range(15)
                ],
            }
            for i in range(10)
        ],
    }

    def fake_call(method: str, params: dict[str, Any], **_kwargs: Any) -> dict[str, Any]:
        captured.append((method, params))
        temp_audit.store_result(method=method, bridge_request_id=202, result=oversized_batch)
        return oversized_batch

    monkeypatch.setattr("walter_mcp.server.audit_log", temp_audit)
    monkeypatch.setattr("walter_mcp.server.client.call", fake_call)
    monkeypatch.delenv("WALTER_MAX_INLINE_BYTES", raising=False)

    result = asyncio.run(
        mcp_server.call_tool(
            "query_document",
            {
                "queries": [
                    {
                        "doc_name": "EndCap",
                        "fields": ["identity", "expressions"],
                        "only_with_expressions": True,
                    },
                    {"doc_name": "ControlCap", "fields": ["identity", "sketch_dimensions"]},
                ]
            },
        )
    )

    assert result.is_error is False
    assert captured[0][0] == "query_document"
    assert "only_with_expressions" not in captured[0][1]
    assert "offset" not in captured[0][1]
    assert len(captured[0][1]["queries"]) == 2
    raw = result.content[0].text
    assert len(raw.encode("utf-8")) <= 8500
    parsed = json.loads(raw)
    assert parsed["truncated_for_inline"] is True
    assert 0 < parsed["inline_returned_count"] < 10
    assert "result_id" in parsed


def test_bridge_hello_response_partial_documents_default_and_explicit() -> None:
    from walter_mcp.schemas import BridgeHelloResponse

    base = {
        "protocol_version": "2",
        "bridge_version": "0.4.0",
        "freecad_version": ["26", "3"],
        "process_id": 1234,
        "supported_methods": [],
        "active_documents": ["Asm", "ControlCap1"],
        "active_document": "Asm",
        "state_revision": 0,
    }
    defaulted = BridgeHelloResponse.model_validate(base)
    assert defaulted.partial_documents == []

    with_partial = BridgeHelloResponse.model_validate(
        {**base, "partial_documents": ["ControlCap1"]}
    )
    assert with_partial.partial_documents == ["ControlCap1"]


