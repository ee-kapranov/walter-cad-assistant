from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from walter_mcp import cli as mcp_cli
from walter_mcp import launcher
from walter_mcp.trajectory import (
    TRAJECTORY_SCHEMA_VERSION,
    export_if_enabled,
    export_verified_trajectories,
    is_trajectory_export_enabled,
)
from walter_mcp.verification_log import VerificationLogStore


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def _sample_verified_episode(
    *,
    pid: int = 101,
    project_root: Path,
    base_ts: str = "2027-01-02T10:00:0",
    geometry_pass: bool = True,
    dfm_pass: bool = True,
    slice_pass: bool = True,
    interference_mm3: float = 0.0,
    sketch_dof: int = 0,
    trailing_error: bool = False,
    extra_args: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    t1 = f"trace-{pid}-1"
    t2 = f"trace-{pid}-2"
    t3 = f"trace-{pid}-3"
    t4 = f"trace-{pid}-4"
    t5 = f"trace-{pid}-5"

    sketch_args: dict[str, Any] = {"sketch_name": "BaseSketch"}
    if extra_args:
        sketch_args.update(extra_args)

    audit_rows = [
        {
            "schema_version": 1,
            "event_type": "mcp_tool_call",
            "timestamp": f"{base_ts}1Z",
            "status": "ok",
            "process_id": pid,
            "trace_id": t1,
            "duration_ms": 12.5,
            "tool_name": "inspect_document",
            "arguments": {"depth": 2},
        },
        {
            "schema_version": 1,
            "event_type": "mcp_tool_call",
            "timestamp": f"{base_ts}2Z",
            "status": "ok",
            "process_id": pid,
            "trace_id": t2,
            "duration_ms": 45.2,
            "tool_name": "add_sketch_geometry_and_constraints",
            "arguments": sketch_args,
        },
        {
            "schema_version": 1,
            "event_type": "mcp_tool_call",
            "timestamp": f"{base_ts}3Z",
            "status": "ok",
            "process_id": pid,
            "trace_id": t3,
            "duration_ms": 30.0,
            "tool_name": "run_reusable_tool",
            "arguments": {
                "tool_name": "stl_slice_inspector",
                "mesh_path": str(project_root / "exports" / "part.stl"),
            },
        },
        {
            "schema_version": 1,
            "event_type": "mcp_tool_call",
            "timestamp": f"{base_ts}4Z",
            "status": "ok",
            "process_id": pid,
            "trace_id": t4,
            "duration_ms": 22.0,
            "tool_name": "audit_dfm",
            "arguments": {"process": "fdm"},
        },
        {
            "schema_version": 1,
            "event_type": "mcp_tool_call",
            "timestamp": f"{base_ts}5Z",
            "status": "error" if trailing_error else "ok",
            "process_id": pid,
            "trace_id": t5,
            "duration_ms": 19.8,
            "tool_name": "audit_geometry",
            "arguments": {},
        },
    ]

    result_rows = [
        {
            "trace_id": t1,
            "result": {"object_count": 4, "in_edit_mode": False, "state_revision_after": 1},
        },
        {
            "trace_id": t2,
            "result": {"dof": sketch_dof, "state_revision_after": 2},
        },
        {
            "trace_id": t3,
            "result": {"pass": slice_pass, "state_revision_after": 3},
        },
        {
            "trace_id": t4,
            "result": {"pass": dfm_pass, "state_revision_after": 4},
        },
        {
            "trace_id": t5,
            "result": {
                "valid": geometry_pass,
                "interference_mm3": interference_mm3,
                "state_revision_after": 5,
            },
        },
    ]
    return audit_rows, result_rows


def test_opt_in_env_flags_default_disabled(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("WALTER_TRAJECTORY_EXPORT", raising=False)
    monkeypatch.delenv("WALTER_TRAJECTORY_LOG", raising=False)
    assert is_trajectory_export_enabled() is False
    assert export_if_enabled(audit_path=tmp_path / "missing.jsonl", write_file=False) is None

    monkeypatch.setenv("WALTER_TRAJECTORY_EXPORT", "0")
    assert is_trajectory_export_enabled() is False

    monkeypatch.setenv("WALTER_TRAJECTORY_EXPORT", "1")
    assert is_trajectory_export_enabled() is True

    monkeypatch.delenv("WALTER_TRAJECTORY_EXPORT", raising=False)
    monkeypatch.setenv("WALTER_TRAJECTORY_LOG", "true")
    assert is_trajectory_export_enabled() is True


def test_export_stitches_audit_results_and_verification_log(tmp_path: Path) -> None:
    project_root = tmp_path / "cad_project"
    project_root.mkdir()
    audit_path = tmp_path / "mcp-audit.jsonl"
    results_path = tmp_path / "mcp-results.jsonl"
    output_path = tmp_path / "out" / "verified.jsonl"

    audit_rows, result_rows = _sample_verified_episode(project_root=project_root)
    _write_jsonl(audit_path, audit_rows)
    _write_jsonl(results_path, result_rows)

    store = VerificationLogStore(project_root)
    store.append(
        document_ref="part.FCStd",
        check_type="geometry",
        status="pass",
        source="audit_geometry",
        summary="Closed manifold solid",
        state_revision=5,
        metrics={"interference_mm3": 0.0},
    )

    summary = export_verified_trajectories(
        audit_path=audit_path,
        results_path=results_path,
        project_root=project_root,
        output_path=output_path,
        verified_only=True,
        task_category="fdm_part",
        toolset_profile="local",
        freecad_version="1.1.1",
    )

    assert summary["exported_count"] == 1
    assert summary["dropped_unverified_count"] == 0
    assert output_path.is_file()
    lines = output_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    episode = json.loads(lines[0])
    assert episode["schema_version"] == TRAJECTORY_SCHEMA_VERSION
    assert episode["task_category"] == "fdm_part"
    assert episode["toolset_profile"] == "local"
    assert episode["freecad_version"] == "1.1.1"
    assert episode["verified_gate"] == {
        "audit_geometry_pass": True,
        "audit_dfm_pass": True,
        "stl_slice_pass": True,
        "all_sketches_dof_zero": True,
        "interference_mm3": 0.0,
    }
    assert episode["metrics"] == {
        "turn_count": 5,
        "tool_call_count": 5,
        "rollback_count": 0,
        "python_escape_count": 0,
        "reusable_tool_calls": ["stl_slice_inspector"],
    }
    assert episode["steps"][0]["state_revision_after"] == 1
    assert episode["steps"][2]["args"]["mesh_path"] == "<PROJECT_ROOT>/exports/part.stl"


@pytest.mark.parametrize(
    ("kwargs", "expected_reason"),
    [
        ({"geometry_pass": False}, "geometry_gate_failed_or_missing"),
        ({"dfm_pass": False}, "dfm_gate_failed"),
        ({"slice_pass": False}, "stl_slice_gate_failed"),
        ({"sketch_dof": 2}, "sketch_dof_nonzero"),
        ({"interference_mm3": 0.42}, "interference_detected"),
        ({"trailing_error": True}, "incomplete_or_trailing_error"),
    ],
)
def test_rejects_failing_or_incomplete_episodes(
    tmp_path: Path,
    kwargs: dict[str, Any],
    expected_reason: str,
) -> None:
    project_root = tmp_path / "proj"
    project_root.mkdir()
    audit_path = tmp_path / "mcp-audit.jsonl"
    results_path = tmp_path / "mcp-results.jsonl"

    audit_rows, result_rows = _sample_verified_episode(project_root=project_root, **kwargs)
    _write_jsonl(audit_path, audit_rows)
    _write_jsonl(results_path, result_rows)

    summary = export_verified_trajectories(
        audit_path=audit_path,
        results_path=results_path,
        project_root=project_root,
        verified_only=True,
        write_file=False,
    )

    assert summary["exported_count"] == 0
    assert summary["dropped_unverified_count"] == 1
    assert summary["rejection_reasons"] == {expected_reason: 1}


def test_rejects_episode_when_verification_log_fails(tmp_path: Path) -> None:
    project_root = tmp_path / "proj"
    project_root.mkdir()
    audit_path = tmp_path / "mcp-audit.jsonl"
    results_path = tmp_path / "mcp-results.jsonl"

    audit_rows, result_rows = _sample_verified_episode(project_root=project_root)
    _write_jsonl(audit_path, audit_rows)
    _write_jsonl(results_path, result_rows)

    store = VerificationLogStore(project_root)
    store.append(
        document_ref="part.FCStd",
        check_type="dfm",
        status="fail",
        source="audit_dfm",
        summary="Thin wall detected",
        state_revision=5,
    )

    summary = export_verified_trajectories(
        audit_path=audit_path,
        results_path=results_path,
        project_root=project_root,
        verified_only=True,
        write_file=False,
    )

    assert summary["exported_count"] == 0
    assert summary["rejection_reasons"] == {"verification_log_failed": 1}


def test_scrubs_paths_secrets_binary_and_process_id(tmp_path: Path) -> None:
    project_root = tmp_path / "secret_proj"
    project_root.mkdir()
    audit_path = tmp_path / "mcp-audit.jsonl"
    results_path = tmp_path / "mcp-results.jsonl"

    leaky_args = {
        "home_path": "/home/alice/cad/part.FCStd",
        "mac_path": "/Users/bob/Desktop/model.step",
        "win_path": r"C:\Users\charlie\model.3mf",
        "tmp_path": "/tmp/scratch/export.stl",
        "file_path": "/opt/private/outside.FCStd",
        "openai_note": "using sk-abcdefghijklmnopqrstuvwxyz1234",
        "gh_note": "token ghp_1234567890abcdefghij12345",
        "aws_note": "AKIAIOSFODNN7EXAMPLE",
        "kv_note": "api_key=supersecretvalue999 password=hunter2",
        "pem_note": "-----BEGIN PRIVATE KEY----- MIIEvgIBADANBgkqhkiG9w0BAQEFAAS",
        "bearer_note": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.abc.def",
        "api_key": "raw-key-value",
        "data_base64": "A" * 300,
        "img": "data:image/png;base64,iVBORw0KGgo=",
    }
    audit_rows, result_rows = _sample_verified_episode(
        project_root=project_root,
        extra_args=leaky_args,
    )
    _write_jsonl(audit_path, audit_rows)
    _write_jsonl(results_path, result_rows)

    summary = export_verified_trajectories(
        audit_path=audit_path,
        results_path=results_path,
        project_root=project_root,
        verified_only=True,
        strict_secrets=False,
        write_file=False,
    )

    assert summary["exported_count"] == 1
    dumped = json.dumps(summary["episodes"][0], ensure_ascii=False)
    for forbidden in (
        "/home/alice",
        "/Users/bob",
        r"C:\Users\charlie",
        "/tmp/scratch",
        "/opt/private/outside.FCStd",
        "sk-abcdefghijklmnopqrstuvwxyz1234",
        "ghp_1234567890abcdefghij12345",
        "AKIAIOSFODNN7EXAMPLE",
        "supersecretvalue999",
        "hunter2",
        "BEGIN PRIVATE KEY",
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",
        "raw-key-value",
        "process_id",
        "iVBORw0KGgo=",
        "A" * 100,
    ):
        assert forbidden not in dumped, f"leaked forbidden string: {forbidden}"

    strict_summary = export_verified_trajectories(
        audit_path=audit_path,
        results_path=results_path,
        project_root=project_root,
        verified_only=True,
        strict_secrets=True,
        write_file=False,
    )
    assert strict_summary["exported_count"] == 0
    assert strict_summary["dropped_secret_count"] == 1


def test_cli_entrypoints_export_verified_only(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    project_root = tmp_path / "proj"
    project_root.mkdir()
    audit_path = tmp_path / "mcp-audit.jsonl"
    results_path = tmp_path / "mcp-results.jsonl"
    output_path = tmp_path / "verified.jsonl"

    audit_rows, result_rows = _sample_verified_episode(project_root=project_root)
    _write_jsonl(audit_path, audit_rows)
    _write_jsonl(results_path, result_rows)

    rc = launcher.main(
        [
            "trajectory",
            "export",
            "--verified-only",
            "--audit-path",
            str(audit_path),
            "--results-path",
            str(results_path),
            "--project-root",
            str(project_root),
            "--output",
            str(output_path),
            "--json",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["exported_count"] == 1
    assert output_path.is_file()

    rc2 = mcp_cli.main(
        [
            "trajectory",
            "export",
            "--verified-only",
            "--audit-path",
            str(audit_path),
            "--results-path",
            str(results_path),
            "--project-root",
            str(project_root),
            "--stdout",
        ]
    )
    assert rc2 == 0
    stdout_lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert len(stdout_lines) == 1
    assert json.loads(stdout_lines[0])["schema_version"] == TRAJECTORY_SCHEMA_VERSION
