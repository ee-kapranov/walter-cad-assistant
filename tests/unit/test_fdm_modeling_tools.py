from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from walter_bridge.protocol import WalterRpcError
from walter_tools.loader import ToolLoader
from walter_tools.sdk import validate_params, validate_tool_source

_ROOT = Path(__file__).resolve().parents[2]
_TOOLS_DIR = _ROOT / "walter_tools"
_BOSS_PATH = _TOOLS_DIR / "tools" / "modeling" / "fdm_insert_boss.py"
_NUT_PATH = _TOOLS_DIR / "tools" / "modeling" / "captive_nut_pocket.py"


@pytest.mark.parametrize("tool_path", [_BOSS_PATH, _NUT_PATH])
def test_fdm_modeling_tools_pass_ast_gate(tool_path: Path) -> None:
    source = tool_path.read_text(encoding="utf-8")
    validate_tool_source(source, filename=str(tool_path))


def test_registry_entries_and_sha256_match_disk() -> None:
    registry = json.loads((_TOOLS_DIR / "registry.json").read_text(encoding="utf-8"))
    by_id = {entry["id"]: entry for entry in registry["tools"]}

    for tool_id, path in (
        ("fdm_insert_boss", _BOSS_PATH),
        ("captive_nut_pocket", _NUT_PATH),
    ):
        assert tool_id in by_id
        entry = by_id[tool_id]
        expected_sha = hashlib.sha256(path.read_bytes()).hexdigest()
        assert entry["source_sha256"] == expected_sha
        assert entry["test_status"] == "passing"
        assert entry["category"] == "modeling"


@pytest.mark.parametrize(
    ("query", "expected_id"),
    [
        ("heat-set", "fdm_insert_boss"),
        ("ruthex", "fdm_insert_boss"),
        ("press-fit", "fdm_insert_boss"),
        ("captive", "captive_nut_pocket"),
        ("din934", "captive_nut_pocket"),
        ("din562", "captive_nut_pocket"),
        ("sacrificial-bridge", "captive_nut_pocket"),
    ],
)
def test_search_reusable_tools_finds_fdm_modeling_tools(
    query: str,
    expected_id: str,
) -> None:
    loader = ToolLoader(_TOOLS_DIR)
    matches = loader.search(query)["tools"]
    assert any(item["id"] == expected_id for item in matches)


def test_fdm_insert_boss_schema_validation() -> None:
    registry = json.loads((_TOOLS_DIR / "registry.json").read_text(encoding="utf-8"))
    schema = next(
        entry["parameters"]
        for entry in registry["tools"]
        if entry["id"] == "fdm_insert_boss"
    )

    validate_params(
        {
            "body_name": "Body",
            "centers": [[10, 15], [30, 15]],
            "thread_size": "M3",
            "insert_standard": "ruthex",
            "boss_height_mm": 8.0,
            "min_wall_mm": 1.6,
        },
        schema,
        tool_id="fdm_insert_boss",
    )

    for bad_params in (
        {
            "body_name": "Body",
            "centers": [[10, 15]],
            "thread_size": "M12",
            "boss_height_mm": 8.0,
        },
        {
            "body_name": "Body",
            "centers": [[10, 15]],
            "thread_size": "M3",
            "insert_standard": "unknown",
            "boss_height_mm": 8.0,
        },
        {
            "body_name": "Body",
            "centers": [],
            "thread_size": "M3",
            "boss_height_mm": 8.0,
        },
        {
            "body_name": "Body",
            "centers": [[10, 15]],
            "thread_size": "M3",
            "boss_height_mm": -1.0,
        },
    ):
        with pytest.raises(WalterRpcError) as exc_info:
            validate_params(bad_params, schema, tool_id="fdm_insert_boss")
        assert exc_info.value.error_code == "INVALID_REQUEST"


def test_captive_nut_pocket_schema_validation() -> None:
    registry = json.loads((_TOOLS_DIR / "registry.json").read_text(encoding="utf-8"))
    schema = next(
        entry["parameters"]
        for entry in registry["tools"]
        if entry["id"] == "captive_nut_pocket"
    )

    validate_params(
        {
            "body_name": "Body",
            "center": [20, 15],
            "thread_size": "M3",
            "nut_type": "hex_din934",
            "xy_clearance_mm": 0.2,
            "sacrificial_bridge_mm": 0.2,
        },
        schema,
        tool_id="captive_nut_pocket",
    )

    for bad_params in (
        {
            "body_name": "Body",
            "center": [20, 15],
            "thread_size": "M10",
        },
        {
            "body_name": "Body",
            "center": [20, 15],
            "thread_size": "M3",
            "nut_type": "wing_nut",
        },
        {
            "body_name": "Body",
            "center": [20, 15],
            "thread_size": "M3",
            "xy_clearance_mm": -0.1,
        },
        {
            "body_name": "Body",
            "center": [20],
            "thread_size": "M3",
        },
    ):
        with pytest.raises(WalterRpcError) as exc_info:
            validate_params(bad_params, schema, tool_id="captive_nut_pocket")
        assert exc_info.value.error_code == "INVALID_REQUEST"
