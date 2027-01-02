from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from walter_bridge.dispatcher import enforce_session_mode, is_mutating_method
from walter_bridge.protocol import WalterRpcError
from walter_mcp.cli import configure_antigravity
from walter_mcp.cli import main as mcp_main
from walter_mcp.client import WalterClient, WalterClientError
from walter_mcp.toolsets import (
    READ_ONLY,
    ROLE_PROFILES,
    TOOLSETS,
    get_role_profile,
    resolve_toolsets,
)

ROOT = Path(__file__).resolve().parents[2]
AGENTS_DIR = ROOT / "skills" / "agents"
DOMAINS_DIR = ROOT / "knowledge" / "domains"

EXPECTED_AGENTS = {
    "walter",
    "walter-builder",
    "walter-reverse-engineer",
    "walter-fem",
    "walter-technologist",
    "walter-qa",
    "walter-drafter",
}
EXPECTED_DOMAINS = {
    "uav",
    "ugv",
    "robotics",
    "aircraft",
    "marine",
    "enclosures_electronics",
    "mechanisms_gears",
    "tooling_jigs",
    "furniture",
    "automotive",
    "home",
    "medical_devices",
    "optics_photonics",
    "audio_acoustics",
    "lab_microfluidics",
    "assistive_accessibility",
    "thermal_hvac",
    "pneumatics_hydraulics",
    "battery_packs_energy",
    "solar_renewables",
    "agricultural_machinery",
    "bicycles_micromobility",
    "drones_fpv_payloads",
    "rail_transport",
    "space_cubesat",
    "defense_tactical_rugged",
    "industrial_automation",
    "cnc_machines_3d_printers",
    "sheetmetal_enclosures_racks",
    "castings_forgings",
    "weldments_structural_frames",
    "food_processing_equipment",
    "power_tools_hand_tools",
    "rf_antennas_telecom",
    "packaging_consumer_products",
    "packaging_transport_crates",
    "architectural_hardware",
    "wearables_ergonomics",
    "sports_outdoor_gear",
    "musical_instruments",
    "photography_cinema_rigging",
}


def _parse_scalar(raw: str) -> Any:
    value = raw.strip()
    if value == "true":
        return True
    if value == "false":
        return False
    if value == "[]":
        return []
    if value == "{}":
        return {}
    if (value.startswith('"') and value.endswith('"')) or (
        value.startswith("'") and value.endswith("'")
    ):
        return value[1:-1]
    return value


def _parse_frontmatter(path: Path) -> tuple[dict[str, Any], str]:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{path} missing YAML frontmatter"
    _, raw, body = text.split("---", maxsplit=2)
    data: dict[str, Any] = {}
    lines = [line for line in raw.splitlines() if line.strip()]
    index = 0
    while index < len(lines):
        line = lines[index]
        assert not line.startswith(" "), f"Unexpected indentation in {path}: {line}"
        key, sep, rest = line.partition(":")
        assert sep == ":", f"Malformed YAML line in {path}: {line}"
        key = key.strip()
        rest = rest.strip()
        index += 1
        if rest:
            data[key] = _parse_scalar(rest)
            continue
        items: list[Any] = []
        while index < len(lines) and lines[index].startswith("  "):
            item_line = lines[index]
            stripped = item_line.strip()
            if stripped.startswith("- "):
                content = stripped[2:].strip()
                if ":" in content and not (
                    content.startswith('"') or content.startswith("'")
                ):
                    item_key, _, item_val = content.partition(":")
                    entry: dict[str, Any] = {item_key.strip(): _parse_scalar(item_val)}
                    index += 1
                    while index < len(lines) and lines[index].startswith("    "):
                        sub = lines[index]
                        sub_stripped = sub.strip()
                        sub_key, _, sub_val = sub_stripped.partition(":")
                        sub_key = sub_key.strip()
                        sub_val = sub_val.strip()
                        index += 1
                        if sub_val:
                            entry[sub_key] = _parse_scalar(sub_val)
                        elif sub_key == "args":
                            nested_list: list[Any] = []
                            while index < len(lines) and lines[index].startswith("      - "):
                                nested_list.append(
                                    _parse_scalar(lines[index].strip()[2:])
                                )
                                index += 1
                            entry[sub_key] = nested_list
                        elif sub_key == "env":
                            nested_map: dict[str, Any] = {}
                            while index < len(lines) and lines[index].startswith("      "):
                                env_key, _, env_val = lines[index].strip().partition(":")
                                nested_map[env_key.strip()] = _parse_scalar(env_val)
                                index += 1
                            entry[sub_key] = nested_map
                    items.append(entry)
                else:
                    items.append(_parse_scalar(content))
                    index += 1
            else:
                raise AssertionError(f"Unsupported YAML block line in {path}: {item_line}")
        data[key] = items
    return data, body


