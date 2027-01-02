from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from knowledge.index import ensure_project_memory_scaffold
from walter_mcp.verification_log import VerificationLogError, VerificationLogStore


def test_verification_log_writes_json_matrix_and_history(tmp_path: Path) -> None:
    store = VerificationLogStore(tmp_path)
    first = store.append(
        check_type="geometry",
        status="fail",
        summary="Collision detected between plate and rib.",
        document_ref="01_parts/bracket.FCStd",
        part_ref="Body_Bracket",
        state_revision=3,
        source="auto:audit_geometry",
        metrics={"valid_geometry": True, "collision_count": 1},
        defects=[
            {
                "severity": "major",
                "target": "Body_Bracket vs Body_Rib",
                "message": "Interference",
                "measured": 0.42,
                "expected": "<= 0.05",
            }
        ],
    )
    second = store.append(
        check_type="geometry",
        status="pass",
        summary="Clean BOPCheck and zero interference.",
        document_ref="01_parts/bracket.FCStd",
        part_ref="Body_Bracket",
        state_revision=4,
        source="auto:audit_geometry",
        metrics={"valid_geometry": True, "collision_count": 0},
    )
    payload = json.loads(store.path.read_text(encoding="utf-8"))
    markdown = store.markdown_path.read_text(encoding="utf-8")
    read_back = store.read()

    assert payload["schema_version"] == 1
    assert len(payload["entries"]) == 2
    assert store.path == tmp_path / "walter_docs" / "verification.json"
    assert store.markdown_path == tmp_path / "walter_docs" / "VERIFICATION.md"
    if os.name != "nt":
        assert store.path.parent.stat().st_mode & 0o777 == 0o700
        assert store.path.stat().st_mode & 0o777 == 0o600
    assert "## Latest Verification Matrix" in markdown
    assert "## Verification History" in markdown
    assert "**PASS**" in markdown
    assert "rev 4" in markdown
    assert first["id"] in markdown
    assert second["id"] in markdown
    assert len(read_back["latest_by_target"]) == 1
    assert read_back["latest_by_target"][0]["id"] == second["id"]


def test_verification_log_dedupe_key_is_idempotent(tmp_path: Path) -> None:
    store = VerificationLogStore(tmp_path)
    first = store.append(
        check_type="fem",
        status="pass",
        summary="Static solve complete.",
        document_ref="05_fem/arm.FCStd",
        part_ref="Body_Arm",
        state_revision=7,
        source="auto:run_fem_analysis",
        metrics={"max_von_mises_mpa": 120.5},
        dedupe_key="job:fem-123",
    )
    duplicate = store.append(
        check_type="fem",
        status="pass",
        summary="Static solve complete.",
        document_ref="05_fem/arm.FCStd",
        part_ref="Body_Arm",
        state_revision=7,
        source="auto:run_fem_analysis",
        metrics={"max_von_mises_mpa": 120.5},
        dedupe_key="job:fem-123",
    )

    assert first["record_status"] == "recorded"
    assert duplicate["record_status"] == "already_recorded"
    assert duplicate["entry_id"] == first["entry_id"]
    assert store.read()["entry_count"] == 1


def test_verification_log_query_filters_and_paginates(tmp_path: Path) -> None:
    store = VerificationLogStore(tmp_path)
    store.append(
        check_type="geometry",
        status="pass",
        summary="Geometry ok.",
        document_ref="01_parts/a.FCStd",
        part_ref="PartA",
        state_revision=1,
    )
    store.append(
        check_type="dfm",
        status="warning",
        summary="Overhang warning on underside lip.",
        document_ref="01_parts/a.FCStd",
        part_ref="PartA",
        state_revision=2,
    )
    store.append(
        check_type="export",
        status="pass",
        summary="Verified STEP export.",
        document_ref="01_parts/b.FCStd",
        part_ref="PartB",
        state_revision=5,
    )

    filtered = store.query(
        check_types=["dfm"],
        statuses=["warning"],
        document_ref="01_parts/a.FCStd",
        part_ref="PartA",
        state_revision=2,
        contains="overhang",
    )
    assert filtered["total_count"] == 1
    assert filtered["entries"][0]["check_type"] == "dfm"

    paged = store.query(offset=1, limit=1)
    assert paged["total_count"] == 3
    assert paged["returned_count"] == 1

    with pytest.raises(VerificationLogError, match="limit"):
        store.query(limit=0)


