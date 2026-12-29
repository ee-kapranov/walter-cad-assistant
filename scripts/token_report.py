"""Summarize token usage across recent Antigravity session transcripts."""

from __future__ import annotations

import argparse
import csv
import json
import statistics
from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

DEFAULT_BRAIN_DIR = Path.home() / ".gemini" / "antigravity" / "brain"
DEFAULT_CLI_BRAIN_DIR = Path.home() / ".gemini" / "antigravity-cli" / "brain"
DEFAULT_BRAIN_DIRS: tuple[Path, ...] = (DEFAULT_BRAIN_DIR, DEFAULT_CLI_BRAIN_DIR)
DEFAULT_OUT_DIR = Path("output/token_report")
TRANSCRIPT_REL = Path(".system_generated") / "logs" / "transcript_full.jsonl"
TRANSCRIPT_REL_CANDIDATES: tuple[Path, ...] = (
    TRANSCRIPT_REL,
    Path(".system_generated") / "logs" / "transcript.jsonl",
)


def _resolve_transcript(run_dir: Path) -> Path | None:
    """Return the first existing transcript log under `run_dir`."""
    for rel in TRANSCRIPT_REL_CANDIDATES:
        candidate = run_dir / rel
        if candidate.is_file():
            return candidate
    return None


def _unwrap_arg_str(raw: Any) -> str:
    """Unwrap JSON-quoted string args emitted in compact transcripts."""
    text = str(raw or "")
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        try:
            unwrapped = json.loads(text)
        except json.JSONDecodeError:
            return text
        if isinstance(unwrapped, str):
            return unwrapped
    return text


def _parse_timestamp(raw: str) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _analyze_transcript(
    run_id: str,
    transcript_path: Path,
    cutoff: datetime | None,
    project: str | None,
    *,
    source: str = "",
) -> tuple[dict[str, Any], dict[str, list[int]], Counter[str], Counter[str]] | None:
    first = ""
    last = ""
    kind = ""
    model = ""
    turns = 0
    inp = 0
    cache = 0
    out = 0
    peak_ctx = 0
    tool_result_tokens = 0
    project_matched = project is None

    pending: list[tuple[str, dict[str, Any]]] = []
    tools: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    file_reads: Counter[str] = Counter()
    file_tokens: Counter[str] = Counter()

    try:
        lines = transcript_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None

    for line in lines:
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(entry, dict):
            continue

        ts = str(entry.get("created_at") or "")
        if not first:
            first = ts
            kind = "subagent" if entry.get("source") == "SYSTEM" else "user"
        if ts:
            last = ts

        entry_type = entry.get("type")
        if entry_type == "PLANNER_RESPONSE":
            turns += 1
            if entry.get("model"):
                model = str(entry["model"])
            i = int(entry.get("input_tokens") or 0)
            c = int(entry.get("cache_read_tokens") or 0)
            o = int(entry.get("output_tokens") or 0)
            inp += i
            cache += c
            out += o
            peak_ctx = max(peak_ctx, i + c)

            raw_calls = entry.get("tool_calls") or []
            pending = []
            for call in raw_calls:
                if not isinstance(call, dict):
                    continue
                name = str(call.get("name") or "other")
                args = call.get("args") if isinstance(call.get("args"), dict) else {}
                pending.append((name, args))
                tools[name][0] += 1
                if (
                    not project_matched
                    and project is not None
                    and project in json.dumps(args, ensure_ascii=False)
                ):
                    project_matched = True
        elif entry_type == "GENERIC":
            content = str(entry.get("content") or "")
            est_tokens = len(content) // 4
            tool_result_tokens += est_tokens
            if pending:
                tool_name, tool_args = pending.pop(0)
            else:
                tool_name, tool_args = "other", {}
            tools[tool_name][1] += est_tokens
            if tool_name == "read_file":
                path_arg = _unwrap_arg_str(tool_args.get("Path"))
                if path_arg:
                    file_reads[path_arg] += 1
                    file_tokens[path_arg] += est_tokens

    first_dt = _parse_timestamp(first)
    if first_dt is None or (cutoff is not None and first_dt < cutoff) or not project_matched:
        return None

    run_row: dict[str, Any] = {
        "run": run_id,
        "source": source,
        "lines": len(lines),
        "first": first,
        "last": last,
        "kind": kind,
        "model": model,
        "turns": turns,
        "input": inp,
        "cache_read": cache,
        "output": out,
        "peak_ctx": peak_ctx,
        "tool_result_tokens": tool_result_tokens,
    }
    return run_row, tools, file_reads, file_tokens


