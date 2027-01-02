"""Unit contract tests for extended add_countersunk_hole_pattern (PR-0.3, ADR-0082)."""

from __future__ import annotations

import asyncio
from typing import Any

from walter_mcp import server as srv
from walter_mcp.tools.modeling import add_countersunk_hole_pattern
from walter_mcp.toolsets import TOOLSETS


class _FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((method, params))
        return {"ok": True, "state_revision": params.get("expected_revision", 0) + 1}


def test_add_countersunk_hole_pattern_schema_and_toolset_budget() -> None:
    tools = {tool.name: tool for tool in asyncio.run(srv.server.list_tools())}
    assert len(tools) == 77
    assert len(TOOLSETS["local"]) == 16
    assert "add_countersunk_hole_pattern" not in TOOLSETS["local"]

    schema = tools["add_countersunk_hole_pattern"].input_schema
    props = schema["properties"]
    required = set(schema.get("required", []))
    assert "hole_depth" not in required
    assert "countersink_depth" not in required
    assert props["hole_cut_type"]["enum"] == ["counterbore", "countersink"]
    assert props["hole_cut_type"]["default"] == "counterbore"
    assert props["countersink_angle_deg"]["default"] == 90.0
    assert props["countersink_angle_deg"]["exclusiveMinimum"] == 0
    assert props["countersink_angle_deg"]["exclusiveMaximum"] == 180
    assert props["through_all"]["default"] is False
    assert props["reversed"]["default"] is False
    assert "countersink_angle_expression" in props


def test_add_countersunk_hole_pattern_default_counterbore_omits_angle(
    monkeypatch: Any,
) -> None:
    fake = _FakeClient()
    monkeypatch.setattr(srv, "client", fake)

    add_countersunk_hole_pattern(
        body_name="Body",
        support_name="TopPlane",
        centers=[[10.0, 10.0]],
        hole_diameter=3.2,
        countersink_diameter=6.4,
        hole_depth=6.0,
        countersink_depth=2.0,
        expected_revision=2,
    )

    assert len(fake.calls) == 1
    method, params = fake.calls[0]
    assert method == "add_countersunk_hole_pattern"
    assert params["hole_cut_type"] == "counterbore"
    assert params["hole_depth"] == 6.0
    assert params["countersink_depth"] == 2.0
    assert "countersink_angle_deg" not in params
    assert "countersink_angle_expression" not in params
    assert "through_all" not in params
    assert "reversed" not in params


def test_add_countersunk_hole_pattern_forwards_countersink_options(
    monkeypatch: Any,
) -> None:
    fake = _FakeClient()
    monkeypatch.setattr(srv, "client", fake)

    add_countersunk_hole_pattern(
        body_name="Body",
        support_name="BottomPlane",
        centers=[[5.0, 5.0], [15.0, 5.0]],
        hole_diameter=4.3,
        countersink_diameter=8.4,
        hole_cut_type="countersink",
        countersink_angle_deg=82.0,
        countersink_angle_expression="Fasteners.CountersinkAngle",
        through_all=True,
        reversed=True,
        object_name="CSHoles",
        expected_revision=4,
    )

    assert len(fake.calls) == 1
    method, params = fake.calls[0]
    assert method == "add_countersunk_hole_pattern"
    assert params["hole_cut_type"] == "countersink"
    assert params["countersink_angle_deg"] == 82.0
    assert params["countersink_angle_expression"] == "Fasteners.CountersinkAngle"
    assert params["through_all"] is True
    assert params["reversed"] is True
    assert "hole_depth" not in params
    assert "countersink_depth" not in params
