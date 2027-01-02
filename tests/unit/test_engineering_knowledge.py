from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import pytest

from knowledge.index import (
    CATEGORIES,
    GOLDEN_RECIPE_FIELDS,
    GOLDEN_RECIPES_PATH,
    MANUFACTURING_PROFILES_PATH,
    PROCESSES,
    PROFILE_FIELDS,
    EngineeringKnowledgeError,
    EngineeringKnowledgeIndex,
    load_golden_recipes,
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
        for size in ("M2", "M3", "M4", "M5", "M6", "M8", "M10")
        if size in entry["title"]
    } == {"M2", "M3", "M4", "M5", "M6", "M8", "M10"}
    vendors = {entry["vendor_or_printer"] for entry in entries}
    assert {
        "SendCutSend",
        "Xometry Europe",
        "Laserhub EU",
        "UA Workshop (DSTU/ISO)",
        "Prusa Research (EU)",
    }.issubset(vendors)
    raw_text = MANUFACTURING_PROFILES_PATH.read_text(encoding="utf-8").casefold()
    assert "jlcpcb" not in raw_text
    assert "pcbway" not in raw_text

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


def test_fts5_flat_25d_single_sketch_rule_returns_exact_provenance(
    tmp_path: Path,
) -> None:
    with EngineeringKnowledgeIndex(
        lessons_path=tmp_path / "walter-cad" / "lessons_learned.json"
    ) as index:
        results = index.search(
            "flat disc washer two sketches Pad Pocket TNP",
            process="general",
            limit=10,
        )

    match = next(
        item
        for item in results
        if item["entry_id"] == "general-flat-25d-redundant-sketch-pocket"
    )
    assert match["kind"] == "anti_pattern"
    assert match["source_file"] == "knowledge/anti_patterns.json"
    assert match["version"] == 1
    assert match["data"]["id"] == "general-flat-25d-redundant-sketch-pocket"
    assert "TNP" in match["data"]["recommended_default"]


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


def test_project_memory_and_markdown_are_retrievable_with_provenance(
    tmp_path: Path,
) -> None:
    from walter_mcp.project_memory import ProjectMemoryStore
    from walter_mcp.verification_log import VerificationLogStore

    project_root = tmp_path / "project"
    project_root.mkdir()
    store = ProjectMemoryStore(project_root)
    recorded = store.append(
        "decision",
        "Use satin anodized 6061 aluminum for the enclosure.",
        document_ref="01_parts/enclosure.FCStd",
        part_ref="Body_Enclosure",
    )
    verification_store = VerificationLogStore(project_root)
    verified = verification_store.append(
        check_type="geometry",
        status="pass",
        summary="BOPCheck passed with zero interference.",
        document_ref="01_parts/enclosure.FCStd",
        part_ref="Body_Enclosure",
        state_revision=5,
        source="auto:audit_geometry",
    )
    notes_dir = project_root / "walter_docs"
    notes_dir.mkdir(exist_ok=True)
    (notes_dir / "notes.md").write_text(
        "# Supplier note\nThe approved anodizer requires masking coupons.\n",
        encoding="utf-8",
    )
    from walter_mcp.project_handoff import ProjectHandoffStore

    handoff_store = ProjectHandoffStore(project_root)
    handoff_saved = handoff_store.save(
        goal="Resume bracket gusset rib optimization",
        document_ref="01_parts/enclosure.FCStd",
        state_revision=9,
        agent="gemini-cli",
    )

    with EngineeringKnowledgeIndex(
        project_dir=project_root,
        scope="project",
    ) as index:
        memory = index.search("satin anodized 6061 enclosure")
        verification = index.search("BOPCheck interference")
        handoff = index.search("gusset rib optimization")
        document = index.search("approved anodizer masking coupons")
        generated = index.search("Canonical data lives in walter_docs")

    assert memory[0]["kind"] == "project_memory"
    assert memory[0]["entry_id"] == recorded["entry_id"]
    assert memory[0]["document_ref"] == "01_parts/enclosure.FCStd"
    assert memory[0]["source_file"] == str(store.path)
    assert verification[0]["kind"] == "verification_result"
    assert verification[0]["entry_id"] == verified["entry_id"]
    assert verification[0]["source_file"] == str(verification_store.path)
    assert handoff[0]["kind"] == "project_handoff"
    assert handoff[0]["entry_id"] == handoff_saved["entry"]["id"]
    assert handoff[0]["source_file"] == str(handoff_store.path)
    assert document[0]["kind"] == "project_doc"
    assert document[0]["source_file"].endswith("notes.md")
    assert all(
        Path(item["source_file"]).name
        not in {"MEMORY.md", "DECISIONS.md", "VERIFICATION.md", "HANDOFF.md"}
        for item in generated
    )