def test_local_toolset_remains_strictly_16_tools() -> None:
    assert len(TOOLSETS["local"]) == 16
    assert len(resolve_toolsets("local")) == 16


def test_role_profiles_have_no_swarm_dependency() -> None:
    assert "walter_swarm" not in sys.modules
    assert get_role_profile("qa_readonly").access_mode == "read_only"
    assert get_role_profile("orchestrator").access_mode == "none"
    assert get_role_profile("builder").access_mode == "write"
    assert get_role_profile("reverse_engineer").access_mode == "write"
    assert "export_robotics_model" in resolve_toolsets("drafter")
    assert "capture_viewport" in READ_ONLY
    assert "get_project_handoff" in READ_ONLY
    assert "save_project_handoff" not in READ_ONLY
    assert "save_project_handoff" in resolve_toolsets("builder")
    assert "get_verification_results" in READ_ONLY
    assert "query_verification_results" in READ_ONLY
    assert "record_verification_result" not in READ_ONLY
    assert "run_reusable_tool" not in READ_ONLY
    with pytest.raises(ValueError, match="Unknown W.A.L.T.E.R. role"):
        get_role_profile("nonexistent_role")
    assert ROLE_PROFILES["qa"].toolset == "qa_readonly"
    assert ROLE_PROFILES["technologist"].toolset == "qa_readonly"


