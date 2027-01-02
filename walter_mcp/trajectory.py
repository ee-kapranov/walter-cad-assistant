"""Opt-in JSONL exporter for verified, privacy-scrubbed MCP trajectories.

Logging/export is disabled by default. Enable explicitly via
``WALTER_TRAJECTORY_EXPORT=1`` (or ``WALTER_TRAJECTORY_LOG=1``) or invoke
``walter trajectory export --verified-only`` directly.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import socket
import sys
import tempfile
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from walter_mcp import __version__ as WALTER_VERSION
from walter_mcp.audit import _SENSITIVE_KEYS, McpAuditLog, default_audit_path
from walter_mcp.help import WalterHelpFormatter
from walter_mcp.project_memory import _SECRET_PATTERN
from walter_mcp.verification_log import VerificationLogError, VerificationLogStore

TRAJECTORY_SCHEMA_VERSION = 1

_TRUTHY_ENV_VALUES = frozenset({"1", "true", "yes", "on"})
_BEARER_TOKEN_PATTERN = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")
_POSIX_HOME_PATTERN = re.compile(r"(?:/home|/Users)/[^/\s\"'`,;:]+")
_WINDOWS_HOME_PATTERN = re.compile(r"[A-Za-z]:\\Users\\[^\\\s\"'`,;:]+")
_BASE64_KEY_PATTERN = re.compile(
    r"(?i)(?:data_base64|base64|image_bytes|raw_png|png_base64|data_uri)"
)
_DATA_IMAGE_URI_PATTERN = re.compile(r"(?i)^data:image/[^;]+;base64,")
_LONG_BASE64_PATTERN = re.compile(r"(?:[A-Za-z0-9+/]{256,}={0,2})")
_OMITTED_KEYS = frozenset({"process_id"})
_EXTERNAL_PATH_KEYS = frozenset({"file_path", "raw_file_path"})

_INTERFERENCE_EPSILON_MM3 = 1e-6


def is_trajectory_export_enabled() -> bool:
    """Return True only when trajectory export is explicitly opted in via env."""
    for name in ("WALTER_TRAJECTORY_EXPORT", "WALTER_TRAJECTORY_LOG"):
        raw = os.environ.get(name)
        if raw is not None and raw.strip().casefold() in _TRUTHY_ENV_VALUES:
            return True
    return False


def default_trajectory_path() -> Path:
    """Return the default local-only path for exported verified trajectories."""
    state_home = os.environ.get("XDG_STATE_HOME")
    root = Path(state_home).expanduser() if state_home else Path.home() / ".local" / "state"
    return root / "walter-cad" / "verified-trajectories.jsonl"


def _parse_iso_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _format_utc(dt: datetime | None = None) -> str:
    target = dt.astimezone(timezone.utc) if dt is not None else datetime.now(timezone.utc)
    return target.strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_sensitive_key(key: str) -> bool:
    normalized = key.casefold()
    return normalized in _SENSITIVE_KEYS or normalized.endswith(
        ("_api_key", "_apikey", "_credential", "_password", "_secret", "_token")
    )


def _is_absolute_path_string(value: str) -> bool:
    stripped = value.strip()
    if stripped.startswith(("/", "\\")):
        return True
    return bool(re.match(r"^[A-Za-z]:[\\/]", stripped))


def _is_under_root(path_text: str, project_root: Path | None) -> bool:
    if project_root is None:
        return False
    try:
        candidate = Path(path_text).expanduser().resolve()
        resolved_root = project_root.expanduser().resolve()
        return candidate == resolved_root or resolved_root in candidate.parents
    except (OSError, ValueError):
        root_str = str(project_root).rstrip("/\\")
        return path_text == root_str or path_text.startswith(root_str + ("/", "\\"))


class _Scrubber:
    """Scrub private paths, hostnames, binary blobs, and secrets from episode data."""

    def __init__(self, *, project_root: Path | None, strict_secrets: bool) -> None:
        self.project_root = project_root
        self.strict_secrets = strict_secrets
        self.secret_detected = False

        self._project_roots: list[str] = []
        if project_root is not None:
            raw_root = str(project_root).rstrip("/\\")
            resolved_root = str(project_root.expanduser().resolve()).rstrip("/\\")
            for candidate in (resolved_root, raw_root):
                if candidate and candidate not in self._project_roots:
                    self._project_roots.append(candidate)
            self._project_roots.sort(key=len, reverse=True)

        self._home_roots: list[str] = []
        try:
            home_resolved = str(Path.home().resolve()).rstrip("/\\")
            home_raw = str(Path.home()).rstrip("/\\")
            for candidate in (home_resolved, home_raw):
                if candidate and candidate not in self._home_roots:
                    self._home_roots.append(candidate)
            self._home_roots.sort(key=len, reverse=True)
        except (OSError, RuntimeError):
            pass

        self._tmp_roots: list[str] = []
        for candidate in (tempfile.gettempdir(), "/var/tmp", "/tmp"):
            norm = str(candidate).rstrip("/\\")
            if norm and norm not in self._tmp_roots:
                self._tmp_roots.append(norm)
        self._tmp_roots.sort(key=len, reverse=True)

        hostname = ""
        try:
            hostname = socket.gethostname().strip()
        except OSError:
            hostname = ""
        self._hostname = hostname if len(hostname) >= 4 else ""

    def scrub_string(self, text: str) -> str:
        # Binary / image payloads are always omitted.
        if _DATA_IMAGE_URI_PATTERN.match(text.strip()) or _LONG_BASE64_PATTERN.search(text):
            return "[OMITTED_BINARY]"

        # Secret checks happen before path normalization so raw tokens are caught.
        has_secret = bool(_SECRET_PATTERN.search(text) or _BEARER_TOKEN_PATTERN.search(text))
        if has_secret:
            self.secret_detected = True
            if self.strict_secrets:
                return "[REDACTED]"
            text = _BEARER_TOKEN_PATTERN.sub("Bearer [REDACTED]", text)
            text = _SECRET_PATTERN.sub("[REDACTED]", text)

        # Normalize paths: project root first, then home, then temp directories.
        for root in self._project_roots:
            text = text.replace(root, "<PROJECT_ROOT>")
        for home in self._home_roots:
            text = text.replace(home, "<HOME>")
        text = _POSIX_HOME_PATTERN.sub("<HOME>", text)
        text = _WINDOWS_HOME_PATTERN.sub("<HOME>", text)
        for tmp_root in self._tmp_roots:
            text = text.replace(tmp_root, "<TMP>")

        if self._hostname:
            text = text.replace(self._hostname, "<HOST>")
        return text

    def scrub(self, value: Any, *, key: str | None = None) -> Any:
        if key is not None:
            if key in _OMITTED_KEYS:
                return None
            if _BASE64_KEY_PATTERN.search(key):
                return "[OMITTED_BINARY]"
            if _is_sensitive_key(key):
                if isinstance(value, str) and value not in {"", "<redacted>", "[REDACTED]"}:
                    self.secret_detected = True
                return "[REDACTED]"

        if isinstance(value, str):
            return self.scrub_string(value)
        if isinstance(value, Mapping):
            cleaned: dict[str, Any] = {}
            for raw_k, raw_v in value.items():
                k = str(raw_k)
                if k in _OMITTED_KEYS:
                    continue
                if _BASE64_KEY_PATTERN.search(k):
                    cleaned[k] = "[OMITTED_BINARY]"
                    continue
                if (
                    k in _EXTERNAL_PATH_KEYS
                    and isinstance(raw_v, str)
                    and _is_absolute_path_string(raw_v)
                    and not _is_under_root(raw_v, self.project_root)
                ):
                    continue
                cleaned[k] = self.scrub(raw_v, key=k)
            return cleaned
        if isinstance(value, (list, tuple)):
            return [self.scrub(item) for item in value]
        return value


def _extract_state_revision(payload: Any) -> int | None:
    if not isinstance(payload, Mapping):
        return None
    for key in ("state_revision_after", "state_revision", "new_revision", "revision"):
        val = payload.get(key)
        if isinstance(val, int) and not isinstance(val, bool):
            return val
    return None


def _extract_pass_flag(payload: Any) -> bool | None:
    if not isinstance(payload, Mapping):
        return None
    if isinstance(payload.get("pass"), bool):
        return bool(payload["pass"])
    if isinstance(payload.get("passed"), bool):
        return bool(payload["passed"])
    if isinstance(payload.get("ok"), bool) and "status" not in payload:
        return bool(payload["ok"])
    status = payload.get("status")
    if isinstance(status, str):
        norm = status.strip().casefold()
        if norm in {"pass", "passed", "ok", "valid"}:
            return True
        if norm in {"fail", "failed", "error", "blocked", "invalid"}:
            return False
    valid = payload.get("valid")
    if isinstance(valid, bool):
        return valid
    return None


def _extract_interference_mm3(payload: Any) -> float:
    if not isinstance(payload, Mapping):
        return 0.0
    max_val = 0.0
    for key in ("interference_mm3", "max_interference_mm3", "overlap_volume_mm3"):
        val = payload.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            max_val = max(max_val, float(val))
    interferences = payload.get("interferences")
    if isinstance(interferences, list):
        for item in interferences:
            if isinstance(item, Mapping):
                vol = item.get("volume_mm3", item.get("volume"))
                if isinstance(vol, (int, float)) and not isinstance(vol, bool):
                    max_val = max(max_val, float(vol))
    return round(max_val, 6)


def _extract_sketch_dof(args: Any, payload: Any) -> tuple[str, int] | None:
    if not isinstance(payload, Mapping):
        return None
    dof = payload.get("dof")
    if dof is None:
        dof = payload.get("DoF")
    if not isinstance(dof, int) or isinstance(dof, bool):
        return None
    sketch_id = "__default__"
    if isinstance(args, Mapping):
        for key in ("sketch_name", "name", "sketch", "object_name"):
            val = args.get(key)
            if isinstance(val, str) and val.strip():
                sketch_id = val.strip()
                break
    return sketch_id, dof


def _compact_result_summary(
    result_record: Mapping[str, Any] | None,
    audit_record: Mapping[str, Any],
) -> dict[str, Any]:
    if result_record is not None and isinstance(result_record.get("result"), Mapping):
        raw = dict(result_record["result"])
    elif isinstance(audit_record.get("result"), Mapping):
        raw = dict(audit_record["result"])
    else:
        return {}
    return raw


def _group_episodes(
    tool_records: list[dict[str, Any]],
    *,
    episode_gap_seconds: float,
) -> list[list[dict[str, Any]]]:
    indexed: list[tuple[datetime | None, int, dict[str, Any]]] = []
    for idx, rec in enumerate(tool_records):
        indexed.append((_parse_iso_timestamp(rec.get("timestamp")), idx, rec))
    indexed.sort(
        key=lambda item: (
            item[0] if item[0] is not None else datetime.min.replace(tzinfo=timezone.utc),
            item[1],
        )
    )

    episodes_by_key: dict[tuple[Any, int], list[dict[str, Any]]] = {}
    last_ts_by_pid: dict[Any, datetime | None] = {}
    bucket_by_pid: dict[Any, int] = {}

    for ts, _idx, rec in indexed:
        pid = rec.get("process_id", "__default__")
        prev_ts = last_ts_by_pid.get(pid)
        bucket = bucket_by_pid.get(pid, 0)
        if (
            pid in last_ts_by_pid
            and ts is not None
            and prev_ts is not None
            and (ts - prev_ts).total_seconds() > episode_gap_seconds
        ):
            bucket += 1
        bucket_by_pid[pid] = bucket
        last_ts_by_pid[pid] = ts
        episodes_by_key.setdefault((pid, bucket), []).append(rec)

    return list(episodes_by_key.values())


def _match_verification_entries(
    entries: list[dict[str, Any]],
    episode_start: datetime | None,
    episode_end: datetime | None,
    revisions: set[int],
    trace_ids: set[str],
) -> list[dict[str, Any]]:
    matched: list[dict[str, Any]] = []
    for entry in entries:
        metrics = entry.get("metrics")
        entry_trace = metrics.get("trace_id") if isinstance(metrics, Mapping) else None
        if isinstance(entry_trace, str) and entry_trace in trace_ids:
            matched.append(entry)
            continue
        entry_rev = entry.get("state_revision")
        if isinstance(entry_rev, int) and entry_rev in revisions:
            matched.append(entry)
            continue
        entry_ts = _parse_iso_timestamp(entry.get("created_at"))
        if (
            entry_ts is not None
            and episode_start is not None
            and episode_end is not None
            and episode_start <= entry_ts <= episode_end
        ):
            matched.append(entry)
    return matched


def _evaluate_episode(
    records: list[dict[str, Any]],
    results_by_trace: dict[str, dict[str, Any]],
    verification_entries: list[dict[str, Any]],
    *,
    require_all_gates: bool,
    project_root: Path | None,
    strict_secrets: bool,
    task_category: str | None,
    toolset_profile: str | None,
    freecad_version: str | None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Build one episode dict and return ``(episode, reject_reason)``."""
    steps: list[dict[str, Any]] = []
    trace_ids: set[str] = set()
    revisions: set[int] = set()
    timestamps: list[datetime] = []

    geometry_pass: bool | None = None
    dfm_pass: bool | None = None
    stl_slice_pass: bool | None = None
    max_interference = 0.0
    sketch_dof: dict[str, int] = {}

    rollback_count = 0
    python_escape_count = 0
    reusable_tool_calls: list[str] = []

    for seq, rec in enumerate(records, start=1):
        tool_name = str(rec.get("tool_name") or rec.get("method") or "unknown")
        args = rec.get("arguments") if isinstance(rec.get("arguments"), Mapping) else {}
        status = str(rec.get("status") or "error")
        duration_ms = rec.get("duration_ms")
        trace_id = rec.get("trace_id")
        result_rec = None
        if isinstance(trace_id, str) and trace_id:
            trace_ids.add(trace_id)
            result_rec = results_by_trace.get(trace_id)

        ts = _parse_iso_timestamp(rec.get("timestamp"))
        if ts is not None:
            timestamps.append(ts)

        raw_result = _compact_result_summary(result_rec, rec)
        state_rev = _extract_state_revision(raw_result)
        if state_rev is not None:
            revisions.add(state_rev)

        if tool_name == "execute_freecad_python":
            python_escape_count += 1
        if status != "ok" or raw_result.get("rolled_back") is True:
            rollback_count += 1
        if tool_name == "run_reusable_tool":
            reusable_name = args.get("tool_name") or args.get("name")
            if isinstance(reusable_name, str) and reusable_name.strip():
                reusable_tool_calls.append(reusable_name.strip())

        # Gate tracking from tool calls
        if tool_name == "audit_geometry":
            flag = _extract_pass_flag(raw_result)
            geometry_pass = (status == "ok") if flag is None else (status == "ok" and flag)
            max_interference = max(max_interference, _extract_interference_mm3(raw_result))
        elif tool_name == "audit_dfm":
            flag = _extract_pass_flag(raw_result)
            dfm_pass = (status == "ok") if flag is None else (status == "ok" and flag)
        elif tool_name == "inspect_stl_slices" or (
            tool_name == "run_reusable_tool"
            and args.get("tool_name") in {"stl_slice_inspector", "inspect_stl_slices"}
        ):
            flag = _extract_pass_flag(raw_result)
            stl_slice_pass = (status == "ok") if flag is None else (status == "ok" and flag)
        elif tool_name in {"add_sketch_geometry_and_constraints", "create_sketch"}:
            dof_info = _extract_sketch_dof(args, raw_result)
            if dof_info is not None:
                sketch_dof[dof_info[0]] = dof_info[1]

        step: dict[str, Any] = {
            "seq": seq,
            "tool": tool_name,
            "args": dict(args),
            "status": status,
            "duration_ms": round(float(duration_ms), 3)
            if isinstance(duration_ms, (int, float)) and not isinstance(duration_ms, bool)
            else None,
            "state_revision_after": state_rev,
            "result_summary": raw_result,
        }
        steps.append(step)

    ep_start = min(timestamps) if timestamps else None
    ep_end = max(timestamps) if timestamps else None
    matched_verifications = _match_verification_entries(
        verification_entries, ep_start, ep_end, revisions, trace_ids
    )

    verification_failed = False
    for entry in matched_verifications:
        check_type = str(entry.get("check_type") or "").casefold()
        v_status = str(entry.get("status") or "").casefold()
        if v_status in {"fail", "blocked"}:
            verification_failed = True
        v_pass = v_status == "pass"
        if check_type == "geometry":
            geometry_pass = v_pass
            max_interference = max(
                max_interference,
                _extract_interference_mm3(entry.get("metrics")),
            )
        elif check_type == "dfm":
            dfm_pass = v_pass
        elif check_type in {"stl_slice", "slice"} or (
            check_type == "custom"
            and "slice" in str(entry.get("source") or "").casefold()
        ):
            stl_slice_pass = v_pass

    all_sketches_dof_zero = all(dof == 0 for dof in sketch_dof.values())
    final_geometry_pass = geometry_pass is True
    final_dfm_pass: bool | None = (
        dfm_pass if dfm_pass is not None else (False if require_all_gates else None)
    )
    final_stl_slice_pass: bool | None = (
        stl_slice_pass if stl_slice_pass is not None else (False if require_all_gates else None)
    )

    verified_gate: dict[str, Any] = {
        "audit_geometry_pass": final_geometry_pass,
        "audit_dfm_pass": final_dfm_pass,
        "stl_slice_pass": final_stl_slice_pass,
        "all_sketches_dof_zero": all_sketches_dof_zero,
        "interference_mm3": round(max_interference, 6),
    }

    reject_reason: str | None = None
    if not steps or steps[-1]["status"] != "ok":
        reject_reason = "incomplete_or_trailing_error"
    elif verification_failed:
        reject_reason = "verification_log_failed"
    elif not final_geometry_pass:
        reject_reason = "geometry_gate_failed_or_missing"
    elif final_dfm_pass is False:
        reject_reason = "dfm_gate_failed"
    elif final_stl_slice_pass is False:
        reject_reason = "stl_slice_gate_failed"
    elif not all_sketches_dof_zero:
        reject_reason = "sketch_dof_nonzero"
    elif max_interference > _INTERFERENCE_EPSILON_MM3:
        reject_reason = "interference_detected"

    resolved_freecad = freecad_version or os.environ.get("WALTER_FREECAD_VERSION") or "unknown"
    resolved_toolset = toolset_profile or os.environ.get("WALTER_TOOLSETS") or "default"
    resolved_category = task_category or "general_cad"

    episode: dict[str, Any] = {
        "schema_version": TRAJECTORY_SCHEMA_VERSION,
        "episode_id": str(uuid4()),
        "recorded_at_utc": _format_utc(ep_end),
        "walter_version": WALTER_VERSION,
        "freecad_version": resolved_freecad,
        "toolset_profile": resolved_toolset,
        "task_category": resolved_category,
        "verified_gate": verified_gate,
        "metrics": {
            "turn_count": len(steps),
            "tool_call_count": len(steps),
            "rollback_count": rollback_count,
            "python_escape_count": python_escape_count,
            "reusable_tool_calls": reusable_tool_calls,
        },
        "steps": steps,
    }

    scrubber = _Scrubber(project_root=project_root, strict_secrets=strict_secrets)
    scrubbed = scrubber.scrub(episode)
    if strict_secrets and scrubber.secret_detected:
        return None, "secret_detected"
    return scrubbed, reject_reason


