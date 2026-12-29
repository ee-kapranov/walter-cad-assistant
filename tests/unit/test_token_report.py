from __future__ import annotations

import csv
import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/token_report.py"
SPEC = importlib.util.spec_from_file_location("token_report", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
token_report = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(token_report)


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def test_token_report_totals_and_tool_attribution(tmp_path: Path) -> None:
    now = datetime.now(timezone.utc)
    ts = now.isoformat().replace("+00:00", "Z")
    brain = tmp_path / "brain"
    transcript = (
        brain / "run-001" / ".system_generated" / "logs" / "transcript_full.jsonl"
    )
    _write_jsonl(
        transcript,
        [
            {
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "created_at": ts,
                "content": "hi",
            },
            {
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "created_at": ts,
                "model": "test-model",
                "input_tokens": 100,
                "cache_read_tokens": 500,
                "output_tokens": 50,
                "tool_calls": [
                    {"name": "read_file", "args": {"Path": "/repo/walter_mcp/server.py"}},
                    {"name": "run_command", "args": {"CommandLine": "pytest -q"}},
                ],
            },
            {
                "source": "MODEL",
                "type": "GENERIC",
                "created_at": ts,
                "content": "a" * 400,
            },
            {
                "source": "MODEL",
                "type": "GENERIC",
                "created_at": ts,
                "content": "b" * 200,
            },
            {
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "created_at": ts,
                "model": "test-model",
                "input_tokens": 200,
                "cache_read_tokens": 700,
                "output_tokens": 30,
                "tool_calls": [],
            },
        ],
    )

    out_dir = tmp_path / "out"
    runs, tools, file_reads, file_tokens = token_report.build_report(
        brain_dir=brain,
        days=7,
        project="walter_mcp",
        now=now,
    )
    token_report.write_report(out_dir, runs, tools, file_reads, file_tokens)

    with (out_dir / "runs.csv").open(encoding="utf-8") as fh:
        run_rows = list(csv.DictReader(fh))
    assert len(run_rows) == 1
    assert run_rows[0]["run"] == "run-001"
    assert run_rows[0]["kind"] == "user"
    assert run_rows[0]["turns"] == "2"
    assert run_rows[0]["input"] == "300"
    assert run_rows[0]["cache_read"] == "1200"
    assert run_rows[0]["output"] == "80"
    assert run_rows[0]["peak_ctx"] == "900"
    assert run_rows[0]["tool_result_tokens"] == "150"

    with (out_dir / "tools.csv").open(encoding="utf-8") as fh:
        tool_rows = {row["tool"]: row for row in csv.DictReader(fh)}
    assert tool_rows["read_file"]["calls"] == "1"
    assert tool_rows["read_file"]["result_tokens"] == "100"
    assert tool_rows["run_command"]["calls"] == "1"
    assert tool_rows["run_command"]["result_tokens"] == "50"

    with (out_dir / "files.csv").open(encoding="utf-8") as fh:
        file_rows = list(csv.DictReader(fh))
    assert file_rows == [
        {"path": "/repo/walter_mcp/server.py", "reads": "1", "tokens": "100"}
    ]
