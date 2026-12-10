from __future__ import annotations

from pathlib import Path

import pytest

from walter_mcp.project_memory import ProjectMemoryError, ProjectMemoryStore


def test_project_memory_reads_non_mutatingly_and_appends_transferable_markdown(
    tmp_path: Path,
) -> None:
    store = ProjectMemoryStore(tmp_path)

    initial = store.read()
    assert initial["exists"] is False
    assert initial["path"] == str(tmp_path / ".walter" / "project-memory.md")
    assert initial["entry_count"] == 0
    assert initial["content"] == ""
    assert not store.path.exists()
    assert store.query()["exists"] is False
    assert not tmp_path.joinpath(".walter").exists()

    first = store.append("decision", "Use 6061 aluminum and M4 fasteners.")
    store.append("constraint", "Keep the enclosure height below 30 mm.")
    memory = store.read()

    assert first["status"] == "appended"
    assert memory["exists"] is True
    assert memory["entry_count"] == 2
    assert memory["path"].startswith(str(tmp_path))
    assert "# W.A.L.T.E.R. Project Memory" in memory["content"]
    assert "## " in memory["content"]
    assert "| decision" in memory["content"]
    assert "6061 aluminum" in memory["content"]
    assert "enclosure height below 30 mm" in memory["content"]
    assert store.path.stat().st_mode & 0o777 == 0o644


@pytest.mark.parametrize(
    ("category", "content"),
    [
        ("unknown", "A durable fact"),
        ("decision", "   "),
        ("note", "password = hunter2"),
        ("note", "-----BEGIN OPENSSH PRIVATE KEY-----"),
        ("note", "token: ghp_" + "a" * 24),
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


def test_project_memory_enforces_size_limit(tmp_path: Path) -> None:
    store = ProjectMemoryStore(tmp_path, max_bytes=300, max_entry_characters=8_000)

    store.read()
    with pytest.raises(ProjectMemoryError, match="safety limit"):
        store.append("note", "x" * 200)

    assert not store.path.exists()


def test_project_memory_rejects_symlink_file(tmp_path: Path) -> None:
    memory_directory = tmp_path / ".walter"
    memory_directory.mkdir()
    target = tmp_path / "target.md"
    target.write_text("safe target", encoding="utf-8")
    (memory_directory / "project-memory.md").symlink_to(target)

    store = ProjectMemoryStore(tmp_path)
    with pytest.raises(ProjectMemoryError, match="must not be a symlink"):
        store.read()


def test_project_memory_query_filters_and_paginates_entries(tmp_path: Path) -> None:
    store = ProjectMemoryStore(tmp_path)
    store.append("decision", "Use PETG for the rover payload cradle.")
    store.append("constraint", "Maintain 1.2 mm minimum walls.")
    store.append("decision", "Use M3 screws for the shell.")

    result = store.query(
        categories=["decision"],
        contains="M3",
        offset=0,
        limit=10,
    )

    assert result["total_count"] == 1
    assert result["returned_count"] == 1
    assert result["entries"][0]["category"] == "decision"
    assert result["entries"][0]["content"] == "Use M3 screws for the shell."

    with pytest.raises(ProjectMemoryError, match="limit"):
        store.query(limit=0)
