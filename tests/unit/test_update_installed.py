from __future__ import annotations

import hashlib
import json
from pathlib import Path

import walter_mcp.doctor as doctor
import walter_mcp.update as updater


def _write_minimal_registry(root: Path, *, sha_override: str | None = None) -> None:
    tool_dir = root / "walter_tools" / "tools" / "modeling"
    tool_dir.mkdir(parents=True, exist_ok=True)
    source = "def run():\n    return {}\n"
    (tool_dir / "sample_tool.py").write_text(source, encoding="utf-8")
    digest = sha_override or hashlib.sha256(source.encode("utf-8")).hexdigest()
    (root / "walter_tools" / "registry.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "tools": [
                    {
                        "id": "sample_tool",
                        "module": "walter_tools.tools.modeling.sample_tool",
                        "test_status": "passing",
                        "source_sha256": digest,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )


def test_sync_skills_replaces_stale_destination(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "walter-live-workflow").mkdir()
    (source / "walter-live-workflow" / "SKILL.md").write_text(
        "current\n",
        encoding="utf-8",
    )
    destination = tmp_path / "installed" / "skills"
    destination.mkdir(parents=True)
    (destination / "obsolete").mkdir()
    (destination / "obsolete" / "SKILL.md").write_text("stale\n", encoding="utf-8")

    updater.sync_skills(source=source, destination=destination)

    assert not (destination / "obsolete").exists()
    assert (destination / "walter-live-workflow" / "SKILL.md").read_text(
        encoding="utf-8"
    ) == "current\n"


def test_directory_matches_rejects_changed_skill(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    source.mkdir()
    destination.mkdir()
    (source / "SKILL.md").write_text("expected\n", encoding="utf-8")
    (destination / "SKILL.md").write_text("changed\n", encoding="utf-8")

    assert not updater._directory_matches(source, destination)


def test_update_check_reports_missing_mcp(
    tmp_path: Path,
    monkeypatch,
) -> None:
    root = tmp_path / "repo"
    skills = root / "skills"
    skills.mkdir(parents=True)
    (skills / "walter-live-workflow").mkdir()
    _write_minimal_registry(root)
    missing_mcp = tmp_path / "missing" / "walter-mcp"
    monkeypatch.setattr(updater, "SKILL_DESTINATION", skills)
    monkeypatch.setattr(updater, "mcp_command", lambda: missing_mcp)

    problems = updater.check_installation(root=root)

    assert problems == [f"MCP executable missing: {missing_mcp}"]


def test_reusable_tools_registry_detects_sha256_mismatch(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _write_minimal_registry(root, sha_override="0" * 64)

    result = doctor.check_reusable_tools_registry(root)

    assert result["status"] == "FAIL"
    assert "sample_tool" in result["detail"]
    assert "source_sha256 mismatch" in result["detail"]


def test_reusable_tools_registry_passes_valid_hash(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _write_minimal_registry(root)

    result = doctor.check_reusable_tools_registry(root)

    assert result["status"] == "PASS"
    assert "1/1 reusable tools verified" in result["detail"]


def test_update_check_reports_registry_hash_mismatch(
    tmp_path: Path,
    monkeypatch,
) -> None:
    root = tmp_path / "repo"
    skills = root / "skills"
    skills.mkdir(parents=True)
    _write_minimal_registry(root, sha_override="f" * 64)
    mcp_bin = tmp_path / "walter"
    mcp_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(updater, "SKILL_DESTINATION", skills)
    monkeypatch.setattr(updater, "mcp_command", lambda: mcp_bin)

    problems = updater.check_installation(root=root)

    assert any("source_sha256 mismatch" in problem for problem in problems)


def test_check_knowledge_index_default_passes() -> None:
    result = doctor.check_knowledge_index()

    assert result["status"] == "PASS"
    assert "golden recipes" in result["detail"]


def test_check_knowledge_index_missing_dir_fails(tmp_path: Path) -> None:
    result = doctor.check_knowledge_index(knowledge_dir=tmp_path / "missing")

    assert result["status"] == "FAIL"


def test_check_local_toolset_budget_enforces_limit() -> None:
    assert doctor.check_local_toolset_budget(max_tools=16)["status"] == "PASS"
    failed = doctor.check_local_toolset_budget(max_tools=5)
    assert failed["status"] == "FAIL"
    assert "exceeds LM Studio budget" in failed["detail"]


def test_check_legacy_project_memory_warns_when_present(tmp_path: Path) -> None:
    assert doctor.check_legacy_project_memory(tmp_path)["status"] == "PASS"

    legacy = tmp_path / ".walter" / "project_memory.json"
    legacy.parent.mkdir(parents=True)
    legacy.write_text("{}\n", encoding="utf-8")

    warn = doctor.check_legacy_project_memory(tmp_path)
    assert warn["status"] == "WARN"
    assert "walter_docs/project_memory.json" in warn["fix"]

    warnings = updater.check_installation_warnings(cwd=tmp_path)
    assert len(warnings) == 1
    assert "Legacy project memory" in warnings[0]


def test_refresh_mcp_registrations_uses_detected_clients(monkeypatch) -> None:
    seen: list[tuple[str, int]] = []
    monkeypatch.setattr(updater, "available_ai_clis", lambda: ["copilot", "claude"])
    monkeypatch.setattr(
        updater,
        "register_mcp",
        lambda *, ai_cli_command, port: seen.append((ai_cli_command, port)),
    )

    refreshed = updater.refresh_mcp_registrations(port=43111)

    assert refreshed == ["copilot", "claude"]
    assert seen == [("copilot", 43111), ("claude", 43111)]


def test_refresh_lmstudio_registration_updates_existing_dir(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_path = tmp_path / ".lmstudio" / "mcp.json"
    config_path.parent.mkdir()
    seen: list[tuple[Path, int, bool, str]] = []
    monkeypatch.setattr("walter_mcp.doctor.lmstudio_config_path", lambda: config_path)
    monkeypatch.setattr(
        "walter_mcp.cli.configure_lmstudio",
        lambda *, config_path, port, use_uvx, toolsets: seen.append(
            (config_path, port, use_uvx, toolsets)
        )
        or (config_path, "lmstudio://add_mcp"),
    )

    assert updater.refresh_lmstudio_registration(port=43111) is True
    assert seen == [(config_path, 43111, False, "local")]


def test_refresh_lmstudio_registration_preserves_uvx_and_toolsets(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_path = tmp_path / ".lmstudio" / "mcp.json"
    config_path.parent.mkdir()
    config_path.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "walter": {
                        "command": "uvx",
                        "args": [
                            "--from",
                            "walter-cad-assistant",
                            "walter",
                            "mcp",
                            "--toolsets",
                            "core,modeling",
                        ],
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    seen: list[tuple[Path, int, bool, str]] = []
    monkeypatch.setattr("walter_mcp.doctor.lmstudio_config_path", lambda: config_path)
    monkeypatch.setattr(
        "walter_mcp.cli.configure_lmstudio",
        lambda *, config_path, port, use_uvx, toolsets: seen.append(
            (config_path, port, use_uvx, toolsets)
        )
        or (config_path, "lmstudio://add_mcp"),
    )

    assert updater.refresh_lmstudio_registration(port=43871) is True
    assert seen == [(config_path, 43871, True, "core,modeling")]


def test_refresh_lmstudio_registration_skips_when_absent(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_path = tmp_path / "missing" / ".lmstudio" / "mcp.json"
    monkeypatch.setattr("walter_mcp.doctor.lmstudio_config_path", lambda: config_path)

    assert updater.refresh_lmstudio_registration(port=43111) is False
