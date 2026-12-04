from __future__ import annotations

import hashlib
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


def test_promotion_candidate_is_validated_and_remains_unstable(tmp_path: Path) -> None:
    loader = _write_fixture(
        tmp_path,
        "def run(document, params):\n    return {'value': params['value']}\n",
    )
    entry = json.loads((tmp_path / "registry.json").read_text(encoding="utf-8"))["tools"][0]
    entry.update(
        {
            "id": "promoted_tool",
            "test_status": "passing",
            "usage_count": 9,
            "module": "walter_tools.tools.inspection.promoted_tool",
        }
    )

    result = loader.register_candidate(
        entry,
        "def run(document, params):\n    return {'value': params['value']}\n",
    )

    assert result["stable"] is False
    assert result["test_status"] == "untested"
    assert loader.search("promoted_tool")["count"] == 0
    registered = json.loads((tmp_path / "registry.json").read_text(encoding="utf-8"))["tools"]
    assert registered[-1]["test_status"] == "untested"
    assert registered[-1]["usage_count"] == 0
    assert Path(result["source_path"]).is_file()


def test_promotion_rejects_duplicates_and_policy_violations_without_mutation(
    tmp_path: Path,
) -> None:
    loader = _write_fixture(
        tmp_path,
        "def run(document, params):\n    return {'value': params['value']}\n",
    )
    entry = json.loads((tmp_path / "registry.json").read_text(encoding="utf-8"))["tools"][0]
    before = (tmp_path / "registry.json").read_text(encoding="utf-8")

    with pytest.raises(WalterRpcError, match="already exists"):
        loader.register_candidate(
            entry,
            "def run(document, params):\n    return {'value': params['value']}\n",
        )
    assert (tmp_path / "registry.json").read_text(encoding="utf-8") == before

    entry["id"] = "unsafe_candidate"
    entry["module"] = "walter_tools.tools.inspection.unsafe_candidate"
    with pytest.raises(WalterRpcError) as exc_info:
        loader.register_candidate(entry, "eval('1 + 1')\n")
    assert exc_info.value.data["policy"] == "forbidden_call"
    assert not (tmp_path / "tools" / "inspection" / "unsafe_candidate.py").exists()


def test_promoted_tool_is_discovered_and_reused_by_a_new_loader(tmp_path: Path) -> None:
    session_one = _write_fixture(
        tmp_path,
        "def run(document, params):\n    return {'value': params['value']}\n",
    )
    entry = json.loads((tmp_path / "registry.json").read_text(encoding="utf-8"))["tools"][0]
    entry.update(
        {
            "id": "snap_fit_clip",
            "module": "walter_tools.tools.modeling.snap_fit_clip",
            "description": "Create a native parametric snap-fit clip.",
            "tags": ["snap", "clip", "enclosure"],
            "category": "modeling",
        }
    )
    source = "def run(document, params):\n    return {'value': params['value']}\n"
    registered = session_one.register_candidate(entry, source)
    test_path = tmp_path / "tests" / "test_snap_fit_clip.py"
    test_path.parent.mkdir()
    test_path.write_text("def test_snap_fit_clip():\n    assert True\n", encoding="utf-8")
    evidence = {
        "tool_id": "snap_fit_clip",
        "passed": True,
        "test_path": str(test_path),
        "source_sha256": hashlib.sha256(
            Path(registered["source_path"]).read_bytes()
        ).hexdigest(),
    }

    session_one.promote_candidate("snap_fit_clip", evidence)
    session_two = ToolLoader(tmp_path)
    assert session_two.search("snap")["tools"][0]["id"] == "snap_fit_clip"
    result, token = session_two.run(
        document=object(),
        tool_id="snap_fit_clip",
        params={"value": 3},
        freecad_version="1.1.4",
    )

    assert result == {"value": 3}
    assert token.previous_count == 0
