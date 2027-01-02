"""Pure-Python tests for the local CAD benchmark harness and toolset budgets."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/run_cad_evals.py"
SPEC = importlib.util.spec_from_file_location("run_cad_evals", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
run_cad_evals = importlib.util.module_from_spec(SPEC)
sys.modules["run_cad_evals"] = run_cad_evals
SPEC.loader.exec_module(run_cad_evals)

from walter_mcp.toolsets import LOCAL  # noqa: E402

aggregate_eval_results = run_cad_evals.aggregate_eval_results
collect_token_report_kpis = run_cad_evals.collect_token_report_kpis
load_benchmark_catalog = run_cad_evals.load_benchmark_catalog
measure_toolset_budgets = run_cad_evals.measure_toolset_budgets
render_markdown_report = run_cad_evals.render_markdown_report
write_eval_reports = run_cad_evals.write_eval_reports

EXPECTED_CASE_IDS = [f"BM-{i:02d}" for i in range(1, 9)]


def test_cases_catalog_structure() -> None:
    catalog = load_benchmark_catalog()
    assert catalog["schema_version"] == 1
    limits = catalog["budget_limits"]
    assert limits["local_max_tools"] == 16
    assert limits["local_max_avg_schema_bytes"] > 0
    assert limits["max_python_escape_ratio"] == 0.05
    assert limits["max_interference_mm3"] == 0.05
    assert limits["max_round_trip_delta_mm"] == 0.01

    ids = [case["id"] for case in catalog["cases"]]
    assert ids == EXPECTED_CASE_IDS
    assert len(set(ids)) == 8
    for case in catalog["cases"]:
        assert case.get("title")
        assert case.get("category")
        assert case.get("tests")
        assert isinstance(case.get("acceptance"), dict)


def test_local_toolset_budget_regression() -> None:
    catalog = load_benchmark_catalog()
    assert len(LOCAL) <= 16
    assert len(LOCAL) == 16

    budgets = measure_toolset_budgets(
        ["default", "local"],
        budget_limits=catalog["budget_limits"],
    )
    checks = budgets["budget_checks"]
    assert checks["local_count_ok"] is True
    assert checks["local_avg_schema_ok"] is True

    default_prof = budgets["profiles"]["default"]
    local_prof = budgets["profiles"]["local"]
    assert local_prof["tool_count"] <= 16
    assert local_prof["total_schema_bytes"] < default_prof["total_schema_bytes"]


def test_aggregate_render_and_write_reports(tmp_path: Path) -> None:
    budgets = {
        "profiles": {
            "default": {
                "tool_count": 68,
                "total_schema_bytes": 70000,
                "avg_schema_bytes": 1029.4,
                "max_schema_bytes": 10000,
            },
            "local": {
                "tool_count": 16,
                "total_schema_bytes": 25000,
                "avg_schema_bytes": 1562.5,
                "max_schema_bytes": 10000,
            },
        },
        "budget_checks": {
            "local_tool_count": 16,
            "local_max_tools": 16,
            "local_count_ok": True,
            "local_avg_schema_bytes": 1562.5,
            "local_max_avg_schema_bytes": 1900.0,
            "local_avg_schema_ok": True,
        },
    }
    cases = [
        {
            "id": "BM-01",
            "passed": True,
            "duration_ms": 120.5,
            "metrics": {"bop_errors": 0},
            "efficiency": {
                "tool_calls": 10,
                "reusable_tool_count": 1,
                "python_escape_count": 0,
            },
        },
        {
            "id": "BM-02",
            "passed": False,
            "duration_ms": 50.0,
            "error": "AssertionError: sample failure",
            "metrics": {},
            "efficiency": {
                "tool_calls": 5,
                "reusable_tool_count": 0,
                "python_escape_count": 0,
            },
        },
    ]
    report = aggregate_eval_results(
        cases,
        budgets=budgets,
        token_report={"available": False, "kpis": {}},
        freecad_version="26.3.0",
    )
    assert report["summary"]["total_cases"] == 2
    assert report["summary"]["passed_cases"] == 1
    assert report["summary"]["failed_cases"] == 1
    assert report["summary"]["all_passed"] is False
    assert report["summary"]["python_escape_ratio"] == 0.0

    md = render_markdown_report(report)
    assert "| BM-01 | PASS |" in md
    assert "| BM-02 | FAIL |" in md
    assert "`local`" in md

    json_path, md_path = write_eval_reports(report, tmp_path)
    assert json_path.is_file()
    assert md_path.is_file()
    parsed = json.loads(json_path.read_text(encoding="utf-8"))
    assert parsed["summary"]["passed_cases"] == 1


def test_collect_token_report_kpis_empty_dir(tmp_path: Path) -> None:
    res = collect_token_report_kpis(days=7, brain_dir=[tmp_path])
    assert res["available"] is False
    assert isinstance(res["kpis"], dict)
