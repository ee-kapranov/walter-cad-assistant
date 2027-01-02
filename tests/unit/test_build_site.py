from __future__ import annotations

import ast
import importlib.util
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = ROOT / "docs"
FORBIDDEN_TERMS = ("build123d", "cadquery", "excalidraw")


def _load_build_site() -> Any:
    path = ROOT / "scripts" / "build_site.py"
    spec = importlib.util.spec_from_file_location("walter_build_site", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_site_data_matches_repo_sources() -> None:
    build_site = _load_build_site()
    data = build_site.build_site_data()
    expected_json, expected_js = build_site.render_outputs(data)

    assert build_site.OUTPUT_JSON_PATH.read_text(encoding="utf-8") == expected_json
    assert build_site.OUTPUT_JS_PATH.read_text(encoding="utf-8") == expected_js

    tool_defs = [
        node.name
        for module_path in build_site.iter_mcp_tool_paths()
        for node in ast.parse(module_path.read_text(encoding="utf-8")).body
        if isinstance(node, ast.FunctionDef)
        and any(build_site._is_server_tool_decorator(dec) for dec in node.decorator_list)
    ]
    assert len(data["mcp_tools"]) == len(tool_defs)
    assert {tool["name"] for tool in data["mcp_tools"]} == set(tool_defs)

    registry = json.loads(build_site.REGISTRY_PATH.read_text(encoding="utf-8"))
    assert data["counts"]["reusable_tools"] == len(registry["tools"])
    assert data["counts"]["adrs"] == len(data["adrs"])


def test_site_constraints_and_core_budget() -> None:
    assert not (ROOT / ".github" / "workflows").exists()
    assert (DOCS_DIR / ".nojekyll").is_file()

    core_files = [
        DOCS_DIR / "index.html",
        DOCS_DIR / "assets" / "css" / "styles.css",
        DOCS_DIR / "assets" / "js" / "main.js",
        DOCS_DIR / "assets" / "js" / "site-data.js",
    ]
    total_bytes = 0
    for path in core_files:
        text = path.read_text(encoding="utf-8")
        lowered = text.lower()
        for term in FORBIDDEN_TERMS:
            assert term not in lowered, f"Forbidden term {term!r} found in {path}"
        total_bytes += path.stat().st_size

    assert total_bytes < 128 * 1024, f"Core site bundle exceeded 128 KB: {total_bytes} bytes"