def test_project_lesson_recording_uses_visible_document_memory(tmp_path: Path) -> None:
    project_root = tmp_path / "project"
    project_root.mkdir()

    with EngineeringKnowledgeIndex(
        project_dir=project_root,
        scope="project",
    ) as index:
        recorded = index.record_lesson(
            "Bracket wall trial",
            "fdm",
            "PETG",
            "A reinforced wall survived the clamp load.",
            ["petg", "wall"],
            document_ref="01_parts/bracket.FCStd",
        )
        matches = index.search("clamp load PETG")

    assert recorded["kind"] == "project_memory"
    assert recorded["document_ref"] == "01_parts/bracket.FCStd"
    assert matches[0]["kind"] == "project_memory"
    assert matches[0]["source_file"].endswith("walter_docs/decisions.json")


def test_project_memory_results_rank_ahead_of_global_matches(tmp_path: Path) -> None:
    from walter_mcp.project_memory import ProjectMemoryStore

    global_lessons = tmp_path / "lessons_learned.json"
    global_lessons.write_text(
        json.dumps(
            [
                {
                    "id": "11111111-1111-4111-8111-111111111111",
                    "title": "Global PETG lesson",
                    "process": "fdm",
                    "material": "PETG",
                    "lesson": "Use PETG for durable enclosure work.",
                    "tags": ["petg"],
                    "version": 1,
                    "created_at": "2026-12-18T00:00:00Z",
                }
            ]
        ),
        encoding="utf-8",
    )
    project_root = tmp_path / "project"
    ProjectMemoryStore(project_root).append(
        "decision",
        "Use PETG for this enclosure because service support is available.",
    )

    with EngineeringKnowledgeIndex(
        lessons_path=global_lessons,
        project_dir=project_root,
        scope="project",
    ) as index:
        matches = index.search("PETG enclosure")

    assert matches[0]["kind"] == "project_memory"
    assert {match["kind"] for match in matches} >= {"project_memory", "lesson"}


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
    assert {
        "search_engineering_knowledge",
        "record_engineering_lesson",
    }.issubset(set(membership["core"]))
    assert "search_engineering_knowledge" in membership["local"]
    assert "record_engineering_lesson" not in membership["local"]
    assert "create_document" in membership["local"]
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


def test_golden_recipes_match_exact_schema() -> None:
    root = Path(__file__).resolve().parents[2]
    recipes = load_golden_recipes()
    assert 12 <= len(recipes) <= 15
    assert len(recipes) == 14
    assert len({entry["id"] for entry in recipes}) == len(recipes)
    assert all(set(entry) == GOLDEN_RECIPE_FIELDS for entry in recipes)
    assert all(entry["process"] in PROCESSES for entry in recipes)
    assert all(entry["category"] in CATEGORIES for entry in recipes)
    assert all(entry["version"] >= 1 for entry in recipes)

    registry = json.loads(
        (root / "walter_tools" / "registry.json").read_text(encoding="utf-8")
    )
    reusable_tool_ids = {tool["id"] for tool in registry["tools"]}
    from walter_mcp.toolsets import resolve_toolsets

    mcp_tool_names = resolve_toolsets("all")
    known_tools = reusable_tool_ids | mcp_tool_names

    for entry in recipes:
        assert entry["parameters"]
        assert entry["workflow"]
        assert entry["tools"]
        assert entry["tags"]
        assert set(entry["tools"]).issubset(known_tools), (
            f"Recipe {entry['id']!r} references unknown tools: "
            f"{sorted(set(entry['tools']) - known_tools)}"
        )


