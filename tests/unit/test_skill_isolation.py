from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / "skills"
CONTRACT = json.loads((SKILLS / "routing.json").read_text(encoding="utf-8"))


def _frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise AssertionError(f"{path} has no YAML frontmatter")
    _, raw, _body = text.split("---", maxsplit=2)
    result: dict[str, str] = {}
    for line in raw.splitlines():
        if not line.strip():
            continue
        key, separator, value = line.partition(":")
        if not separator:
            raise AssertionError(f"Malformed frontmatter line in {path}: {line}")
        result[key.strip()] = value.strip()
    return result


def _route(prompt: str) -> set[str]:
    normalized = prompt.casefold()
    return {
        name
        for name, definition in CONTRACT["skills"].items()
        if any(trigger.casefold() in normalized for trigger in definition["triggers"])
    }


@pytest.mark.parametrize(
    "case",
    CONTRACT["cases"],
    ids=[f"prompt-{index:02d}" for index in range(1, len(CONTRACT["cases"]) + 1)],
)
def test_skill_prompt_routing(case: dict[str, Any]) -> None:
    assert _route(case["prompt"]) == set(case["expected"])


def test_routing_contract_matches_the_skill_files() -> None:
    skill_files = sorted(SKILLS.glob("*/SKILL.md"))
    expected_names = set(CONTRACT["skills"])
    actual_names = {path.parent.name for path in skill_files}

    assert len(skill_files) == 7
    assert actual_names == expected_names
    for path in skill_files:
        definition = CONTRACT["skills"][path.parent.name]
        frontmatter = _frontmatter(path)
        assert frontmatter["name"] == path.parent.name
        assert frontmatter["description"] == definition["description"]


def test_skill_trigger_phrases_are_unambiguous_and_complete() -> None:
    assert len(CONTRACT["cases"]) == 26
    prompts = [case["prompt"] for case in CONTRACT["cases"]]
    assert len(prompts) == len(set(prompts))
    owners: dict[str, str] = {}
    for name, definition in CONTRACT["skills"].items():
        assert definition["triggers"]
        assert definition["owns"]
        for raw_trigger in definition["triggers"]:
            trigger = raw_trigger.casefold()
            assert trigger not in owners, (
                f"Trigger {raw_trigger!r} is owned by both "
                f"{owners[trigger]!r} and {name!r}"
            )
            owners[trigger] = name

    activated = {
        skill
        for case in CONTRACT["cases"]
        for skill in case["expected"]
    }
    assert activated == set(CONTRACT["skills"])


def test_skill_ownership_has_no_contradictory_export_boundary() -> None:
    owners: dict[str, str] = {}
    for name, definition in CONTRACT["skills"].items():
        for domain in definition["owns"]:
            assert domain not in owners, (
                f"Ownership {domain!r} is shared by "
                f"{owners[domain]!r} and {name!r}"
            )
            owners[domain] = name

    assert owners["manufacturing export verification"] == "walter-analysis-dfm"
    qa = (SKILLS / "walter-qa-review" / "SKILL.md").read_text(encoding="utf-8")
    analysis = (
        SKILLS / "walter-analysis-dfm" / "SKILL.md"
    ).read_text(encoding="utf-8")
    assert "export verification" in qa
    assert "analysis/DFM workflow" in qa
    assert "`export_manufacturing`" in analysis
    assert "round-trip verification" in analysis


def test_design_alignment_has_an_isolated_pre_mutation_boundary() -> None:
    owners: dict[str, str] = {}
    for name, definition in CONTRACT["skills"].items():
        for domain in definition["owns"]:
            owners[domain] = name

    assert owners["pre-mutation design alignment"] == "walter-design-alignment"
    live_workflow = (
        SKILLS / "walter-live-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    alignment = (
        SKILLS / "walter-design-alignment" / "SKILL.md"
    ).read_text(encoding="utf-8")
    assert "walter-design-alignment" in live_workflow
    assert "inspect_document" in alignment
    assert "get_selection" in alignment
    assert "search_reusable_tools" in alignment
    assert "explicit `Go`" in alignment


def test_design_alignment_owns_engineering_pushback_boundary() -> None:
    alignment = (
        SKILLS / "walter-design-alignment" / "SKILL.md"
    ).read_text(encoding="utf-8")
    definition = CONTRACT["skills"]["walter-design-alignment"]

    assert "engineering pushback gate" in definition["owns"]
    assert "anti-pattern preflight" in definition["owns"]
    assert (
        "2b. **Step 2b — Design Sanity Check (Engineering Pushback).**"
        in alignment
    )
    assert alignment.index("2b. **Step 2b") < alignment.index(
        "3. **Compact plan and sign-off.**"
    )


