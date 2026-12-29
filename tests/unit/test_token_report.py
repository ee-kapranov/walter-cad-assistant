from __future__ import annotations

import csv
import importlib.util
import json
from datetime import datetime, timedelta, timezone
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


def test_token_report_scans_multiple_brain_dirs_and_deduplicates(tmp_path: Path) -> None:
    now = datetime.now(timezone.utc)
    ts1 = (now - timedelta(hours=2)).isoformat().replace("+00:00", "Z")
    ts2 = (now - timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    ide_brain = tmp_path / "antigravity" / "brain"
    cli_brain = tmp_path / "antigravity-cli" / "brain"

    def _entry(ts: str, inp: int) -> list[dict[str, object]]:
        return [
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
                "input_tokens": inp,
                "cache_read_tokens": 0,
                "output_tokens": 10,
                "tool_calls": [],
            },
        ]

    _write_jsonl(
        ide_brain / "run-ide" / ".system_generated" / "logs" / "transcript_full.jsonl",
        _entry(ts1, 100),
    )
    _write_jsonl(
        cli_brain / "run-ide" / ".system_generated" / "logs" / "transcript_full.jsonl",
        _entry(ts1, 999),
    )
    _write_jsonl(
        cli_brain / "run-cli" / ".system_generated" / "logs" / "transcript_full.jsonl",
        _entry(ts2, 200),
    )

    runs, tools, file_reads, file_tokens = token_report.build_report(
        brain_dir=[ide_brain, cli_brain],
        days=7,
        now=now,
    )
    assert len(runs) == 2
    by_id = {r["run"]: r for r in runs}
    assert by_id["run-ide"]["source"] == "antigravity"
    assert by_id["run-ide"]["input"] == 100
    assert by_id["run-cli"]["source"] == "antigravity-cli"
    assert by_id["run-cli"]["input"] == 200

    out_dir = tmp_path / "out"
    token_report.write_report(out_dir, runs, tools, file_reads, file_tokens)
    with (out_dir / "runs.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert [r["run"] for r in rows] == ["run-ide", "run-cli"]
    assert [r["source"] for r in rows] == ["antigravity", "antigravity-cli"]
    assert [r["lines"] for r in rows] == ["2", "2"]


def test_token_report_falls_back_to_compact_transcript_and_unwraps_quoted_paths(
    tmp_path: Path,
) -> None:
    now = datetime.now(timezone.utc)
    ts = now.isoformat().replace("+00:00", "Z")
    cli_brain = tmp_path / "antigravity-cli" / "brain"
    transcript = cli_brain / "compact-001" / ".system_generated" / "logs" / "transcript.jsonl"
    _write_jsonl(
        transcript,
        [
            {
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "created_at": ts,
                "content": "inspect",
            },
            {
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "created_at": ts,
                "model": "test-model",
                "input_tokens": 50,
                "cache_read_tokens": 100,
                "output_tokens": 20,
                "tool_calls": [
                    {"name": "read_file", "args": {"Path": '"/repo/walter_mcp/cli.py"'}},
                ],
            },
            {
                "source": "MODEL",
                "type": "GENERIC",
                "created_at": ts,
                "content": "x" * 400,
            },
        ],
    )

    runs, tools, file_reads, file_tokens = token_report.build_report(
        brain_dir=cli_brain,
        days=7,
        now=now,
    )
    assert len(runs) == 1
    assert runs[0]["turns"] == 1
    assert runs[0]["lines"] == 3
    assert runs[0]["tool_result_tokens"] == 100

    out_dir = tmp_path / "out"
    token_report.write_report(out_dir, runs, tools, file_reads, file_tokens)
    with (out_dir / "files.csv").open(encoding="utf-8") as fh:
        file_rows = list(csv.DictReader(fh))
    assert file_rows == [
        {"path": "/repo/walter_mcp/cli.py", "reads": "1", "tokens": "100"}
    ]


def test_token_report_run_id_lookup_bypasses_days_cutoff(tmp_path: Path) -> None:
    now = datetime.now(timezone.utc)
    old_ts = (now - timedelta(days=30)).isoformat().replace("+00:00", "Z")
    cli_brain = tmp_path / "antigravity-cli" / "brain"
    _write_jsonl(
        cli_brain / "old-run" / ".system_generated" / "logs" / "transcript.jsonl",
        [
            {
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "created_at": old_ts,
                "content": "old",
            },
            {
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "created_at": old_ts,
                "model": "test-model",
                "input_tokens": 12,
                "cache_read_tokens": 34,
                "output_tokens": 5,
                "tool_calls": [],
            },
        ],
    )

    excluded, _, _, _ = token_report.build_report(
        brain_dir=cli_brain,
        days=7,
        now=now,
    )
    assert excluded == []

    found, _, _, _ = token_report.build_report(
        brain_dir=cli_brain,
        days=7,
        now=now,
        run_id="old-run",
    )
    assert len(found) == 1
    assert found[0]["run"] == "old-run"
    assert found[0]["source"] == "antigravity-cli"
    assert found[0]["lines"] == 2

    out_dir = tmp_path / "cli_out"
    rc = token_report.main(
        [
            "--brain-dir",
            str(cli_brain),
            "--run-id",
            "old-run",
            "--days",
            "7",
            "--out-dir",
            str(out_dir),
        ]
    )
    assert rc == 0
    with (out_dir / "runs.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 1
    assert rows[0]["run"] == "old-run"
    assert rows[0]["source"] == "antigravity-cli"
    assert rows[0]["lines"] == "2"
