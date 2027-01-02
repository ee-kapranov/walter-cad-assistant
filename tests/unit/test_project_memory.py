from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from knowledge.index import ensure_project_memory_scaffold
from walter_bridge.project import resolve_project_root
from walter_mcp.project_memory import ProjectMemoryError, ProjectMemoryStore


@pytest.mark.parametrize("subfolder", ["01_parts", "03_assemblies"])
def test_nested_cad_subfolders_resolve_to_one_project_root(
    tmp_path: Path,
    subfolder: str,
) -> None:
    root = tmp_path / "project"
    document = root / subfolder / "nested" / "PRJ-001.FCStd"
    document.parent.mkdir(parents=True)
    document.write_text("saved", encoding="utf-8")

    assert resolve_project_root(document) == root
    assert (root / "walter_docs").is_dir() is False


def test_project_memory_writes_json_and_groups_visible_markdown(
    tmp_path: Path,
) -> None:
    store = ProjectMemoryStore(tmp_path)
    project_entry = store.append(
        "decision",
        "Use 6061 aluminum and M4 fasteners.",
        document_ref="*",
    )
    file_entry = store.append(
        "constraint",
        "Keep the enclosure wall suitable for process load assumptions.",
        document_ref="01_parts/PRJ-001_Bracket.FCStd",
    )
    part_entry = store.append(
        "decision",
        "Use stainless inserts on the clamp bosses.",
        document_ref="01_parts/PRJ-001_Bracket.FCStd",
        part_ref="Body_Bracket/ClampBoss",
    )

    payload = json.loads(store.path.read_text(encoding="utf-8"))
    markdown = store.markdown_path.read_text(encoding="utf-8")
    memory = store.read()

    assert payload["schema_version"] == 2
    assert [entry["document_ref"] for entry in payload["entries"]] == [
        "*",
        "01_parts/PRJ-001_Bracket.FCStd",
        "01_parts/PRJ-001_Bracket.FCStd",
    ]
    assert [entry["part_ref"] for entry in payload["entries"]] == [
        "*",
        "*",
        "Body_Bracket/ClampBoss",
    ]
    assert "## Project-Wide Decisions" in markdown
    assert "## Per-File & Per-Part Decisions" in markdown
    assert "#### Part / Scope: `Body_Bracket/ClampBoss`" in markdown
    assert markdown.index(project_entry["content"]) < markdown.index(
        "### `01_parts/PRJ-001_Bracket.FCStd`"
    )
    assert file_entry["content"] in markdown
    assert part_entry["content"] in markdown
    assert memory["entry_count"] == 3
    assert store.path.parent == tmp_path / "walter_docs"
    assert store.path.name == "decisions.json"
    assert store.markdown_path.name == "DECISIONS.md"
    if os.name != "nt":
        assert store.path.parent.stat().st_mode & 0o777 == 0o700
        assert store.path.stat().st_mode & 0o777 == 0o600


def test_project_memory_part_ref_and_supersedes(tmp_path: Path) -> None:
    store = ProjectMemoryStore(tmp_path)
    original = store.append(
        "decision",
        "Use PETG for the mounting cradle.",
        document_ref="01_parts/cradle.FCStd",
        part_ref="Body001",
    )
    replacement = store.append(
        "decision",
        "Switch cradle material to ABS for thermal margin.",
        document_ref="01_parts/cradle.FCStd",
        part_ref="Body001",
        supersedes=original["entry_id"],
    )

    active = store.query(part_ref="Body001", status="active")
    superseded = store.query(part_ref="Body001", status="superseded")
    markdown = store.markdown_path.read_text(encoding="utf-8")

    assert active["total_count"] == 1
    assert active["entries"][0]["id"] == replacement["entry_id"]
    assert active["entries"][0]["supersedes"] == original["entry_id"]
    assert superseded["total_count"] == 1
    assert superseded["entries"][0]["id"] == original["entry_id"]
    assert "[superseded]" in markdown
    assert f"Supersedes: `{original['entry_id']}`" in markdown