def test_cli_rejects_disabled_and_invalid_roles(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert mcp_main(["--role", "orchestrator"]) == 1
    disabled_err = json.loads(capsys.readouterr().err)
    assert disabled_err["error_code"] == "ROLE_MCP_DISABLED"

    assert mcp_main(["--role", "does_not_exist"]) == 1
    invalid_err = json.loads(capsys.readouterr().err)
    assert invalid_err["error_code"] == "INVALID_ROLE"


def test_read_only_mcp_and_bridge_double_lock_without_swarm() -> None:
    # 1) Client-side read-only lock blocks writes before hitting the socket.
    ro_client = WalterClient(session_mode="read_only", auth_token="a" * 32)
    with pytest.raises(WalterClientError) as client_exc:
        ro_client.call("create_box", {"expected_revision": 0})
    assert client_exc.value.error_code == "ROLE_WRITE_FORBIDDEN"

    # 2) Bridge-side lock blocks writes (including run_reusable_tool & viewport asset)
    #    while permitting read-only in-memory capture_viewport and audit_geometry.
    for method in (
        "create_box",
        "set_parameter",
        "run_reusable_tool",
        "capture_viewport_asset",
    ):
        assert is_mutating_method(method)
        with pytest.raises(WalterRpcError) as bridge_exc:
            enforce_session_mode(method, "read_only")
        assert bridge_exc.value.error_code == "READ_ONLY_SESSION_FORBIDDEN"

    enforce_session_mode("capture_viewport", "read_only")
    enforce_session_mode("audit_geometry", "read_only")

    # 3) Server-side qa_readonly lock in a fresh subprocess with zero walter_swarm.
    script = """
import asyncio, base64, importlib, json, sys
import walter_mcp.server as srv

assert "walter_swarm" not in sys.modules
assert srv.client.session_mode == "read_only"
tools = set(srv.server._tool_manager._tools)
assert "capture_viewport" in tools
assert "create_box" not in tools
assert "run_reusable_tool" not in tools

calls = []
def fake_call(method, params=None, timeout=None):
    calls.append((method, params))
    encoded = base64.b64encode(b"png").decode()
    return {"ok": True, "images": [{"view": "iso", "data_base64": encoded}]}

srv.client.call = fake_call

async def run():
    try:
        await srv.server.call_tool("create_box", {"expected_revision": 0})
    except srv.RoleWriteForbidden as exc:
        assert exc.error_code == "ROLE_WRITE_FORBIDDEN"
    else:
        raise AssertionError("create_box was allowed in read_only role")

    try:
        await srv.server.call_tool("capture_viewport", {"output_dir": "/tmp/forbidden"})
    except srv.RoleWriteForbidden as exc:
        assert exc.error_code == "ROLE_WRITE_FORBIDDEN"
    else:
        raise AssertionError("capture_viewport with output_dir was allowed in read_only role")

    result = await srv.server.call_tool("capture_viewport", {})
    assert calls and calls[0][0] == "capture_viewport"
    assert result is not None

    staged = await srv.server.call_tool("capture_viewport", {"stage_for_oscar": True})
    assert staged is not None
    assert len(staged.content) == 1

    preset_staged = await srv.server.call_tool(
        "capture_viewport",
        {"preset": "qa_assembly_section"},
    )
    assert preset_staged is not None
    assert len(preset_staged.content) == 1

asyncio.run(run())
print("OK")
"""
    env = {**os.environ, "WALTER_MCP_ROLE": "qa_readonly"}
    env.pop("WALTER_SWARM_ROLE", None)
    completed = subprocess.run(
        [sys.executable, "-c", script],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert completed.returncode == 0, completed.stderr + completed.stdout
    assert completed.stdout.strip().endswith("OK")


def test_agent_manifests_schema_isolation_and_budget() -> None:
    files = sorted(AGENTS_DIR.glob("walter*.md"))
    assert {path.stem for path in files} == EXPECTED_AGENTS

    total_chars = 0
    for path in files:
        total_chars += len(path.read_text(encoding="utf-8"))
        meta, body = _parse_frontmatter(path)
        assert meta["name"] == path.stem
        assert isinstance(meta["description"], str) and meta["description"].strip()
        assert meta["inheritMcp"] is False
        assert meta["commandExecutionPolicy"] == "off"
        tools = meta["tools"]
        assert isinstance(tools, list)
        assert "run_command" not in tools
        assert body.strip()

        if path.stem == "walter":
            assert meta["mainAgent"] is True
            assert meta["subagent"] is False
            assert meta["mcpServers"] == []
            assert set(meta["agents"]) == EXPECTED_AGENTS - {"walter"}
            assert "knowledge/domains/" in body
            assert "walter_docs/DECISIONS.md" in body
            assert "walter_docs/VERIFICATION.md" in body
            assert "walter_docs/HANDOFF.md" in body
            assert "transcript*.jsonl" in body
            assert "sequentially" in body
            assert "2-iteration rework cap" in body
            assert "freecad" in body.lower()
            assert ".FCStd" in body
        else:
            assert meta["mainAgent"] is False
            assert meta["subagent"] is True
            servers = meta["mcpServers"]
            assert isinstance(servers, list) and len(servers) == 1
            server = servers[0]
            assert server["command"] == "__WALTER_COMMAND__"
            assert server["env"]["WALTER_BRIDGE_PORT"] == "__WALTER_BRIDGE_PORT__"
            assert server["env"]["WALTER_AGENT_NAME"] == path.stem
            if path.stem in {"walter-qa", "walter-technologist"}:
                assert server["name"] == "walter-ro"
                assert server["args"] == ["mcp", "--role", "qa_readonly"]

    # Verify role toolsets expose project memory read/write appropriately.
    assert "get_project_memory" in READ_ONLY
    assert "query_project_memory" in READ_ONLY
    assert "get_project_memory" in TOOLSETS["qa_readonly"]
    assert "query_project_memory" in TOOLSETS["qa_readonly"]
    assert "append_project_memory" not in TOOLSETS["qa_readonly"]
    for write_role in (
        "builder",
        "builder_solid",
        "builder_sheetmetal",
        "builder_truss",
        "reverse_engineer",
        "analyst_fem",
        "drafter",
    ):
        assert "append_project_memory" in TOOLSETS[write_role], write_role

    # Well below Antigravity's 20,000-token customization budget (~4 chars/token).
    assert total_chars < 24_000


def test_domain_engineering_profiles_present_and_high_signal() -> None:
    files = sorted(DOMAINS_DIR.glob("*.md"))
    assert {path.stem for path in files} == EXPECTED_DOMAINS
    forbidden = ("build123d", "cadquery", "excalidraw", "pcbway", "jlcpcb")
    for path in files:
        content = path.read_text(encoding="utf-8").strip()
        assert len(content) > 400, f"{path} is too sparse"
        lower = content.casefold()
        for term in forbidden:
            assert term not in lower, f"Forbidden term {term!r} found in {path}"

    aircraft = (DOMAINS_DIR / "aircraft.md").read_text(encoding="utf-8")
    assert "CFD" in aircraft and "linear static" in aircraft.lower()
    marine = (DOMAINS_DIR / "marine.md").read_text(encoding="utf-8").lower()
    assert "galvanic" in marine and "o-ring" in marine
    enclosures = (DOMAINS_DIR / "enclosures_electronics.md").read_text(encoding="utf-8")
    assert "PCB" in enclosures and "IP65" in enclosures
    gears = (DOMAINS_DIR / "mechanisms_gears.md").read_text(encoding="utf-8")
    assert "DIN 6885" in gears and "GT2" in gears
    tooling = (DOMAINS_DIR / "tooling_jigs.md").read_text(encoding="utf-8")
    assert "3-2-1" in tooling and "DIN 179" in tooling
    furniture = (DOMAINS_DIR / "furniture.md").read_text(encoding="utf-8")
    assert "32 mm" in furniture and "dogbone" in furniture.lower()
    automotive = (DOMAINS_DIR / "automotive.md").read_text(encoding="utf-8")
    assert "10.9" in automotive and "Viton" in automotive
    home = (DOMAINS_DIR / "home.md").read_text(encoding="utf-8")
    assert "keyhole" in home.lower() and "PETG" in home
    medical = (DOMAINS_DIR / "medical_devices.md").read_text(encoding="utf-8")
    assert "ISO 13485" in medical and "autoclave" in medical.lower()
    space = (DOMAINS_DIR / "space_cubesat.md").read_text(encoding="utf-8")
    assert "ASTM E595" in space and "virtual leaks" in space.lower()
    cinema = (DOMAINS_DIR / "photography_cinema_rigging.md").read_text(encoding="utf-8")
    assert "1/4\"-20" in cinema and "Arca-Swiss" in cinema
    rf = (DOMAINS_DIR / "rf_antennas_telecom.md").read_text(encoding="utf-8")
    assert "RF-transparent" in rf and "SMA" in rf
    racks = (DOMAINS_DIR / "sheetmetal_enclosures_racks.md").read_text(encoding="utf-8")
    assert "482.6 mm" in racks and "44.45 mm" in racks
    food = (DOMAINS_DIR / "food_processing_equipment.md").read_text(encoding="utf-8")
    assert "EHEDG" in food and "316L" in food


def test_configure_antigravity_installs_atomically_and_preserves_other_agents(
    tmp_path: Path,
) -> None:
    agents_dir = tmp_path / ".gemini" / "config" / "agents"
    agents_dir.mkdir(parents=True)
    unrelated = agents_dir / "custom-user.md"
    unrelated.write_text("---\nname: custom-user\ndescription: keep me\n---\n", encoding="utf-8")

    result = configure_antigravity(
        home=tmp_path,
        command="/opt/walter",
        port=49123,
    )
    assert result["client"] == "antigravity"
    assert Path(str(result["agents_dir"])) == agents_dir
    assert set(result["agent_names"]) == EXPECTED_AGENTS
    assert len(result["installed_agents"]) == 7

    assert unrelated.exists()
    assert "keep me" in unrelated.read_text(encoding="utf-8")

    for installed in result["installed_agents"]:
        installed_path = Path(str(installed))
        assert installed_path.is_file()
        content = installed_path.read_text(encoding="utf-8")
        assert "__WALTER_COMMAND__" not in content
        assert "__WALTER_BRIDGE_PORT__" not in content
        if installed_path.stem != "walter":
            assert "/opt/walter" in content
            assert "49123" in content
            assert f'WALTER_AGENT_NAME: "{installed_path.stem}"' in content

    # Verify CLI smoke invocation with an isolated HOME.
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "walter_mcp.launcher",
            "mcp",
            "configure",
            "antigravity",
            "--command",
            "/opt/walter",
            "--port",
            "49123",
        ],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "HOME": str(tmp_path)},
    )
    assert completed.returncode == 0, completed.stderr
    cli_payload = json.loads(completed.stdout)
    assert set(cli_payload["agent_names"]) == EXPECTED_AGENTS


