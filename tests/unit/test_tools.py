from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from walter_bridge.protocol import WalterRpcError
from walter_tools.loader import ToolLoader
from walter_tools.sdk import validate_tool_source


def _write_fixture(root: Path, source: str, *, test_status: str = "passing") -> ToolLoader:
    module_dir = root / "tools"
    module_dir.mkdir(parents=True)
    module_name = "walter_tools.tools.test_dynamic_tool"
    (module_dir / "test_dynamic_tool.py").write_text(source, encoding="utf-8")
    registry = {
        "schema_version": 1,
        "tools": [
            {
                "id": "dynamic_tool",
                "version": "1.0.0",
                "category": "inspection",
                "description": "A dynamic test tool",
                "tags": ["test"],
                "min_freecad_version": "1.0",
                "parameters": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["value"],
                    "properties": {
                        "value": {"type": "integer", "minimum": 1},
                    },
                },
                "returns": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["value"],
                    "properties": {
                        "value": {"type": "integer", "minimum": 1},
                    },
                },
                "native_objects_created": [],
                "usage_count": 0,
                "test_status": test_status,
                "module": module_name,
                "entrypoint": "run",
            }
        ],
    }
    (root / "registry.json").write_text(
        json.dumps(registry, indent=2) + "\n",
        encoding="utf-8",
    )
    return ToolLoader(root)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("import os\n", "forbidden_import"),
        ("import subprocess\n", "forbidden_import"),
        ("import walter_tools.loader\n", "forbidden_import"),
        ("eval('1 + 1')\n", "forbidden_call"),
        ("while True:\n    pass\n", "blocking_loop"),
    ],
)
def test_ast_policy_rejects_unsafe_tool_source(source: str, message: str) -> None:
    with pytest.raises(WalterRpcError, match="Reusable tool") as exc_info:
        validate_tool_source(source)

    assert exc_info.value.data["policy"] == message


def test_registry_search_exposes_only_stable_matching_tools(tmp_path: Path) -> None:
    loader = _write_fixture(
        tmp_path,
        "def run(document, params):\n    return {'value': params['value']}\n",
    )
    failing = _write_fixture(
        tmp_path / "failing",
        "def run(document, params):\n    return {'value': params['value']}\n",
        test_status="failing",
    )

    assert loader.search("dynamic")["count"] == 1
    assert loader.search(category="modeling")["count"] == 0
    assert failing.search()["count"] == 0


def test_tool_hot_reloads_and_tracks_successful_usage(tmp_path: Path) -> None:
    loader = _write_fixture(
        tmp_path,
        "def run(document, params):\n    return {'value': params['value']}\n",
    )
    try:
        first, token = loader.run(
            document=object(),
            tool_id="dynamic_tool",
            params={"value": 1},
            freecad_version="1.1.4",
        )
        assert first == {"value": 1}
        assert token.previous_count == 0

        module_path = tmp_path / "tools" / "test_dynamic_tool.py"
        module_path.write_text(
            "def run(document, params):\n    return {'value': params['value'] + 1}\n",
            encoding="utf-8",
        )
        second, second_token = loader.run(
            document=object(),
            tool_id="dynamic_tool",
            params={"value": 1},
            freecad_version="1.1.4",
        )
        assert second == {"value": 2}
        assert second_token.previous_count == 1
        assert loader.search()["tools"][0]["usage_count"] == 2
    finally:
        sys.modules.pop("walter_tools.tools.test_dynamic_tool", None)


def test_tool_usage_rolls_back_and_parameters_are_strict(tmp_path: Path) -> None:
    loader = _write_fixture(
        tmp_path,
        "def run(document, params):\n    raise ValueError('expected')\n",
    )
    with pytest.raises(ValueError, match="expected"):
        loader.run(
            document=object(),
            tool_id="dynamic_tool",
            params={"value": 1},
            freecad_version="1.1.4",
        )
    assert loader.search()["tools"][0]["usage_count"] == 0

    with pytest.raises(WalterRpcError, match="unexpected fields"):
        loader.run(
            document=object(),
            tool_id="dynamic_tool",
            params={"value": 1, "extra": True},
            freecad_version="1.1.4",
        )


def test_tool_entry_rejects_unavailable_freecad_version(
    tmp_path: Path,
) -> None:
    loader = _write_fixture(
        tmp_path,
        "def run(document, params):\n    return {'value': params['value']}\n",
    )
    with pytest.raises(WalterRpcError) as exc_info:
        loader.run(
            document=object(),
            tool_id="dynamic_tool",
            params={"value": 1},
            freecad_version="0.21",
        )

    assert exc_info.value.error_code == "WORKBENCH_UNAVAILABLE"
    assert loader.search()["tools"][0]["usage_count"] == 0


def test_tool_result_must_match_declared_schema(tmp_path: Path) -> None:
    loader = _write_fixture(
        tmp_path,
        "def run(document, params):\n    return {'value': 0}\n",
    )
    with pytest.raises(WalterRpcError, match=r"dynamic_tool\.params\.value"):
        loader.run(
            document=object(),
            tool_id="dynamic_tool",
            params={"value": 1},
            freecad_version="1.1.4",
        )
    assert loader.search()["tools"][0]["usage_count"] == 0