def _write_jsonl(output_path: Path, episodes: list[dict[str, Any]]) -> None:
    output_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    payload = "".join(
        json.dumps(ep, ensure_ascii=False, separators=(",", ":")) + "\n"
        for ep in episodes
    ).encode("utf-8")
    tmp_path = output_path.with_name(f".{output_path.name}.{os.getpid()}.tmp")
    descriptor = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(descriptor, payload)
        os.fchmod(descriptor, 0o600)
    finally:
        os.close(descriptor)
    tmp_path.replace(output_path)


def export_verified_trajectories(
    *,
    audit_path: Path | None = None,
    results_path: Path | None = None,
    project_root: Path | None = None,
    output_path: Path | None = None,
    verified_only: bool = True,
    require_all_gates: bool = False,
    strict_secrets: bool = False,
    episode_gap_seconds: float = 1800.0,
    task_category: str | None = None,
    toolset_profile: str | None = None,
    freecad_version: str | None = None,
    write_file: bool = True,
) -> dict[str, Any]:
    """Stitch audit, results, and verification logs into scrubbed trajectory JSONL."""
    if episode_gap_seconds <= 0:
        raise ValueError("episode_gap_seconds must be greater than zero")

    resolved_audit_path = Path(audit_path) if audit_path is not None else default_audit_path()
    resolved_results_path = Path(results_path) if results_path is not None else None
    resolved_project_root = (
        Path(project_root).expanduser().resolve() if project_root is not None else None
    )
    resolved_output_path = (
        Path(output_path) if output_path is not None else default_trajectory_path()
    )

    audit_log = McpAuditLog(resolved_audit_path, result_path=resolved_results_path)
    audit_records, malformed_audit = audit_log.read_all_records(include_rotated=True)
    result_records, malformed_results = audit_log.read_all_results(include_rotated=True)

    results_by_trace: dict[str, dict[str, Any]] = {}
    for rec in result_records:
        trace_id = rec.get("trace_id")
        if isinstance(trace_id, str) and trace_id:
            results_by_trace[trace_id] = rec

    verification_entries: list[dict[str, Any]] = []
    if resolved_project_root is not None:
        store = VerificationLogStore(resolved_project_root)
        if store.path.exists():
            try:
                v_data = store.read()
                entries = v_data.get("entries")
                if isinstance(entries, list):
                    verification_entries = [e for e in entries if isinstance(e, dict)]
            except VerificationLogError:
                verification_entries = []

    tool_records = [r for r in audit_records if r.get("event_type") == "mcp_tool_call"]
    candidate_groups = _group_episodes(tool_records, episode_gap_seconds=episode_gap_seconds)

    exported: list[dict[str, Any]] = []
    dropped_unverified = 0
    dropped_secrets = 0
    rejection_reasons: dict[str, int] = {}

    for group in candidate_groups:
        episode, reject_reason = _evaluate_episode(
            group,
            results_by_trace,
            verification_entries,
            require_all_gates=require_all_gates,
            project_root=resolved_project_root,
            strict_secrets=strict_secrets,
            task_category=task_category,
            toolset_profile=toolset_profile,
            freecad_version=freecad_version,
        )
        if episode is None and reject_reason == "secret_detected":
            dropped_secrets += 1
            rejection_reasons[reject_reason] = rejection_reasons.get(reject_reason, 0) + 1
            continue
        if reject_reason is not None and verified_only:
            dropped_unverified += 1
            rejection_reasons[reject_reason] = rejection_reasons.get(reject_reason, 0) + 1
            continue
        if episode is not None:
            exported.append(episode)

    if write_file:
        _write_jsonl(resolved_output_path, exported)

    return {
        "schema_version": TRAJECTORY_SCHEMA_VERSION,
        "audit_path": str(resolved_audit_path),
        "output_path": str(resolved_output_path) if write_file else None,
        "verified_only": verified_only,
        "strict_secrets": strict_secrets,
        "candidate_episode_count": len(candidate_groups),
        "exported_count": len(exported),
        "dropped_unverified_count": dropped_unverified,
        "dropped_secret_count": dropped_secrets,
        "malformed_audit_count": malformed_audit,
        "malformed_result_count": malformed_results,
        "rejection_reasons": rejection_reasons,
        "episodes": exported,
    }