def test_project_memory_reads_and_preserves_legacy_walter_store(
    tmp_path: Path,
) -> None:
    legacy_dir = tmp_path / ".walter"
    legacy_dir.mkdir()
    legacy_path = legacy_dir / "project_memory.json"
    legacy_entry = {
        "id": "11111111-1111-4111-8111-111111111111",
        "category": "decision",
        "content": "Legacy anodized finish agreement.",
        "created_at": "2026-12-01T00:00:00Z",
        "document_ref": "*",
    }
    legacy_path.write_text(
        json.dumps({"schema_version": 1, "entries": [legacy_entry]}),
        encoding="utf-8",
    )

    store = ProjectMemoryStore(tmp_path)
    read_legacy = store.read()
    assert read_legacy["exists"] is True
    assert read_legacy["legacy_source"] == str(legacy_path)
    assert read_legacy["entries"][0]["part_ref"] == "*"
    assert read_legacy["entries"][0]["status"] == "active"

    appended = store.append(
        "note",
        "Confirmed supplier lead time.",
        document_ref="01_parts/case.FCStd",
        part_ref="Case/Top",
    )
    assert legacy_path.exists()
    assert store.path.is_file()
    persisted = store.read()
    assert persisted["entry_count"] == 2
    assert "legacy_source" not in persisted
    assert {e["id"] for e in persisted["entries"]} == {
        legacy_entry["id"],
        appended["entry_id"],
    }


def test_project_memory_derives_file_reference_from_saved_document(
    tmp_path: Path,
) -> None:
    root = tmp_path / "project"
    document = root / "01_parts" / "PRJ-001.FCStd"
    document.parent.mkdir(parents=True)
    document.write_text("saved", encoding="utf-8")
    store = ProjectMemoryStore.for_document(document)

    entry = store.append(
        "decision",
        "Use countersunk M4 fasteners.",
        document_path=document,
    )

    assert entry["document_ref"] == "01_parts/PRJ-001.FCStd"
    assert store.root == root


def test_project_memory_uses_active_file_directory_instead_of_git_root(
    tmp_path: Path,
) -> None:
    root = tmp_path / "repository"
    (root / ".git").mkdir(parents=True)
    (root / ".walter").mkdir()
    document = root / "output" / "active.FCStd"
    document.parent.mkdir()
    document.write_text("saved", encoding="utf-8")

    store = ProjectMemoryStore.for_document(document)

    assert store.root == document.parent
    assert store.path == document.parent / "walter_docs" / "decisions.json"


@pytest.mark.parametrize(
    ("category", "content"),
    [
        ("unknown", "A durable fact"),
        ("decision", "   "),
        ("note", "password = hunter2"),
        ("note", "-----BEGIN OPENSSH PRIVATE KEY-----"),
        ("note", "token: ghp_" + "a" * 24),
        ("note", "Duplicate Body001 and Sketch002 from the live DAG."),
    ],
)
def test_project_memory_rejects_invalid_or_secret_content(
    tmp_path: Path,
    category: str,
    content: str,
) -> None:
    store = ProjectMemoryStore(tmp_path)

    with pytest.raises(ProjectMemoryError):
        store.append(category, content)

    assert not store.path.exists()


def test_project_memory_accepts_units_and_plain_english_terms(
    tmp_path: Path,
) -> None:
    store = ProjectMemoryStore(tmp_path)
    first = store.append(
        "constraint",
        "FDM with 0.4 mm nozzle, 1.2 mm minimum wall, 0.3 mm clearance, 45 deg overhang limit.",
    )
    second = store.append(
        "decision",
        "Use PETG for the main body and avoid sharp fillets in CNC pockets.",
    )

    markdown = store.markdown_path.read_text(encoding="utf-8")
    assert first["status"] == "appended"
    assert second["status"] == "appended"
    assert "0.4 mm nozzle" in markdown
    assert "main body" in markdown
    assert "CNC pockets" in markdown


@pytest.mark.parametrize(
    "document_ref",
    [
        "../outside.FCStd",
        "/absolute/part.FCStd",
        r"01_parts\part.FCStd",
        "01_parts/../../part.FCStd",
    ],
)
def test_project_memory_rejects_path_traversal(
    tmp_path: Path,
    document_ref: str,
) -> None:
    store = ProjectMemoryStore(tmp_path)

    with pytest.raises((ProjectMemoryError, ValueError), match="document_ref"):
        store.append("decision", "Use PETG.", document_ref=document_ref)

    assert not store.path.exists()


def test_project_memory_rejects_invalid_part_ref(tmp_path: Path) -> None:
    store = ProjectMemoryStore(tmp_path)
    for bad_ref in ("../body", "/abs", "a\\b", "a//b", "password=secret"):
        with pytest.raises(ProjectMemoryError, match="part_ref"):
            store.append("decision", "Use PETG.", part_ref=bad_ref)
    assert not store.path.exists()