def test_golden_recipe_validation_rejects_invalid_fields(tmp_path: Path) -> None:
    raw = json.loads(GOLDEN_RECIPES_PATH.read_text(encoding="utf-8"))
    raw[0]["unexpected"] = 1
    bad_field_path = tmp_path / "recipes_unexpected.json"
    bad_field_path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(EngineeringKnowledgeError, match="unexpected"):
        load_golden_recipes(bad_field_path)

    raw_non_finite = json.loads(GOLDEN_RECIPES_PATH.read_text(encoding="utf-8"))
    raw_non_finite[0]["parameters"]["bad"] = float("nan")
    bad_num_path = tmp_path / "recipes_nan.json"
    bad_num_path.write_text(
        json.dumps(raw_non_finite, allow_nan=True), encoding="utf-8"
    )
    with pytest.raises(EngineeringKnowledgeError, match="finite"):
        load_golden_recipes(bad_num_path)

    with (
        EngineeringKnowledgeIndex(
            lessons_path=tmp_path / "walter-cad" / "lessons_learned.json"
        ) as index,
        pytest.raises(EngineeringKnowledgeError, match="kind must be one of"),
    ):
        index.search("heat-set insert", kind="unknown")


def test_fts5_golden_recipes_and_knowledge_card_queries(tmp_path: Path) -> None:
    with EngineeringKnowledgeIndex(
        lessons_path=tmp_path / "walter-cad" / "lessons_learned.json"
    ) as index:
        insert_hit = index.search(
            "heat-set insert M3",
            kind="golden_recipe",
            limit=5,
        )[0]
        stl_recipe = index.search(
            "STL slice",
            kind="golden_recipe",
            limit=5,
        )[0]
        stl_card = index.search(
            "STL slice",
            kind="knowledge_card",
            limit=5,
        )[0]
        stl_all = index.search("STL slice", limit=10)
        skeleton_hit = index.search(
            "skeleton assembly",
            kind="golden_recipe",
            limit=5,
        )[0]
        helix_hit = index.search(
            "printed helix thread",
            kind="golden_recipe",
            limit=5,
        )[0]
        bridge_hit = index.search(
            "sacrificial bridge",
            kind="golden_recipe",
            limit=5,
        )[0]
        fit_hit = index.search(
            "PLA PETG ABS clearance",
            kind="golden_recipe",
            limit=5,
        )[0]

    assert insert_hit["entry_id"] == "fdm-heat-set-inserts-m2-m6"
    assert insert_hit["kind"] == "golden_recipe"
    assert insert_hit["source_file"] == "knowledge/golden_recipes.json"

    assert stl_recipe["entry_id"] == "fdm-stl-3mf-slice-qa-vs-orcaslicer"
    assert stl_recipe["kind"] == "golden_recipe"
    assert stl_recipe["source_file"] == "knowledge/golden_recipes.json"

    assert stl_card["entry_id"] == "fdm-stl-slice-qa"
    assert stl_card["kind"] == "knowledge_card"
    assert stl_card["source_file"] == "knowledge/fdm_stl_slice_qa.md"

    assert {"golden_recipe", "knowledge_card"}.issubset(
        {item["kind"] for item in stl_all}
    )

    assert skeleton_hit["entry_id"] == "general-skeleton-assembly-00-master"
    assert skeleton_hit["source_file"] == "knowledge/golden_recipes.json"
    assert helix_hit["entry_id"] == "fdm-printed-helix-threads"
    assert bridge_hit["entry_id"] in {
        "fdm-sacrificial-bridges-and-teardrop-holes",
        "fdm-captive-nut-pockets-and-sacrificial-bridges",
    }
    assert fit_hit["entry_id"] == "fdm-fit-clearances-pla-petg-abs"