def export_if_enabled(**kwargs: Any) -> dict[str, Any] | None:
    """Export trajectories only when explicitly enabled via environment variable."""
    if not is_trajectory_export_enabled():
        return None
    return export_verified_trajectories(**kwargs)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="walter trajectory",
        description=(
            "Opt-in export of privacy-scrubbed, verified MCP tool trajectories in JSONL format."
        ),
        epilog=(
            "Examples:\n"
            "  walter trajectory export --verified-only\n"
            "  walter trajectory export --verified-only --project-root . "
            "--output ./trajectories.jsonl\n"
            "  walter trajectory export --verified-only --strict-secrets --stdout"
        ),
        formatter_class=WalterHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="action")

    export = subparsers.add_parser(
        "export",
        help="Export trajectories from local audit/result/verification logs",
        description=(
            "Stitch mcp-audit.jsonl, mcp-results.jsonl, and walter_docs/verification.json "
            "into privacy-scrubbed JSONL episodes."
        ),
        epilog=(
            "Examples:\n"
            "  walter trajectory export --verified-only\n"
            "  walter trajectory export --verified-only --strict-secrets --stdout"
        ),
        formatter_class=WalterHelpFormatter,
    )
    mode_group = export.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--verified-only",
        dest="verified_only",
        action="store_true",
        default=True,
        help="Export only verified episodes (default)",
    )
    mode_group.add_argument(
        "--include-unverified",
        dest="verified_only",
        action="store_false",
        help="Include unverified or incomplete episodes in the export",
    )
    export.add_argument("--audit-path", type=Path, help="Path to mcp-audit.jsonl")
    export.add_argument("--results-path", type=Path, help="Path to mcp-results.jsonl")
    export.add_argument(
        "--project-root",
        type=Path,
        help="Project root containing walter_docs/verification.json",
    )
    export.add_argument("--output", type=Path, help="Destination JSONL file path")
    export.add_argument(
        "--stdout",
        action="store_true",
        help="Write JSONL episodes to stdout instead of a file",
    )
    export.add_argument(
        "--strict-secrets",
        action="store_true",
        help="Drop entire episodes if any secret pattern is detected",
    )
    export.add_argument(
        "--require-all-gates",
        action="store_true",
        help="Require geometry, DFM, and STL slice gates to all explicitly pass",
    )
    export.add_argument("--task-category", help="Override task_category metadata")
    export.add_argument("--toolset-profile", help="Override toolset_profile metadata")
    export.add_argument("--freecad-version", help="Override freecad_version metadata")
    export.add_argument(
        "--episode-gap-seconds",
        type=float,
        default=1800.0,
        help="Max idle gap in seconds between tool calls in one episode (default: 1800)",
    )
    export.add_argument(
        "--json",
        action="store_true",
        help="Print structured export summary JSON",
    )
    export.set_defaults(action="export")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    if args.action is None:
        build_parser().print_help()
        return 0
    if args.action != "export":
        return 2

    try:
        summary = export_verified_trajectories(
            audit_path=args.audit_path,
            results_path=args.results_path,
            project_root=args.project_root,
            output_path=args.output,
            verified_only=args.verified_only,
            require_all_gates=args.require_all_gates,
            strict_secrets=args.strict_secrets,
            episode_gap_seconds=args.episode_gap_seconds,
            task_category=args.task_category,
            toolset_profile=args.toolset_profile,
            freecad_version=args.freecad_version,
            write_file=not args.stdout,
        )
    except ValueError as exc:
        print(f"Trajectory export failed: {exc}", file=sys.stderr)
        return 1

    episodes = summary.pop("episodes")
    if args.stdout:
        for episode in episodes:
            print(json.dumps(episode, ensure_ascii=False, separators=(",", ":")))
        return 0

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(
            f"Exported {summary['exported_count']} / {summary['candidate_episode_count']} "
            f"episodes to {summary['output_path']} "
            f"(dropped unverified={summary['dropped_unverified_count']}, "
            f"secrets={summary['dropped_secret_count']})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