def test_stress_test_skill_rules_are_explicit_and_isolated() -> None:
    alignment = (
        SKILLS / "walter-design-alignment" / "SKILL.md"
    ).read_text(encoding="utf-8")
    native = (
        SKILLS / "walter-native-modeling" / "SKILL.md"
    ).read_text(encoding="utf-8")

    for required in (
        "feature placement",
        "one end",
        "both ends",
        "symmetric",
        "edge offsets or spacing",
    ):
        assert required in alignment
    assert "Minimal feature tree for flat 2.5D profiles" in native
    assert "one clean\n    fully constrained profile sketch plus one Pad" in native
    assert "Minimal feature tree for flat 2.5D profiles" not in alignment
    assert "feature placement" not in native
    assert "tree_hygiene_warnings" in native
    assert "never create a duplicate Body" in native
    assert ".walter/project_memory.json" in alignment
    assert "Never\n   write project memory for an unsaved document" in alignment


def test_hybrid_multi_file_architecture_is_complete_and_isolated() -> None:
    alignment = (
        SKILLS / "walter-design-alignment" / "SKILL.md"
    ).read_text(encoding="utf-8")
    native = (
        SKILLS / "walter-native-modeling" / "SKILL.md"
    ).read_text(encoding="utf-8")
    live = (
        SKILLS / "walter-live-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    heading = "## Multi-File Parametric Project Architecture"

    assert "5+ parts" in alignment
    assert "single-file model or the hybrid" in alignment
    assert heading in native
    assert heading not in alignment
    assert heading not in live
    for required in (
        "00_master/",
        "01_parts/",
        "02_subassemblies/",
        "03_assemblies/",
        "04_drawings/",
        "05_fem/",
        "90_library_cots/",
        "99_exports/",
        "00_params.FCStd",
        "00_skeleton.FCStd",
        "`App::VarSet`",
        "`SubShapeBinder`",
        "1 file = 1 `PartDesign::Body`",
        "`Material`",
        "`Process`",
        "`PartNumber`",
        "`Link Array`",
        "`Element Count`",
        "Local Coordinate System (`LCS`)",
        "COTS STEP",
        "`Link Copy On Change`",
    ):
        assert required in native

    assert "Save every source FCStd before creating an external link" in live
    assert "project-relative" in live
    assert "Recompute and verify" in live
    assert "One native" in live
    assert "`Ctrl+Z` apply only to the active FCStd" in live
    assert "`*.FCStd[0-9]*`" in live
    assert "Git LFS" in live
    assert "`.fcstd.snapshot.json`" in live


def _headless_panel_module(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    freecad = ModuleType("FreeCAD")
    freecad.GuiUp = False  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "FreeCAD", freecad)
    module_name = "_walter_panel_headless_test"
    spec = importlib.util.spec_from_file_location(
        module_name,
        ROOT / "walter_bridge" / "panel.py",
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_workflow_prompt_presets_are_five_non_empty_unique_prompts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    panel = _headless_panel_module(monkeypatch)
    presets = panel.WORKFLOW_PROMPT_PRESETS

    assert len(presets) == 5
    assert [label for label, _prompt in presets] == [
        "Design Alignment (Grill -> Build)",
        "Quick Edit (Selected Face/VarSet)",
        "Blind QA & DFM Audit (Fresh Agent)",
        "FEM & Reinforcement",
        "Production Export",
    ]
    assert all(label.strip() and prompt.strip() for label, prompt in presets)


def test_workflow_prompt_presets_are_headless_safe_and_legacy_free(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    panel = _headless_panel_module(monkeypatch)
    content = "\n".join(
        text.casefold()
        for _label, text in panel.WORKFLOW_PROMPT_PRESETS
    )

    assert panel.WalterDockPanel.__name__ == "WalterDockPanel"
    assert all(
        legacy.casefold() not in content
        for legacy in CONTRACT["forbidden_legacy"]
    )


def test_skill_files_have_no_forbidden_legacy_references() -> None:
    content = "\n".join(
        path.read_text(encoding="utf-8").casefold()
        for path in SKILLS.glob("*/SKILL.md")
    )
    found = [
        forbidden
        for forbidden in CONTRACT["forbidden_legacy"]
        if forbidden.casefold() in content
    ]
    assert found == []


def test_swarm_skill_owns_orchestration_without_direct_freecad_access() -> None:
    definition = CONTRACT["skills"]["walter-swarm"]
    swarm = (SKILLS / "walter-swarm" / "SKILL.md").read_text(encoding="utf-8")

    assert "swarm orchestration" in definition["owns"]
    assert "must never call FreeCAD MCP tools" in swarm
    assert "explicit `Go`" in swarm
    assert "`walter-swarm step`" in swarm
    assert "ESCALATE_TO_ENGINEER" in swarm


def test_swarm_role_cards_are_bounded_and_strictly_isolated() -> None:
    role_cards = sorted((SKILLS / "swarm").glob("*.md"))
    expected = {
        "analyst_fem",
        "builder_sheetmetal",
        "builder_solid",
        "builder_truss",
        "designer",
        "drafter",
        "qa",
        "technologist",
        "techwriter",
    }

    assert {path.stem for path in role_cards} == expected
    for path in role_cards:
        lines = path.read_text(encoding="utf-8").splitlines()
        assert 25 <= len(lines) <= 40, path

    no_mcp = (SKILLS / "swarm" / "techwriter.md").read_text(encoding="utf-8")
    assert "zero MCP access" in no_mcp
