from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from walter_bridge.project import ProjectPathError
from walter_mcp.project_handoff import ProjectHandoffError, ProjectHandoffStore


def test_read_does_not_create_files_and_scaffold_uses_private_modes(
    tmp_path: Path,
) -> None:
    store = ProjectHandoffStore(tmp_path)
    empty = store.read()
    assert empty["exists"] is False
    assert empty["has_handoff"] is False
    assert empty["history_count"] == 0
    assert empty["current"] is None
    assert not (tmp_path / "walter_docs").exists()

    docs_dir = store.ensure_scaffold()
    assert docs_dir == tmp_path / "walter_docs"
    assert store.path.is_file()
    assert store.markdown_path.is_file()
    assert store.markdown_path.name == "HANDOFF.md"
    if os.name == "posix":
        assert stat.S_IMODE(docs_dir.stat().st_mode) == 0o700
        assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
        assert stat.S_IMODE(store.markdown_path.stat().st_mode) == 0o600

    loaded = json.loads(store.path.read_text(encoding="utf-8"))
    assert loaded == {"version": 1, "current": None, "history": []}
    assert "No session handoff recorded yet" in store.markdown_path.read_text("utf-8")


def test_save_and_read_round_trip_allows_dag_names_and_renders_markdown(
    tmp_path: Path,
) -> None:
    part_path = tmp_path / "01_parts" / "ControlCap.FCStd"
    part_path.parent.mkdir(parents=True)
    part_path.write_bytes(b"FCStd")

    store = ProjectHandoffStore.for_document(part_path)
    saved = store.save(
        goal="Mount PCB in ControlCap Body without drilling 12.5 mm wall holes.",
        completed=["Aligned Assembly_v2 Body002 at Z=-139.5 mm"],
        in_progress="Adjusting SketchPcbLeftRail clearance by 0.2 mm",
        next_steps=["Recompute Body", "Run audit_geometry and visual QA"],
        open_questions=["Confirm PETG snap-fit tolerance"],
        active_files=["01_parts/ControlCap.FCStd", "03_assemblies/Assembly.FCStd"],
        document_path=part_path,
        state_revision=42,
        agent="claude-code",
    )

    assert saved["status"] == "saved"
    assert saved["history_count"] == 0
    assert saved["entry"]["document_ref"] == "01_parts/ControlCap.FCStd"
    assert saved["entry"]["state_revision"] == 42
    assert saved["entry"]["agent"] == "claude-code"

    read_back = store.read()
    assert read_back["exists"] is True
    assert read_back["has_handoff"] is True
    assert read_back["current"]["goal"] == saved["entry"]["goal"]
    md = store.markdown_path.read_text(encoding="utf-8")
    assert "claude-code" in md
    assert "`01_parts/ControlCap.FCStd`" in md
    assert "`42`" in md
    assert "live FreeCAD DAG remains the sole source of truth" in md
    assert "Aligned Assembly_v2 Body002 at Z=-139.5 mm" in md
    assert "Confirm PETG snap-fit tolerance" in md
    assert "03_assemblies/Assembly.FCStd" in md


def test_history_rotates_newest_first_and_respects_max_history(tmp_path: Path) -> None:
    store = ProjectHandoffStore(tmp_path, max_history=2)
    for idx in range(4):
        store.save(
            goal=f"Milestone {idx}",
            document_ref="01_parts/bracket.FCStd",
            state_revision=idx,
            agent=f"agent-{idx}",
        )

    state = store.read()
    assert state["current"]["goal"] == "Milestone 3"
    assert state["history_count"] == 2
    assert [entry["goal"] for entry in state["history"]] == [
        "Milestone 2",
        "Milestone 1",
    ]
    md = store.markdown_path.read_text(encoding="utf-8")
    assert "## Recent Handoff History" in md
    assert "Milestone 2" in md
    assert "Milestone 1" in md


@pytest.mark.parametrize(
    "bad_kwargs",
    [
        {"goal": "api_key=super-secret-value"},
        {"goal": "ghp_1234567890abcdefghij123456"},
        {"goal": "-----BEGIN OPENSSH PRIVATE KEY-----"},
        {"goal": "A" * 260},
        {"goal": "valid goal", "completed": ["bad\x00item"]},
        {"goal": "valid goal", "next_steps": ["password=hunter2"]},
        {"goal": "valid goal", "state_revision": True},
        {"goal": "valid goal", "state_revision": -1},
    ],
)
def test_validation_rejects_secrets_blobs_controls_and_bad_revisions(
    tmp_path: Path,
    bad_kwargs: dict[str, object],
) -> None:
    store = ProjectHandoffStore(tmp_path)
    with pytest.raises(ProjectHandoffError):
        store.save(**bad_kwargs)  # type: ignore[arg-type]


