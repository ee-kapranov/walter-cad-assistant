"""Unit contract tests for extended add_pattern (PR-0.2, ADR-0082)."""

from __future__ import annotations

import asyncio
from typing import Any

from walter_mcp import server as srv
from walter_mcp.tools.modeling import SecondaryPatternSpec, add_pattern
from walter_mcp.toolsets import TOOLSETS


class _FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((method, params))
        return {"ok": True, "state_revision": params.get("expected_revision", 0) + 1}


def test_add_pattern_schema_and_toolset_budget() -> None:
    tools = {tool.name: tool for tool in asyncio.run(srv.server.list_tools())}
    assert len(tools) == 76
    assert len(TOOLSETS["local"]) == 16
    assert "add_pattern" not in TOOLSETS["local"]

    schema = tools["add_pattern"].input_schema
    props = schema["properties"]
    assert props["pattern_type"]["enum"] == ["linear", "polar", "mirrored"]
    assert props["occurrences"]["minimum"] == 2
    assert "original_name" in props
    assert "original_names" in props
    assert "mirror_plane_name" in props
    assert "reversed" in props
    assert "occurrences_expression" in props
    assert "secondary_pattern" in props
    assert "original_name" not in schema.get("required", [])


def test_add_pattern_forwards_mirror_and_multi_originals(monkeypatch: Any) -> None:
    fake = _FakeClient()
    monkeypatch.setattr(srv, "client", fake)

    add_pattern(
        body_name="Body",
        original_names=["BossPad", "BossPocket"],
        pattern_type="mirrored",
        mirror_plane_name="YZ_Plane",
        object_name="MirroredBoss",
        expected_revision=3,
    )

    assert len(fake.calls) == 1
    method, params = fake.calls[0]
    assert method == "add_pattern"
    assert params["original_names"] == ["BossPad", "BossPocket"]
    assert "original_name" not in params
    assert params["pattern_type"] == "mirrored"
    assert params["mirror_plane_name"] == "YZ_Plane"
    assert "reversed" not in params
    assert "secondary_pattern" not in params


def test_add_pattern_forwards_reversed_expression_and_secondary_pattern(
    monkeypatch: Any,
) -> None:
    fake = _FakeClient()
    monkeypatch.setattr(srv, "client", fake)

    add_pattern(
        body_name="Body",
        original_name="HolePocket",
        pattern_type="linear",
        axis_name="X_Axis",
        occurrences=3,
        occurrences_expression="Params.CountX",
        length=40.0,
        reversed=True,
        secondary_pattern=SecondaryPatternSpec(
            pattern_type="mirrored",
            mirror_plane_name="MidPlane",
        ),
        object_name="HoleGrid",
        expected_revision=5,
    )

    assert len(fake.calls) == 1
    method, params = fake.calls[0]
    assert method == "add_pattern"
    assert params["original_name"] == "HolePocket"
    assert params["occurrences_expression"] == "Params.CountX"
    assert params["reversed"] is True
    assert params["secondary_pattern"] == {
        "pattern_type": "mirrored",
        "mirror_plane_name": "MidPlane",
    }