def test_cli_validates_agent_name_and_server_sets_identity(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("WALTER_AGENT_NAME", raising=False)
    assert mcp_main(["--agent-name", "bad name with spaces"]) == 1
    invalid_err = json.loads(capsys.readouterr().err)
    assert invalid_err["error_code"] == "INVALID_AGENT_NAME"

    qa_script = """
import walter_mcp.server as srv
assert srv.client.agent_role == "qa_readonly"
assert srv.client.agent_name == "walter-qa"
assert srv.audit_log.agent_role == "qa_readonly"
assert srv.audit_log.agent_name == "walter-qa"
print("QA_OK")
"""
    qa_env = {
        **os.environ,
        "WALTER_MCP_ROLE": "qa_readonly",
        "WALTER_AGENT_NAME": "walter-qa",
    }
    qa_env.pop("WALTER_SWARM_ROLE", None)
    qa_run = subprocess.run(
        [sys.executable, "-c", qa_script],
        check=False,
        capture_output=True,
        text=True,
        env=qa_env,
    )
    assert qa_run.returncode == 0, qa_run.stderr + qa_run.stdout
    assert qa_run.stdout.strip().endswith("QA_OK")

    direct_script = """
import walter_mcp.server as srv
assert srv.client.agent_role is None
assert srv.client.agent_name == "direct"
assert srv.audit_log.agent_role is None
assert srv.audit_log.agent_name == "direct"
print("DIRECT_OK")
"""
    direct_env = {**os.environ}
    direct_env.pop("WALTER_MCP_ROLE", None)
    direct_env.pop("WALTER_SWARM_ROLE", None)
    direct_env.pop("WALTER_AGENT_NAME", None)
    direct_run = subprocess.run(
        [sys.executable, "-c", direct_script],
        check=False,
        capture_output=True,
        text=True,
        env=direct_env,
    )
    assert direct_run.returncode == 0, direct_run.stderr + direct_run.stdout
    assert direct_run.stdout.strip().endswith("DIRECT_OK")
