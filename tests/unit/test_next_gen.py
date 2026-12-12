from __future__ import annotations

import json
from pathlib import Path

from walter_bridge.runtime import ensure_bridge_token, rotate_bridge_token
from walter_mcp.cli import configure_client, parse_args
from walter_mcp.doctor import format_doctor, run_doctor
from walter_mcp.toolsets import parse_toolsets, resolve_toolsets, toolset_membership


def test_default_and_all_toolsets() -> None:
    assert parse_toolsets(None) == ["core", "modeling", "dfm", "export"]
    assert "bridge_hello" in resolve_toolsets("all")
    assert "run_fem_analysis" in resolve_toolsets("all")
    assert {"core", "modeling", "dfm", "fem", "cam", "export", "ecad", "robotics"}.issubset(
        toolset_membership()
    )
    assert {
        "get_cam_capabilities",
        "create_cam_job",
        "add_cam_toolbit",
        "add_cam_operation",
        "inspect_cam_job",
        "export_gcode",
    }.issubset(resolve_toolsets("cam"))


def test_toolset_parser_rejects_unknown_profile() -> None:
    try:
        parse_toolsets("core,missing")
    except ValueError as exc:
        assert "Unknown W.A.L.T.E.R. toolset" in str(exc)
    else:
        raise AssertionError("unknown toolset was accepted")


def test_agent_configurations_are_valid_json_shapes() -> None:
    for client in (
        "claude-code",
        "gemini-cli",
        "codex",
        "cursor",
        "windsurf",
        "cline",
        "roo-code",
        "opencode",
        "goose",
    ):
        config = configure_client(client, command="/opt/walter-mcp", port=49123)
        json.dumps(config)
        assert config


def test_cli_parser_accepts_subcommands_and_toolsets() -> None:
    assert parse_args(["doctor"]).action == "doctor"
    assert parse_args(["configure", "claude-code"]).action == "configure"
    assert parse_args(["--toolsets", "core,fem"]).toolsets == "core,fem"


def test_doctor_is_deterministic_and_formats_failures(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr("walter_mcp.doctor.find_freecad", lambda: None)
    monkeypatch.setattr("walter_mcp.doctor.check_external_tools", lambda: [])
    monkeypatch.setenv("WALTER_BRIDGE_TOKEN_FILE", str(tmp_path / "missing-token"))

    checks = run_doctor(
        home=tmp_path,
        port=43871,
        bridge_check=lambda _host, _port: {
            "name": "Bridge",
            "status": "FAIL",
            "detail": "No bridge",
            "fix": "Start WalterBridge",
        },
    )
    rendered = format_doctor(checks)
    assert "[FAIL] FreeCAD:" in rendered
    assert "[FAIL] WalterBridge addon:" in rendered
    assert "[FAIL] Bridge:" in rendered


def test_rotate_bridge_token_replaces_value(tmp_path: Path) -> None:
    config = {"bridge_token_path": str(tmp_path / "bridge-token")}
    first = ensure_bridge_token(config)
    second = rotate_bridge_token(config)
    assert first != second
    assert len(second) >= 32
