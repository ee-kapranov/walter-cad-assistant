from __future__ import annotations

from pathlib import Path

import walter_mcp.update as updater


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
    missing_mcp = tmp_path / "missing" / "walter-mcp"
    monkeypatch.setattr(updater, "SKILL_DESTINATION", skills)
    monkeypatch.setattr(updater, "mcp_command", lambda: missing_mcp)

    problems = updater.check_installation(root=root)

    assert problems == [f"MCP executable missing: {missing_mcp}"]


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
    seen: list[tuple[Path, int]] = []
    monkeypatch.setattr("walter_mcp.doctor.lmstudio_config_path", lambda: config_path)
    monkeypatch.setattr(
        "walter_mcp.cli.configure_lmstudio",
        lambda *, config_path, port: seen.append((config_path, port))
        or (config_path, "lmstudio://add_mcp"),
    )

    assert updater.refresh_lmstudio_registration(port=43111) is True
    assert seen == [(config_path, 43111)]


def test_refresh_lmstudio_registration_skips_when_absent(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_path = tmp_path / "missing" / ".lmstudio" / "mcp.json"
    monkeypatch.setattr("walter_mcp.doctor.lmstudio_config_path", lambda: config_path)

    assert updater.refresh_lmstudio_registration(port=43111) is False