def test_verification_log_rejects_secrets_base64_and_invalid_refs(
    tmp_path: Path,
) -> None:
    store = VerificationLogStore(tmp_path)

    with pytest.raises(VerificationLogError, match="secret"):
        store.append(
            check_type="custom",
            status="pass",
            summary="password = supersecret",
        )
    with pytest.raises(VerificationLogError, match="binary/image"):
        store.append(
            check_type="visual_qa",
            status="pass",
            summary="Visual check",
            metrics={"data_base64": "AAAA"},
        )
    with pytest.raises(VerificationLogError, match="binary/image"):
        store.append(
            check_type="visual_qa",
            status="pass",
            summary="A" * 300,
        )
    with pytest.raises(VerificationLogError, match="part_ref"):
        store.append(
            check_type="geometry",
            status="pass",
            summary="Ok",
            part_ref="../escape",
        )
    with pytest.raises(ValueError, match="document_ref"):
        store.append(
            check_type="geometry",
            status="pass",
            summary="Ok",
            document_ref="../escape.FCStd",
        )
    assert not store.path.exists()


def test_verification_log_rejects_symlink_and_enforces_size_limit(
    tmp_path: Path,
) -> None:
    docs_dir = tmp_path / "walter_docs"
    docs_dir.mkdir()
    target = tmp_path / "target.json"
    target.write_text("{}", encoding="utf-8")
    (docs_dir / "verification.json").symlink_to(target)

    with pytest.raises(VerificationLogError, match="must not be a symlink"):
        VerificationLogStore(tmp_path).read()

    clean_root = tmp_path / "clean"
    small_store = VerificationLogStore(clean_root, max_bytes=200)
    with pytest.raises(VerificationLogError, match="safety limit"):
        small_store.append(
            check_type="custom",
            status="pass",
            summary="x" * 180,
        )
    assert not small_store.path.exists()


def test_scaffold_creates_verification_files_and_skips_unsaved(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    assert ensure_project_memory_scaffold("") is None
    assert list(tmp_path.iterdir()) == []

    doc = tmp_path / "project" / "01_parts" / "Plate.FCStd"
    doc.parent.mkdir(parents=True)
    doc.write_bytes(b"saved")
    docs_dir = ensure_project_memory_scaffold(doc)

    assert docs_dir == tmp_path / "project" / "walter_docs"
    assert (docs_dir / "verification.json").is_file()
    assert (docs_dir / "VERIFICATION.md").is_file()
    assert (docs_dir / "decisions.json").is_file()
    assert (docs_dir / "DECISIONS.md").is_file()


def test_nested_non_standard_subfolder_auto_records_to_root_walter_docs(
    tmp_path: Path,
) -> None:
    from walter_mcp.tools._helpers import _auto_record_verification

    root = tmp_path / "machine"
    (root / "walter_docs").mkdir(parents=True)
    nested_doc = root / "Toolhead" / "Toolhead.FCStd"
    nested_doc.parent.mkdir(parents=True)
    nested_doc.write_bytes(b"saved")

    store = VerificationLogStore.for_document(nested_doc)
    assert store.root == root
    assert store.path == root / "walter_docs" / "verification.json"

    audit_result: dict[str, object] = {
        "file_path": str(nested_doc),
        "state_revision": 12,
    }
    _auto_record_verification(
        audit_result,
        check_type="geometry",
        status="pass",
        summary="Toolhead geometry audit passed.",
        part_ref="Body_Toolhead",
        source="auto:audit_geometry",
    )

    assert "verification_record_id" in audit_result
    assert not (nested_doc.parent / "walter_docs").exists()
    payload = json.loads((root / "walter_docs" / "verification.json").read_text("utf-8"))
    assert payload["entries"][-1]["document_ref"] == "Toolhead/Toolhead.FCStd"
    markdown = (root / "walter_docs" / "VERIFICATION.md").read_text("utf-8")
    assert "Toolhead/Toolhead.FCStd" in markdown