def test_project_memory_enforces_size_limit(tmp_path: Path) -> None:
    store = ProjectMemoryStore(tmp_path, max_bytes=300, max_entry_characters=8_000)

    with pytest.raises(ProjectMemoryError, match="safety limit"):
        store.append("note", "x" * 200)

    assert not store.path.exists()


def test_project_memory_rejects_symlink_file(tmp_path: Path) -> None:
    memory_directory = tmp_path / "walter_docs"
    memory_directory.mkdir()
    target = tmp_path / "target.json"
    target.write_text("{}", encoding="utf-8")
    (memory_directory / "decisions.json").symlink_to(target)

    with pytest.raises(ProjectMemoryError, match="must not be a symlink"):
        ProjectMemoryStore(tmp_path).read()


def test_project_memory_query_filters_and_paginates_entries(tmp_path: Path) -> None:
    store = ProjectMemoryStore(tmp_path)
    store.append("decision", "Use PETG for the rover payload cradle.")
    store.append(
        "constraint",
        "Keep the walls suitable for the selected process assumptions.",
        document_ref="01_parts/cradle.FCStd",
        part_ref="Cradle/Wall",
    )
    store.append("decision", "Use M3 screws for the shell.")

    result = store.query(
        categories=["decision"],
        contains="M3",
        offset=0,
        limit=10,
    )
    per_file = store.query(document_ref="01_parts/cradle.FCStd")
    per_part = store.query(part_ref="Cradle/Wall")

    assert result["total_count"] == 1
    assert result["entries"][0]["content"] == "Use M3 screws for the shell."
    assert per_file["total_count"] == 1
    assert per_file["entries"][0]["document_ref"] == "01_parts/cradle.FCStd"
    assert per_part["total_count"] == 1
    assert per_part["entries"][0]["part_ref"] == "Cradle/Wall"

    with pytest.raises(ProjectMemoryError, match="limit"):
        store.query(limit=0)


def test_project_memory_rejects_unsaved_document_path(tmp_path: Path) -> None:
    store = ProjectMemoryStore(tmp_path)

    with pytest.raises((ProjectMemoryError, ValueError), match="saved project document"):
        store.append("decision", "Use PETG.", document_path="")
    with pytest.raises(ProjectMemoryError, match="saved project document"):
        ProjectMemoryStore.for_document("")

    assert not store.path.exists()


def test_saved_document_scaffolds_project_memory_without_lesson(tmp_path: Path) -> None:
    document = tmp_path / "project" / "00_master" / "Master.FCStd"
    document.parent.mkdir(parents=True)
    document.write_bytes(b"saved")

    memory_dir = ensure_project_memory_scaffold(document)

    assert memory_dir == document.parents[1] / "walter_docs"
    payload = json.loads((memory_dir / "decisions.json").read_text("utf-8"))
    assert payload == {"entries": [], "schema_version": 2}
    assert (memory_dir / "DECISIONS.md").read_text("utf-8").startswith(
        "# W.A.L.T.E.R. Project Decision Log"
    )
    verification_payload = json.loads(
        (memory_dir / "verification.json").read_text("utf-8")
    )
    assert verification_payload == {"entries": [], "schema_version": 1}
    assert (memory_dir / "VERIFICATION.md").read_text("utf-8").startswith(
        "# W.A.L.T.E.R. Verification Results"
    )
    if os.name != "nt":
        assert (memory_dir / "decisions.json").stat().st_mode & 0o777 == 0o600
        assert (memory_dir / "verification.json").stat().st_mode & 0o777 == 0o600


def test_project_memory_scaffold_is_shared_and_idempotent(tmp_path: Path) -> None:
    project_root = tmp_path / "project"
    documents = [
        project_root / "01_parts" / "Part.FCStd",
        project_root / "03_assemblies" / "Assembly.FCStd",
    ]
    for document in documents:
        document.parent.mkdir(parents=True)
        document.write_bytes(b"saved")

    first = ensure_project_memory_scaffold(documents[0])
    entry = ProjectMemoryStore(project_root).append(
        "decision",
        "Use a common datum strategy.",
    )
    second = ensure_project_memory_scaffold(documents[1])
    entries = json.loads(
        (second / "decisions.json").read_text("utf-8")
    )["entries"]

    assert first == second == project_root / "walter_docs"
    assert [item["id"] for item in entries] == [entry["id"]]
    assert entry["content"] in (second / "DECISIONS.md").read_text("utf-8")