def build_report(
    brain_dir: Path | Sequence[Path] | None = None,
    days: int = 7,
    project: str | None = None,
    now: datetime | None = None,
    run_id: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, list[int]], Counter[str], Counter[str]]:
    """Collect runs, tool stats, and file-read stats from one or more brain directories."""
    ref_now = now.astimezone(timezone.utc) if now is not None else datetime.now(timezone.utc)
    cutoff = None if run_id else (ref_now - timedelta(days=days))

    if brain_dir is None:
        brain_dirs: tuple[Path, ...] = DEFAULT_BRAIN_DIRS
    elif isinstance(brain_dir, Path):
        brain_dirs = (brain_dir,)
    else:
        brain_dirs = tuple(brain_dir)

    runs: list[dict[str, Any]] = []
    tools_total: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    file_reads_total: Counter[str] = Counter()
    file_tokens_total: Counter[str] = Counter()
    seen_runs: set[str] = set()
    seen_paths: set[Path] = set()

    for bdir in brain_dirs:
        if not bdir.is_dir():
            continue
        source = bdir.parent.name if bdir.parent.name else bdir.name
        if run_id:
            target = bdir / run_id
            candidates = [target] if target.is_dir() else []
        else:
            candidates = sorted(bdir.iterdir())
        for child in candidates:
            if not child.is_dir():
                continue
            transcript = _resolve_transcript(child)
            if transcript is None:
                continue
            resolved_transcript = transcript.resolve()
            if child.name in seen_runs or resolved_transcript in seen_paths:
                continue
            parsed = _analyze_transcript(
                child.name,
                transcript,
                cutoff,
                project,
                source=source,
            )
            if parsed is None:
                continue
            seen_runs.add(child.name)
            seen_paths.add(resolved_transcript)
            run_row, tools, file_reads, file_tokens = parsed
            runs.append(run_row)
            for tool_name, (calls, tokens) in tools.items():
                tools_total[tool_name][0] += calls
                tools_total[tool_name][1] += tokens
            file_reads_total.update(file_reads)
            file_tokens_total.update(file_tokens)

    runs.sort(key=lambda r: r["first"])
    return runs, tools_total, file_reads_total, file_tokens_total


def write_report(
    out_dir: Path,
    runs: list[dict[str, Any]],
    tools_total: dict[str, list[int]],
    file_reads_total: Counter[str],
    file_tokens_total: Counter[str],
) -> None:
    """Write `runs.csv`, `tools.csv`, and `files.csv` to `out_dir`."""
    out_dir.mkdir(parents=True, exist_ok=True)

    run_fields = [
        "run",
        "source",
        "lines",
        "first",
        "last",
        "kind",
        "model",
        "turns",
        "input",
        "cache_read",
        "output",
        "peak_ctx",
        "tool_result_tokens",
    ]
    with (out_dir / "runs.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=run_fields)
        writer.writeheader()
        writer.writerows(runs)

    with (out_dir / "tools.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["tool", "calls", "result_tokens"])
        for tool_name, (calls, tokens) in sorted(
            tools_total.items(), key=lambda item: (-item[1][1], item[0])
        ):
            writer.writerow([tool_name, calls, tokens])

    with (out_dir / "files.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["path", "reads", "tokens"])
        for path, tokens in sorted(
            file_tokens_total.items(), key=lambda item: (-item[1], item[0])
        )[:50]:
            writer.writerow([path, file_reads_total[path], tokens])


def format_kpis(
    runs: list[dict[str, Any]],
    tools_total: dict[str, list[int]],
) -> str:
    """Format concise KPI summary lines."""
    count = len(runs)
    total_turns = sum(int(r["turns"]) for r in runs)
    total_input = sum(int(r["input"]) for r in runs)
    total_cache = sum(int(r["cache_read"]) for r in runs)
    total_output = sum(int(r["output"]) for r in runs)
    median_cache = int(statistics.median(int(r["cache_read"]) for r in runs)) if runs else 0
    max_peak = max((int(r["peak_ctx"]) for r in runs), default=0)
    median_turns = statistics.median(int(r["turns"]) for r in runs) if runs else 0
    read_file_tokens = tools_total.get("read_file", [0, 0])[1]
    read_file_per_run = (read_file_tokens // count) if count else 0

    return "\n".join(
        [
            f"runs: {count}",
            f"total_turns: {total_turns}",
            f"total_input_tokens: {total_input}",
            f"total_cache_read_tokens: {total_cache}",
            f"total_output_tokens: {total_output}",
            f"median_cache_read_per_run: {median_cache}",
            f"max_peak_ctx: {max_peak}",
            f"read_file_tokens_per_run: {read_file_per_run}",
            f"median_turns_per_run: {median_turns}",
        ]
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--brain-dir",
        action="append",
        type=Path,
        default=None,
        help=(
            "Brain directory to scan (repeatable). Defaults to both "
            "~/.gemini/antigravity/brain and ~/.gemini/antigravity-cli/brain."
        ),
    )
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--project", type=str, default=None)
    parser.add_argument(
        "--run-id",
        type=str,
        default=None,
        help="Inspect a single session by run ID (bypasses --days cutoff).",
    )
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    args = parser.parse_args(argv)

    runs, tools_total, file_reads_total, file_tokens_total = build_report(
        brain_dir=args.brain_dir,
        days=args.days,
        project=args.project,
        run_id=args.run_id,
    )
    write_report(args.out_dir, runs, tools_total, file_reads_total, file_tokens_total)
    print(format_kpis(runs, tools_total))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
