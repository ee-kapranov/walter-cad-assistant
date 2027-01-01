from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pytest

from walter_bridge.dispatcher import BridgeDispatcher
from walter_bridge.protocol import PROTOCOL_VERSION
from walter_bridge.server import WalterBridgeServer
from walter_bridge.status import AgentStatus
from walter_mcp.audit import McpAuditLog
from walter_mcp.client import WalterClient, WalterClientError
from walter_mcp.schemas import BridgeHelloResponse


class _FakeDocument:
    def __init__(self, name: str = "PartDoc") -> None:
        self.Name = name
        self.FileName = ""
        self.Partial = False
        self.Objects: list[Any] = []
        self.transactions: list[str] = []

    def openTransaction(self, label: str) -> None:
        self.transactions.append(f"open:{label}")

    def commitTransaction(self) -> None:
        self.transactions.append("commit")

    def abortTransaction(self) -> None:
        self.transactions.append("abort")

    def recompute(self) -> None:
        return None


class _FakeApp:
    def __init__(self) -> None:
        self.ActiveDocument = _FakeDocument()
        self.Documents = {"PartDoc": self.ActiveDocument}
        self._observers: list[Any] = []

    def Version(self) -> list[str]:
        return ["1", "0", "0", "0"]

    def listDocuments(self) -> dict[str, _FakeDocument]:
        return dict(self.Documents)

    def getDocument(self, name: str) -> _FakeDocument:
        return self.Documents[name]

    def addDocumentObserver(self, observer: Any) -> None:
        self._observers.append(observer)

    def removeDocumentObserver(self, observer: Any) -> None:
        if observer in self._observers:
            self._observers.remove(observer)


class _DrainThread:
    def __init__(self, dispatcher: BridgeDispatcher) -> None:
        self.dispatcher = dispatcher
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2.0)

    def _run(self) -> None:
        while not self._stop.is_set():
            self.dispatcher.drain()
            time.sleep(0.005)


def test_bridge_handshake_echoes_and_locks_agent_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _FakeApp()
    dispatcher = BridgeDispatcher(app, status=AgentStatus())

    def fake_execute_write(
        self: BridgeDispatcher,
        method: str,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        return {"ok": True, "method": method, "state_revision": 3}

    monkeypatch.setattr(BridgeDispatcher, "_execute_write", fake_execute_write)
    monkeypatch.setattr(
        dispatcher,
        "start",
        lambda: dispatcher.revisions.attach(app),
    )

    server = WalterBridgeServer(dispatcher, port=0, auth_token="t" * 32)
    server.start()
    drainer = _DrainThread(dispatcher)
    drainer.start()
    try:
        client = WalterClient(
            port=server.bound_port,
            auth_token="t" * 32,
            agent_role="builder",
            agent_name="walter-builder",
        )
        hello = client.call("walter.hello")
        validated = BridgeHelloResponse.model_validate(hello)
        assert validated.protocol_version == PROTOCOL_VERSION
        assert validated.agent_role == "builder"
        assert validated.agent_name == "walter-builder"

        with pytest.raises(WalterClientError) as changed_exc:
            client.call(
                "walter.hello",
                {"agent_name": "walter-qa", "agent_role": "qa_readonly"},
            )
        assert changed_exc.value.error_code == "INVALID_REQUEST"

        with pytest.raises(WalterClientError) as invalid_exc:
            client.call("walter.hello", {"agent_name": "bad name"})
        assert invalid_exc.value.error_code == "INVALID_REQUEST"

        write_result = client.call(
            "create_box",
            {"expected_revision": 0},
        )
        assert write_result["state_revision"] == 3
        tx = dispatcher.recent_transactions[-1]
        assert tx["method"] == "create_box"
        assert tx["status"] == "committed"
        assert tx["agent_name"] == "walter-builder"
        assert tx["agent_role"] == "builder"

        after_write = dispatcher.agent_status.snapshot()
        assert after_write["state"] == "idle"
        assert after_write["agent_name"] is None
        assert after_write["last_agent_name"] == "walter-builder"
        assert after_write["last_agent_role"] == "builder"

        updated_status = client.call(
            "set_agent_status",
            {"state": "auditing", "stage_label": "Manual check"},
        )
        assert updated_status["state"] == "auditing"
        assert updated_status["agent_name"] == "walter-builder"
        assert updated_status["agent_role"] == "builder"

        client.close()
    finally:
        drainer.stop()
        server.stop()


def test_audit_log_records_summarizes_and_filters_agent_identity(
    tmp_path: Path,
) -> None:
    log = McpAuditLog(tmp_path / "mcp-audit.jsonl")
    log.set_agent_identity(agent_role="builder", agent_name="walter-builder")
    log.record(
        "mcp_tool_call",
        status="ok",
        tool_name="add_pad",
        method="tools/call",
        duration_ms=15.2,
    )
    log.set_agent_identity(agent_role="qa_readonly", agent_name="walter-qa")
    log.record(
        "mcp_tool_call",
        status="ok",
        tool_name="audit_geometry",
        method="tools/call",
        duration_ms=8.4,
    )
    log.record(
        "mcp_tool_call",
        status="ok",
        tool_name="audit_dfm",
        method="tools/call",
        duration_ms=11.0,
        agent_name="walter-technologist",
    )

    summary = log.summary()
    assert summary["agent_counts"] == {
        "walter-builder": 1,
        "walter-qa": 1,
        "walter-technologist": 1,
    }

    by_name = log.query(agent_names=["walter-qa"], compact=True)
    assert by_name["total_count"] == 1
    assert by_name["events"][0]["agent_name"] == "walter-qa"
    assert by_name["events"][0]["agent_role"] == "qa_readonly"
    assert by_name["filters"]["agent_names"] == ["walter-qa"]

    by_role = log.query(agent_roles=["qa_readonly"], compact=True)
    assert by_role["total_count"] == 2
    assert {ev["agent_name"] for ev in by_role["events"]} == {
        "walter-qa",
        "walter-technologist",
    }

    with pytest.raises(ValueError, match="agent_names"):
        log.query(agent_names=["dup", "dup"])
