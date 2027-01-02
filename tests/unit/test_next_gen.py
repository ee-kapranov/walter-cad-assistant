from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from walter_bridge.modeling import _hide_consumed_sketch
from walter_bridge.runtime import ensure_bridge_token, rotate_bridge_token
from walter_mcp.cli import configure_client, parse_args
from walter_mcp.doctor import format_doctor, run_doctor
from walter_mcp.toolsets import parse_toolsets, resolve_toolsets, toolset_membership


def test_default_and_all_toolsets() -> None:
    assert parse_toolsets(None) == ["core", "modeling", "dfm", "export"]
    assert "bridge_hello" in resolve_toolsets("all")
    assert "run_fem_analysis" in resolve_toolsets("all")
    assert {"core", "modeling", "dfm", "fem", "cam", "export", "robotics"}.issubset(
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


@pytest.mark.parametrize("gui_up", [False, True])
def test_hide_consumed_sketch_is_headless_and_gui_safe(
    monkeypatch: pytest.MonkeyPatch,
    gui_up: bool,
) -> None:
    sketch = SimpleNamespace(
        Visibility=True,
        ViewObject=SimpleNamespace(Visibility=True),
    )
    monkeypatch.setitem(sys.modules, "FreeCAD", SimpleNamespace(GuiUp=gui_up))

    _hide_consumed_sketch(sketch)

    assert sketch.Visibility is False
    assert sketch.ViewObject.Visibility is (not gui_up)


def test_toolset_profiles_have_exact_membership_and_cover_every_mcp_tool() -> None:
    membership = toolset_membership()
    expected_local = {
        "bridge_hello",
        "set_agent_status",
        "get_agent_status",
        "search_engineering_knowledge",
        "inspect_document",
        "create_document",
        "query_document",
        "query_sub_elements",
        "get_selection",
        "create_body",
        "create_varset",
        "set_parameter",
        "create_sketch",
        "add_sketch_geometry_and_constraints",
        "add_pad",
        "add_pocket",
    }
    expected_split_profiles = {
        "partdesign": {
            "create_document",
            "save_document_as",
            "open_document",
            "activate_document",
            "create_box",
            "resize_box",
            "create_body",
            "attach_reference_image",
            "create_varset",
            "set_parameter",
            "set_object_property",
            "create_sketch",
            "add_sketch_geometry_and_constraints",
            "add_datum_plane",
            "add_pad",
            "add_pocket",
            "add_revolution",
            "add_loft",
            "add_pattern",
            "add_dressup",
            "add_countersunk_hole_pattern",
            "cleanup_model_tree",
            "run_reusable_tool",
            "execute_freecad_python",
        },
        "assembly": {
            "create_assembly",
            "add_assembly_component",
            "add_assembly_joint",
        },
        "sheetmetal": {
            "add_sheetmetal_base_wall",
            "add_sheetmetal_bend",
            "unfold_sheetmetal",
        },
        "fasteners": {
            "add_fastener",
            "add_fastener_to_holes",
        },
    }

    assert set(membership["local"]) == expected_local
    assert len(expected_local) == 16
    assert len(membership["core"]) == 30
    assert len(membership["partdesign"]) == 24
    assert len(membership["assembly"]) == 3
    assert len(membership["sheetmetal"]) == 3
    assert len(membership["fasteners"]) == 2
    assert len(membership["modeling"]) == 32
    for name, expected in expected_split_profiles.items():
        assert set(membership[name]) == expected
    assert set(membership["modeling"]) == set().union(
        *(set(membership[name]) for name in expected_split_profiles)
    )
    assert sum(len(membership[name]) for name in expected_split_profiles) == 32

    from walter_mcp.server import server

    registered = {tool.name for tool in asyncio.run(server.list_tools())}
    assert resolve_toolsets("all") == registered
    assert len(registered) == 77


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
    assert (tmp_path / "bridge-token").stat().st_mode & 0o777 == 0o600
    assert list(tmp_path.glob(".bridge-token.*")) == []


def test_pair_bridge_cli_does_not_start_stdio(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("walter_mcp.cli.ensure_bridge_token", lambda: "t" * 43)
    monkeypatch.setattr(
        "walter_mcp.server.main",
        lambda: pytest.fail("pairing must terminate before stdio startup"),
    )

    from walter_mcp.cli import main

    assert main(["--pair-bridge"]) == 0
    assert "Bridge pairing token ready" in capsys.readouterr().out