def test_mcp_search_engineering_knowledge_exposes_kind_filter() -> None:
    from walter_mcp.server import server
    from walter_mcp.toolsets import toolset_membership

    tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}
    schema = tools["search_engineering_knowledge"].input_schema
    assert schema["required"] == ["query"]
    kind_prop = schema["properties"]["kind"]
    assert "golden_recipe" in json.dumps(kind_prop)
    assert "knowledge_card" in json.dumps(kind_prop)
    assert len(toolset_membership()["local"]) == 16


def test_skills_reference_golden_recipes_without_duplicating_tables() -> None:
    root = Path(__file__).resolve().parents[2]
    dfm_skill = (root / "skills" / "walter-analysis-dfm" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    modeling_skill = (
        root / "skills" / "walter-native-modeling" / "SKILL.md"
    ).read_text(encoding="utf-8")

    for text in (dfm_skill, modeling_skill):
        assert "search_engineering_knowledge" in text
        assert "golden_recipe" in text
        for forbidden_table_value in (
            "ruthex",
            "4.0x6.7",
            "sacrificial_bridge_mm",
            "turn_gap_mm",
        ):
            assert forbidden_table_value not in text.casefold()


def test_expanded_processes_categories_and_markdown_fts5(tmp_path: Path) -> None:
    expected_processes = {
        "fdm",
        "cnc",
        "sheetmetal",
        "sla",
        "mjf",
        "injection_molding",
        "finishing",
        "general",
    }
    expected_categories = {
        "clearance",
        "fasteners",
        "wall_thickness",
        "bend_rules",
        "surface",
        "materials",
        "tolerances_fits",
        "overhangs_bridging",
        "draft_molding",
        "coating_finishing",
    }
    assert expected_processes == PROCESSES
    assert expected_categories == CATEGORIES

    with EngineeringKnowledgeIndex(
        lessons_path=tmp_path / "walter-cad" / "lessons_learned.json"
    ) as index:
        sla_results = index.search("drain vent hole resin", process="sla", limit=5)
        mjf_results = index.search("PA12 escape hole powder", process="mjf", limit=5)
        molding_results = index.search(
            "draft angle sink mark rib", process="injection_molding", limit=5
        )
        finishing_results = index.search(
            "anodizing powder coat buildup", process="finishing", limit=5
        )
        material_results = index.search(
            "6061-T6 youngs modulus yield",
            process="general",
            category="materials",
            limit=5,
        )
        fit_results = index.search(
            "ISO 286 H7 k6 bearing",
            process="cnc",
            category="tolerances_fits",
            limit=5,
        )
        md_domain = index.search("poka-yoke mistake-proofing", limit=5)
        md_ref = index.search("FreeCAD TNP-Safe Anchor Strategy", limit=5)
        mixed_priority = index.search("anodize powder coat", process="finishing", limit=10)

    assert sla_results and sla_results[0]["kind"] in {"manufacturing_profile", "anti_pattern"}
    assert mjf_results and mjf_results[0]["kind"] in {"manufacturing_profile", "anti_pattern"}
    assert molding_results and molding_results[0]["kind"] in {
        "manufacturing_profile",
        "anti_pattern",
    }
    assert finishing_results and finishing_results[0]["kind"] in {
        "manufacturing_profile",
        "anti_pattern",
    }
    assert material_results[0]["entry_id"] == "material-al-6061-t6-fem"
    assert fit_results[0]["entry_id"] == "cnc-iso286-bearing-and-dowel-fits"

    assert any(
        item["kind"] == "domain_profile" and item["entry_id"] == "domains/tooling_jigs"
        for item in md_domain
    )
    assert any(
        item["kind"] == "reference_doc"
        and item["entry_id"] == "freecad_tnp_modeling_patterns"
        for item in md_ref
    )
    structured_indices = [
        idx
        for idx, item in enumerate(mixed_priority)
        if item["kind"] in {"manufacturing_profile", "anti_pattern", "lesson"}
    ]
    markdown_indices = [
        idx
        for idx, item in enumerate(mixed_priority)
        if item["kind"] in {"reference_doc", "domain_profile"}
    ]
    assert structured_indices and markdown_indices
    assert max(structured_indices) < min(markdown_indices)
