from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/gen_codemap.py"
SPEC = importlib.util.spec_from_file_location("gen_codemap", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
gen_codemap = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gen_codemap)


def test_render_codemap_contains_server_and_is_deterministic() -> None:
    first = gen_codemap.render_codemap(ROOT)
    second = gen_codemap.render_codemap(ROOT)
    assert "### walter_mcp/server.py" in first
    assert first == second


def test_codemap_is_up_to_date() -> None:
    assert gen_codemap.is_up_to_date(ROOT)


def test_is_up_to_date_detects_stale_and_fresh_output(tmp_path: Path) -> None:
    pkg = tmp_path / "walter_mcp"
    pkg.mkdir()
    (pkg / "sample.py").write_text(
        "class Widget:\n"
        "    def run(self) -> None:\n"
        "        pass\n"
        "    def _hidden(self) -> None:\n"
        "        pass\n"
        "def helper() -> int:\n"
        "    return 1\n",
        encoding="utf-8",
    )
    out = tmp_path / "docs" / "CODEMAP.md"
    assert not gen_codemap.is_up_to_date(tmp_path, out)
    out.parent.mkdir(parents=True)
    out.write_text(gen_codemap.render_codemap(tmp_path), encoding="utf-8")
    assert gen_codemap.is_up_to_date(tmp_path, out)
    content = out.read_text(encoding="utf-8")
    assert "Widget:1(run:2)" in content
    assert "helper:6" in content
    assert "_hidden" not in content