def test_unsaved_document_scaffold_touches_no_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)

    assert ensure_project_memory_scaffold("") is None
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("marker", ["walter_docs", "00_master", "03_assemblies"])
def test_non_standard_subfolder_resolves_to_project_root(
    tmp_path: Path,
    marker: str,
) -> None:
    root = tmp_path / "printer_project"
    (root / marker).mkdir(parents=True)
    document = root / "Toolhead" / "Toolhead.FCStd"
    document.parent.mkdir(parents=True)
    document.write_text("saved", encoding="utf-8")

    assert resolve_project_root(document) == root
    assert not (document.parent / "walter_docs").exists()


def test_git_only_root_requires_project_rooted_flag(tmp_path: Path) -> None:
    root = tmp_path / "git_only_project"
    (root / ".git").mkdir(parents=True)
    document = root / "Toolhead" / "Toolhead.FCStd"
    document.parent.mkdir(parents=True)
    document.write_text("saved", encoding="utf-8")

    assert resolve_project_root(document) == document.parent
    assert resolve_project_root(document, project_rooted=True) == root


def test_project_memory_append_many_is_atomic_and_supports_supersedes(
    tmp_path: Path,
) -> None:
    store = ProjectMemoryStore(tmp_path)
    initial = store.append(
        "decision",
        "Initial frame material choice.",
        document_ref="01_parts/Frame.FCStd",
    )

    batch = store.append_many(
        [
            {
                "category": "constraint",
                "content": "Keep extrusion clearances nominal for assembly.",
            },
            {
                "category": "decision",
                "content": "Upgrade frame material to anodized aluminum.",
                "document_ref": "01_parts/Frame.FCStd",
                "supersedes": initial["entry_id"],
            },
            {
                "category": "workflow",
                "content": "Audit COTS STEP assemblies in isolation.",
                "part_ref": "Toolhead_COTS_STEP",
            },
        ],
        default_document_ref="*",
    )

    assert batch["status"] == "appended"
    assert batch["appended_count"] == 3
    assert len(batch["entry_ids"]) == 3
    all_entries = store.read()["entries"]
    assert len(all_entries) == 4
    assert all_entries[0]["status"] == "superseded"
    markdown = store.markdown_path.read_text(encoding="utf-8")
    assert "Upgrade frame material to anodized aluminum." in markdown
    assert "Audit COTS STEP assemblies in isolation." in markdown

    # Invalid item rolls back the entire batch without writing
    with pytest.raises(ProjectMemoryError):
        store.append_many(
            [
                {"category": "note", "content": "Valid note that must not persist."},
                {"category": "decision", "content": "api_key=sk-1234567890abcdefghijklmnop"},
            ]
        )
    assert len(store.read()["entries"]) == 4

    with pytest.raises(ProjectMemoryError, match="at least 1"):
        store.append_many([])


def test_append_project_memory_tool_batch_and_single_backward_compat(
    tmp_path: Path,
) -> None:
    from walter_mcp.schemas import ProjectMemoryEntryInput
    from walter_mcp.tools.memory_audit import append_project_memory

    (tmp_path / "walter_docs").mkdir()
    single = append_project_memory(
        category="note",
        content="Single backward-compatible entry.",
        project_dir=str(tmp_path),
    )
    assert single["status"] == "appended"
    assert single["entry_id"]

    batch = append_project_memory(
        entries=[
            ProjectMemoryEntryInput(
                category="decision",
                content="Migrated legacy decision one.",
            ),
            ProjectMemoryEntryInput(
                category="preference",
                content="Migrated legacy preference two.",
                part_ref="Toolhead",
            ),
        ],
        project_dir=str(tmp_path),
    )
    assert batch["status"] == "appended"
    assert batch["appended_count"] == 2
    assert len(ProjectMemoryStore(tmp_path).read()["entries"]) == 3

    with pytest.raises(ProjectMemoryError, match="not both"):
        append_project_memory(
            category="note",
            content="Ambiguous call.",
            entries=[ProjectMemoryEntryInput(category="note", content="Other")],
            project_dir=str(tmp_path),
        )

    with pytest.raises(ProjectMemoryError, match="required"):
        append_project_memory(project_dir=str(tmp_path))
