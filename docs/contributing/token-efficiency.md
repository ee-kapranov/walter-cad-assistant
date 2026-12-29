# Token Efficiency Guide

Keep total token cost low for the same engineering output. In agent sessions, repeated context (cache reads) dominates spend, so cost grows with turns × context size.

## Rules (from `AGENTS.md` §0.3)

- **Session budget:** at **30 turns** or **~120k context tokens**, stop, write `.walter_handoff.md` (goal, done, next steps, files touched, open risks) and continue in a fresh session. Also reset after an approved plan or a completed milestone.
- **Locate before read:** start from `docs/CODEMAP.md` and `grep -n`; read with line ranges of ≤150 lines. Never read a file >20 KB whole.
- **Batch per turn:** issue all independent reads/edits/checks in one turn; chain shell steps with `&&` / `;`.
- **Quiet commands:** `pytest -q --tb=line`, `git diff --stat` before full diffs, `| tail -n 40` for long output, `./scripts/verify_local.sh --summary`.
- **Delegate triage:** log parsing, grep audits and test-output triage go to a fast/cheap subagent that returns a 5–10 line summary. Independent QA/diff review goes to a fresh agent. Heavy architecture/TNP/FEM work stays on the primary model.
- **Status tools:** use `update_focus`/`update_steps` only for tasks with 3+ phases.
- **Measure:** `python3 scripts/token_report.py --days 7` (see below). Scans both `~/.gemini/antigravity/brain` and `~/.gemini/antigravity-cli/brain`; do not run ad-hoc shell `ls`/`wc` commands on `~/.gemini/.../brain/`.

## Measuring Usage (`scripts/token_report.py`)

```bash
python3 scripts/token_report.py --days 7
python3 scripts/token_report.py --days 7 --project walter-cad-assistant --out-dir output/token_report
python3 scripts/token_report.py --run-id <uuid> --out-dir /tmp/token_report_run
```

Scans both `~/.gemini/antigravity/brain` and `~/.gemini/antigravity-cli/brain` by default (pass `--brain-dir` one or more times to override), prefers `transcript_full.jsonl` with automatic fallback to compact `transcript.jsonl`, deduplicates runs across directories, and supports `--run-id <uuid>` to inspect a single session bypassing the `--days` cutoff.

Do not run ad-hoc shell `ls`/`wc` commands against `~/.gemini/.../brain/` transcripts (they trigger out-of-workspace permission prompts); use `python3 scripts/token_report.py [--run-id <id>]` or `read_file` instead.

Writes `runs.csv` (including `source` and `lines`), `tools.csv`, and `files.csv` to `--out-dir` (default `output/token_report`) and prints KPI summary lines to stdout.

## Baseline (Dec 21–28, 2026)

| Metric | Value |
|---|---|
| Runs | 25 |
| Turns | 694 |
| Fresh input tokens | 7.09M |
| Cache read tokens | 69.2M |
| Output tokens | 0.94M |
| `read_file` result tokens (est.) | ~954k (72%) |
| `run_command` result tokens (est.) | ~351k (27%) |

### KPI Output (`scripts/token_report.py --days 7`)

```text
runs: 25
total_turns: 711
total_input_tokens: 7405873
total_cache_read_tokens: 69941299
total_output_tokens: 975728
median_cache_read_per_run: 1375923
max_peak_ctx: 276181
read_file_tokens_per_run: 35844
median_turns_per_run: 23
```

## Targets

- **−40–50%** total tokens for equivalent tasks.
- No run above **150k** peak context.
