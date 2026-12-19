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
    assert (root / ".walter").is_dir() is False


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

    payload = json.loads(store.path.read_text(encoding="utf-8"))
    markdown = store.markdown_path.read_text(encoding="utf-8")
    memory = store.read()

    assert payload["schema_version"] == 1
    assert [entry["document_ref"] for entry in payload["entries"]] == [
        "*",
        "01_parts/PRJ-001_Bracket.FCStd",
    ]
    assert "## Project-Wide Decisions" in markdown
    assert "## Per-File Decisions" in markdown
    assert markdown.index(project_entry["content"]) < markdown.index(
        "### `01_parts/PRJ-001_Bracket.FCStd`"
    )
    assert file_entry["content"] in markdown
    assert memory["entry_count"] == 2
    assert store.path.parent == tmp_path / ".walter"
    if os.name != "nt":
        assert store.path.parent.stat().st_mode & 0o777 == 0o700
        assert store.path.stat().st_mode & 0o777 == 0o600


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
    assert store.path == document.parent / ".walter" / "project_memory.json"


@pytest.mark.parametrize(
    ("category", "content"),
    [
        ("unknown", "A durable fact"),
        ("decision", "   "),
        ("note", "password = hunter2"),
        ("note", "-----BEGIN OPENSSH PRIVATE KEY-----"),
        ("note", "token: ghp_" + "a" * 24),
        ("constraint", "Maintain a 1.2 mm minimum wall."),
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


def test_project_memory_enforces_size_limit(tmp_path: Path) -> None:
    store = ProjectMemoryStore(tmp_path, max_bytes=300, max_entry_characters=8_000)

    with pytest.raises(ProjectMemoryError, match="safety limit"):
        store.append("note", "x" * 200)

    assert not store.path.exists()


def test_project_memory_rejects_symlink_file(tmp_path: Path) -> None:
    memory_directory = tmp_path / ".walter"
    memory_directory.mkdir()
    target = tmp_path / "target.json"
    target.write_text("{}", encoding="utf-8")
    (memory_directory / "project_memory.json").symlink_to(target)

    with pytest.raises(ProjectMemoryError, match="must not be a symlink"):
        ProjectMemoryStore(tmp_path).read()


def test_project_memory_query_filters_and_paginates_entries(tmp_path: Path) -> None:
    store = ProjectMemoryStore(tmp_path)
    store.append("decision", "Use PETG for the rover payload cradle.")
    store.append(
        "constraint",
        "Keep the walls suitable for the selected process assumptions.",
        document_ref="01_parts/cradle.FCStd",
    )
    store.append("decision", "Use M3 screws for the shell.")

    result = store.query(
        categories=["decision"],
        contains="M3",
        offset=0,
        limit=10,
    )
    per_file = store.query(document_ref="01_parts/cradle.FCStd")

    assert result["total_count"] == 1
    assert result["entries"][0]["content"] == "Use M3 screws for the shell."
    assert per_file["total_count"] == 1
    assert per_file["entries"][0]["document_ref"] == "01_parts/cradle.FCStd"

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

    assert memory_dir == document.parents[1] / ".walter"
    payload = json.loads((memory_dir / "project_memory.json").read_text("utf-8"))
    assert payload == {"entries": [], "schema_version": 1}
    assert (memory_dir / "MEMORY.md").read_text("utf-8").startswith(
        "# W.A.L.T.E.R. Project Memory"
    )
    if os.name != "nt":
        assert (memory_dir / "project_memory.json").stat().st_mode & 0o777 == 0o600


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
        (second / "project_memory.json").read_text("utf-8")
    )["entries"]

    assert first == second == project_root / ".walter"
    assert [item["id"] for item in entries] == [entry["id"]]
    assert entry["content"] in (second / "MEMORY.md").read_text("utf-8")


def test_unsaved_document_scaffold_touches_no_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)

    assert ensure_project_memory_scaffold("") is None
    assert list(tmp_path.iterdir()) == []
