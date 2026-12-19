from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import pytest

from knowledge.index import (
    CATEGORIES,
    MANUFACTURING_PROFILES_PATH,
    PROCESSES,
    PROFILE_FIELDS,
    EngineeringKnowledgeError,
    EngineeringKnowledgeIndex,
    load_manufacturing_profiles,
)


def test_manufacturing_profiles_match_exact_schema() -> None:
    entries = load_manufacturing_profiles()
    assert len({entry["id"] for entry in entries}) == len(entries)
    assert all(set(entry) == PROFILE_FIELDS for entry in entries)
    assert all(entry["process"] in PROCESSES for entry in entries)
    assert all(entry["category"] in CATEGORIES for entry in entries)
    assert all(entry["version"] >= 1 for entry in entries)
    assert {
        size
        for entry in entries
        for size in ("M2", "M3", "M4", "M5", "M6")
        if size in entry["title"]
    } == {"M2", "M3", "M4", "M5", "M6"}
    assert {"SendCutSend", "JLCPCB"}.issubset(
        {entry["vendor_or_printer"] for entry in entries}
    )

    for entry in entries:
        assert "values" in entry and entry["values"]
        assert all(isinstance(value, (int, float)) for value in entry["values"].values())


def test_manufacturing_profile_validation_rejects_unknown_fields(
    tmp_path: Path,
) -> None:
    raw = json.loads(MANUFACTURING_PROFILES_PATH.read_text(encoding="utf-8"))
    raw[0]["unexpected"] = 1
    path = tmp_path / "profiles.json"
    path.write_text(json.dumps(raw), encoding="utf-8")

    with pytest.raises(EngineeringKnowledgeError, match="unexpected"):
        load_manufacturing_profiles(path)


def test_fts5_search_returns_exact_structured_provenance(tmp_path: Path) -> None:
    with EngineeringKnowledgeIndex(
        lessons_path=tmp_path / "walter-cad" / "lessons_learned.json"
    ) as index:
        profile = index.search(
            "M3 heat set tapped clearance",
            process="fdm",
            category="fasteners",
            limit=5,
        )[0]
        anti_pattern = index.search("PLA sustained load creep", process="fdm")[0]

    assert profile["kind"] == "manufacturing_profile"
    assert profile["source_file"] == "knowledge/manufacturing_profiles.json"
    assert profile["entry_id"] == "fdm-iso-m3-fastener-baseline"
    assert profile["version"] == 1
    assert profile["data"]["values"]["clearance_hole_diameter_mm"] == 3.4
    assert anti_pattern["kind"] == "anti_pattern"
    assert anti_pattern["source_file"] == "knowledge/anti_patterns.json"
    assert anti_pattern["entry_id"] == "fdm-pla-sustained-load-creep"
    assert anti_pattern["version"] == 1
    assert anti_pattern["data"]["recommended_default"]


@pytest.mark.parametrize(
    ("query", "expected_id"),
    [
        (
            "countersunk M5 flat L bracket FDM",
            "fdm-bracket-thin-double-rib-countersink",
        ),
        (
            "L bracket upright bend crease print Z layers",
            "fdm-l-bracket-xy-orientation",
        ),
        (
            "monolithic XYZ corner [1 1 1] tetrahedral gussets",
            "fdm-three-way-corner-orientation",
        ),
        (
            "2020 extrusion wrap around socket 4 screw L bracket",
            "fdm-extrusion-wraparound-socket",
        ),
        (
            "PLA bolted clamping preload creep compression limiter",
            "fdm-pla-sustained-load-creep",
        ),
    ],
)
def test_fts5_bracket_rules_return_exact_provenance(
    tmp_path: Path,
    query: str,
    expected_id: str,
) -> None:
    with EngineeringKnowledgeIndex(
        lessons_path=tmp_path / "walter-cad" / "lessons_learned.json"
    ) as index:
        results = index.search(query, process="fdm", limit=10)

    match = next(item for item in results if item["entry_id"] == expected_id)
    assert match["kind"] == "anti_pattern"
    assert match["source_file"] == "knowledge/anti_patterns.json"
    assert match["version"] == 1
    assert match["data"]["id"] == expected_id
    assert match["data"]["recommended_default"]


def test_lesson_persistence_is_atomic_private_and_reloadable(tmp_path: Path) -> None:
    lessons_path = tmp_path / "walter-cad" / "lessons_learned.json"
    with EngineeringKnowledgeIndex(lessons_path=lessons_path) as index:
        recorded = index.record_lesson(
            "Nylon M3 insert trial",
            "fdm",
            "Nylon",
            "Use a 4.1 mm hole for this printer after a 205 C insertion trial.",
            ["m3", "heat-set", "nylon"],
        )

    assert recorded["source_file"] == str(lessons_path.resolve())
    assert recorded["kind"] == "lesson"
    assert lessons_path.exists()
    assert list(lessons_path.parent.glob(".lessons_learned.*")) == []
    if os.name != "nt":
        assert lessons_path.stat().st_mode & 0o777 == 0o600
        assert lessons_path.parent.stat().st_mode & 0o777 == 0o700

    with EngineeringKnowledgeIndex(lessons_path=lessons_path) as reloaded:
        matches = reloaded.search("205 C insertion trial", process="fdm")

    assert matches[0]["entry_id"] == recorded["entry_id"]
    assert matches[0]["version"] == 1
    assert matches[0]["source_file"] == str(lessons_path.resolve())
    assert matches[0]["data"] == recorded["data"]


def test_lesson_validation_happens_before_creating_storage(tmp_path: Path) -> None:
    lessons_path = tmp_path / "walter-cad" / "lessons_learned.json"
    with (
        EngineeringKnowledgeIndex(lessons_path=lessons_path) as index,
        pytest.raises(EngineeringKnowledgeError, match="process"),
    ):
        index.record_lesson("Bad process", "laser", "steel", "Not valid")

    assert not lessons_path.exists()


def test_mcp_knowledge_tools_have_exact_profiles_and_no_orphans() -> None:
    from walter_mcp.server import server
    from walter_mcp.toolsets import resolve_toolsets, toolset_membership

    membership = toolset_membership()
    knowledge_tools = {"search_engineering_knowledge", "record_engineering_lesson"}
    assert knowledge_tools.issubset(set(membership["core"]))
    assert knowledge_tools.issubset(set(membership["local"]))
    assert len(membership["local"]) == 16
    assert "get_background_job_status" not in membership["local"]
    assert "cancel_background_job" not in membership["local"]

    registered = {tool.name for tool in asyncio.run(server.list_tools())}
    assert registered == resolve_toolsets("all")
    orphaned = registered - set().union(*(set(items) for items in membership.values()))
    assert orphaned == set()


def test_design_alignment_consults_local_knowledge_without_blurring_ownership() -> None:
    alignment = (
        Path(__file__).resolve().parents[2]
        / "skills"
        / "walter-design-alignment"
        / "SKILL.md"
    ).read_text(encoding="utf-8")

    assert "`search_engineering_knowledge`" in alignment
    assert "exact provenance" in alignment
    assert alignment.index("`search_engineering_knowledge`") < alignment.index(
        "3. **Compact plan and sign-off.**"
    )