def test_path_traversal_and_symlinks_are_rejected(tmp_path: Path) -> None:
    store = ProjectHandoffStore(tmp_path)
    with pytest.raises(ProjectPathError):
        store.save(goal="escape", document_ref="../outside.FCStd")
    with pytest.raises(ProjectPathError):
        store.save(goal="escape", active_files=["../outside.FCStd"])

    docs_dir = tmp_path / "walter_docs"
    docs_dir.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    (docs_dir / "handoff.json").symlink_to(outside)

    with pytest.raises(ProjectHandoffError, match="non-symlink"):
        store.read()
    with pytest.raises(ProjectHandoffError, match="non-symlink"):
        store.save(goal="should fail")


def test_audit_and_live_revision_round_trip_and_legacy_compat(tmp_path: Path) -> None:
    store = ProjectHandoffStore(tmp_path)
    saved = store.save(
        goal="Track revision drift across large assembly audit.",
        document_ref="Assembly - Full.FCStd",
        state_revision=2899,
        audit_revision=2899,
        live_revision=2906,
        agent="walter",
    )

    assert saved["entry"]["audit_revision"] == 2899
    assert saved["entry"]["live_revision"] == 2906
    md = store.markdown_path.read_text(encoding="utf-8")
    assert "**Audit Revision:** `2899`" in md
    assert "**Live Revision:** `2906` (drifted: +7 rev since audit)" in md

    # Legacy v1 snapshot without audit_revision/live_revision still loads cleanly.
    legacy_dir = tmp_path / "legacy" / "walter_docs"
    legacy_dir.mkdir(parents=True)
    legacy_payload = {
        "version": 1,
        "current": {
            "id": "11111111-1111-4111-8111-111111111111",
            "updated_at": "2026-12-01T00:00:00Z",
            "document_ref": "Assembly.FCStd",
            "state_revision": 10,
            "agent": "walter",
            "goal": "Legacy handoff entry",
            "completed": [],
            "in_progress": None,
            "next_steps": [],
            "open_questions": [],
            "active_files": [],
        },
        "history": [],
    }
    (legacy_dir / "handoff.json").write_text(
        json.dumps(legacy_payload),
        encoding="utf-8",
    )
    legacy_store = ProjectHandoffStore(tmp_path / "legacy")
    read_back = legacy_store.read()
    assert read_back["has_handoff"] is True
    assert "audit_revision" not in read_back["current"]
    assert "Audit Revision" not in read_back["content"]


def test_memory_handoff_and_verification_use_lightweight_hello_or_explicit_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from walter_mcp import server as _srv
    from walter_mcp.tools.memory_audit import (
        append_project_memory,
        record_verification_result,
        save_project_handoff,
    )

    root = tmp_path / "proj"
    doc = root / "Assembly - Full.FCStd"
    root.mkdir(parents=True)
    doc.write_bytes(b"FCStd")

    calls: list[tuple[str, dict[str, object] | None]] = []

    class FakeClient:
        def call(
            self,
            method: str,
            params: dict[str, object] | None = None,
            *,
            timeout: float | None = None,
        ) -> dict[str, object]:
            del timeout
            calls.append((method, params))
            if method == "walter.hello":
                return {
                    "active_document": "Assembly_Full",
                    "active_document_file_path": str(doc),
                    "state_revision": 2906,
                }
            raise AssertionError(f"Unexpected heavy bridge call: {method}")

    monkeypatch.setattr(_srv, "client", FakeClient())

    # Without explicit path, uses lightweight walter.hello (never inspect_document).
    handoff = save_project_handoff(
        goal="Save handoff without full inspect",
        audit_revision=2899,
    )
    assert handoff["entry"]["audit_revision"] == 2899
    assert handoff["entry"]["live_revision"] == 2906
    assert [m for m, _ in calls] == ["walter.hello"]

    # With explicit project_dir/document_path, zero bridge calls are made.
    calls.clear()
    mem = append_project_memory(
        category="decision",
        content="Use M3 brass inserts in carriage.",
        document_path=str(doc),
    )
    ver = record_verification_result(
        check_type="geometry",
        status="warning",
        summary="Skipped heavy STEP node during quick check.",
        document_path=str(doc),
    )
    assert mem["project_dir"] == str(root)
    assert ver["document_ref"] == "Assembly - Full.FCStd"
    assert calls == []
