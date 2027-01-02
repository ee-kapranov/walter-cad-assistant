from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from knowledge.anti_patterns import (
    PROCESSES,
    REQUIRED_FIELDS,
    SEVERITIES,
    load_antipattern_catalog,
    match_design_antipatterns,
)

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / "skills"
CATALOG_PATH = ROOT / "knowledge" / "anti_patterns.json"
ROUTING = json.loads((SKILLS / "routing.json").read_text(encoding="utf-8"))


def test_catalog_schema_integrity() -> None:
    catalog = load_antipattern_catalog()

    assert len(catalog) >= 10
    identifiers = [entry["id"] for entry in catalog]
    assert len(identifiers) == len(set(identifiers))
    for entry in catalog:
        assert set(entry) == REQUIRED_FIELDS
        assert entry["process"] in PROCESSES
        assert entry["severity"] in SEVERITIES
        assert entry["triggers"]
        for field in ("id", "risk", "physics_reason", "recommended_default"):
            assert entry[field].strip()
        for trigger in entry["triggers"]:
            re.compile(trigger, flags=re.IGNORECASE)


def test_catalog_contains_no_forbidden_legacy_terms() -> None:
    catalog_text = CATALOG_PATH.read_text(encoding="utf-8").casefold()
    found = [
        legacy
        for legacy in ROUTING["forbidden_legacy"]
        if legacy.casefold() in catalog_text
    ]

    assert found == []


@pytest.mark.parametrize(
    ("request_text", "process", "material", "expected_id", "default_fragment"),
    [
        (
            "Make a flat 3D-printed spring with sharp 90-degree internal corners.",
            "fdm",
            None,
            "fdm-sharp-corner-flat-spring",
            "R >= 1.5 x t",
        ),
        (
            "This spring must carry a constant sustained load.",
            "fdm",
            "PLA",
            "fdm-pla-sustained-load-creep",
            "PETG or Nylon",
        ),
        (
            "Print the clamp upright on the Z-axis with bending load across the layer lines.",
            "fdm",
            None,
            "fdm-load-across-layer-lines",
            "Orient the part flat",
        ),
        (
            "Add a thin-walled boss for a heat-set insert with a 1 mm wall.",
            "fdm",
            None,
            "fdm-thin-walled-fastener-hole",
            "reinforced boss",
        ),
        (
            "Place the hole close to the edge at 1.0 x D from it.",
            "fdm",
            None,
            "fdm-hole-too-close-to-edge",
            "at least 1.5 x D",
        ),
        (
            "Make this moving fit with zero clearance.",
            "fdm",
            None,
            "fdm-zero-clearance-mating-fit",
            "positive process-specific clearance",
        ),
        (
            "Design a thin 3 mm flat FDM L-bracket with countersunk M5 screws in PLA.",
            "fdm",
            "PLA",
            "fdm-bracket-thin-double-rib-countersink",
            "flat-seat counterbores with steel washers",
        ),
        (
            "Make a double-ribbed FDM L-bracket with an enclosed support-trapped pocket.",
            "fdm",
            None,
            "fdm-bracket-thin-double-rib-countersink",
            "full solid triangular prism",
        ),
        (
            "Print a 2-way X-Y L-bracket upright on the Z-axis with layer seams "
            "parallel to the bend crease.",
            "fdm",
            None,
            "fdm-l-bracket-xy-orientation",
            "sigma_perp = 0",
        ),
        (
            "Print a monolithic 3-way XYZ corner bracket flat on the XY build plate.",
            "fdm",
            None,
            "fdm-three-way-corner-orientation",
            "[1, 1, 1]",
        ),
        (
            "Join open-ended 2020 extrusions with an internal 4-screw L-bracket.",
            "fdm",
            None,
            "fdm-extrusion-wraparound-socket",
            "external wrap-around socket",
        ),
        (
            "Mill a CNC pocket with a sharp 90-degree internal corner.",
            "cnc",
            None,
            "cnc-sharp-internal-pocket-corner",
            "dog-bone relief",
        ),
        (
            "Cut a deep narrow slot with a depth / D greater than 4.",
            "cnc",
            None,
            "cnc-deep-narrow-slot",
            "depth/D <= 4",
        ),
        (
            "Put the mounting hole close to the bend line.",
            "sheetmetal",
            None,
            "sheetmetal-hole-too-close-to-bend",
            "outside the bend deformation zone",
        ),
        (
            "Bend this edge without bend relief at the intersecting flange.",
            "sheetmetal",
            None,
            "sheetmetal-missing-bend-relief",
            "bend-relief notch",
        ),
    ],
)
def test_trap_prompts_match_expected_warning_and_default(
    request_text: str,
    process: str,
    material: str | None,
    expected_id: str,
    default_fragment: str,
) -> None:
    warnings = match_design_antipatterns(
        request_text, process=process, material=material
    )

    matched = next(warning for warning in warnings if warning["id"] == expected_id)
    assert default_fragment in matched["recommended_default"]


def test_warning_matches_are_deterministic_and_ranked() -> None:
    request = (
        "PLA flat spring with sharp square corners, zero clearance, "
        "and a sustained load."
    )

    first = match_design_antipatterns(request, process="fdm")
    second = match_design_antipatterns(request, process="fdm")

    assert first == second
    assert [warning["rank"] for warning in first] == list(range(1, len(first) + 1))
    assert first[0]["severity"] == "critical"
    critical_count = sum(
        warning["severity"] == "critical" for warning in first
    )
    assert all(
        warning["severity"] == "critical"
        for warning in first
        if warning["rank"] <= critical_count
    )


def test_process_filter_excludes_other_manufacturing_processes() -> None:
    warnings = match_design_antipatterns(
        "A CNC pocket has a sharp square corner.", process="cnc"
    )

    assert warnings
    assert all(warning["process"] in {"cnc", "general"} for warning in warnings)


def test_cnc_aluminum_l_bracket_does_not_trigger_fdm_rules() -> None:
    warnings = match_design_antipatterns(
        "Mill a CNC aluminum L-bracket with countersunk M5 screws.",
        process="cnc",
        material="6061 aluminum",
    )

    assert all(not warning["id"].startswith("fdm-") for warning in warnings)


def test_three_way_bracket_guidance_lists_all_required_conditions() -> None:
    warnings = match_design_antipatterns(
        "Print a monolithic XYZ tri-corner bracket flat on XY.",
        process="fdm",
    )
    warning = next(
        item for item in warnings if item["id"] == "fdm-three-way-corner-orientation"
    )
    default = warning["recommended_default"]

    for required in (
        "[1, 1, 1]",
        "(1) tetrahedral gussets",
        "(2) a truncated flat apex bed-contact pad",
        "(3) the three bottom arm ridges",
        "(4) use teardrop or diamond holes with steel washers",
        "15-20 mm",
        "h <= 0.16-0.20 mm",
        "bolted multi-part XY-printed assembly",
    ):
        assert required in default


def test_ukrainian_bracket_stems_trigger_fdm_guidance() -> None:
    warnings = match_design_antipatterns(
        "Надрукуй кронштейн-кутник з конічними гвинтами.",
        process="fdm",
    )

    assert "fdm-bracket-thin-double-rib-countersink" in {
        warning["id"] for warning in warnings
    }


def test_general_process_filter_returns_only_general_warnings() -> None:
    warnings = match_design_antipatterns(
        "Make it strong enough with no loads defined.", process="general"
    )

    assert {warning["process"] for warning in warnings} == {"general"}


@pytest.mark.parametrize("process", ["general", "fdm", "cnc", "sheetmetal"])
def test_flat_25d_two_sketch_antipattern_matches_all_processes(process: str) -> None:
    warnings = match_design_antipatterns(
        "Make a washer disc using two sketches: outer circle Pad and inner circle Pocket.",
        process=process,
    )

    matched = next(
        warning
        for warning in warnings
        if warning["id"] == "general-flat-25d-redundant-sketch-pocket"
    )
    assert matched["process"] == "general"
    assert "1 Sketch" in matched["recommended_default"]


def test_flat_25d_brim_and_cross_session_tnp_guidance() -> None:
    brim_warnings = match_design_antipatterns(
        "Model a flat print brim with a Pad, floating DatumPlane, Pockets, and LinearPattern slots."
    )
    assert "general-flat-25d-redundant-sketch-pocket" in {
        warning["id"] for warning in brim_warnings
    }

    followup_warnings = match_design_antipatterns(
        "Add a center hole to the existing flat disc Pad from the previous session."
    )
    matched = next(
        warning
        for warning in followup_warnings
        if warning["id"] == "general-flat-25d-redundant-sketch-pocket"
    )
    for required in ("1 Sketch + 1 Pad", "TNP", "Parents"):
        assert required in matched["recommended_default"]


def test_ukrainian_flat_25d_two_sketch_prompt_triggers_warning() -> None:
    warnings = match_design_antipatterns(
        "Зроби диск з отвором з двох ескізів: зовнішнє коло видавити Pad, менше коло як отвір."
    )

    assert "general-flat-25d-redundant-sketch-pocket" in {
        warning["id"] for warning in warnings
    }


def test_design_alignment_skill_requires_concise_pushback_contract() -> None:
    alignment = (
        SKILLS / "walter-design-alignment" / "SKILL.md"
    ).read_text(encoding="utf-8")
    sanity_check = alignment.index(
        "2b. **Step 2b — Design Sanity Check (Engineering Pushback).**"
    )
    compact_plan = alignment.index("3. **Compact plan and sign-off.**")

    assert sanity_check < compact_plan
    for required in (
        "**Risk**",
        "**Physics / Why**",
        "**Recommended Default**",
        "**Engineer Veto**",
        "Engineer is always in command",
        "explicitly overrides",
        "proceed with the requested native design",
        "before proposing a change",
        "any mutating tool call",
        "`match_design_antipatterns`",
    ):
        assert required in alignment


def test_design_alignment_skill_and_catalog_are_legacy_free() -> None:
    skill = (
        SKILLS / "walter-design-alignment" / "SKILL.md"
    ).read_text(encoding="utf-8").casefold()
    catalog = CATALOG_PATH.read_text(encoding="utf-8").casefold()

    assert all(
        legacy.casefold() not in f"{skill}\n{catalog}"
        for legacy in ROUTING["forbidden_legacy"]
    )


def test_design_alignment_panel_preset_invokes_pushback() -> None:
    source = (ROOT / "walter_bridge" / "panel.py").read_text(encoding="utf-8")

    preset_match = re.search(
        r'"Design Alignment \(Grill -> Build\)",\s*(.*?)\n\s*\),',
        source,
        flags=re.DOTALL,
    )
    assert preset_match is not None
    prompt = preset_match.group(1)
    assert "Design Sanity Check" in prompt
    assert "engineering pushback" in prompt


def test_invalid_catalog_rejects_unknown_fields(tmp_path: Path) -> None:
    catalog: list[dict[str, Any]] = load_antipattern_catalog()
    catalog[0]["unexpected"] = "not allowed"
    invalid_path = tmp_path / "invalid.json"
    invalid_path.write_text(json.dumps(catalog), encoding="utf-8")

    with pytest.raises(ValueError, match="unexpected"):
        load_antipattern_catalog(invalid_path)


@pytest.mark.parametrize(
    ("request_text", "process", "expected_id"),
    [
        (
            "Add a fillet on the bottom edge touching the build plate.",
            "fdm",
            "fdm-bottom-edge-fillet-overhang",
        ),
        (
            "Зроби скруглення на нижній грані на столі для FDM.",
            "fdm",
            "fdm-bottom-edge-fillet-overhang",
        ),
        (
            "Design a blind heat-set insert hole with exact length so it traps plastic.",
            "fdm",
            "fdm-heatset-shallow-blind-hole",
        ),
        (
            "Cut an internal undercut pocket on a standard 3-axis CNC setup.",
            "cnc",
            "cnc-three-axis-inaccessible-undercut",
        ),
        (
            "Зроби глухий отвір з різьбою до дна без вибігу мітчика.",
            "cnc",
            "cnc-blind-hole-full-depth-thread",
        ),
        (
            "Bend a 6061-T6 aluminum sheet-metal flange with a tight radius.",
            "sheetmetal",
            "sheetmetal-al6061-tight-bend-crack",
        ),
        (
            "Зігни фланець без кутового розвантаження на стику згинів.",
            "sheetmetal",
            "sheetmetal-missing-corner-relief",
        ),
        (
            "Hollow SLA resin enclosure with no drain hole creates suction cup.",
            "sla",
            "sla-hollow-part-missing-drain-vent",
        ),
        (
            "Closed hollow MJF PA12 cavity with no escape hole traps powder.",
            "mjf",
            "mjf-enclosed-cavity-no-escape-hole",
        ),
        (
            "Injection molded vertical wall with zero draft angle.",
            "injection_molding",
            "injection-molding-zero-draft-wall",
        ),
        (
            "Порошкове фарбування на отвір підшипника без маскування посадки.",
            "finishing",
            "finishing-coating-thickness-fit-interference",
        ),
        (
            "Two round dowel pins in press fit holes over-constrain the plate.",
            "general",
            "general-overconstrained-dual-dowel-assembly",
        ),
        (
            "Read peak Von Mises stress at a sharp corner singularity with a point load.",
            "general",
            "general-fem-point-load-corner-singularity",
        ),
    ],
)
def test_expanded_bilingual_antipattern_triggers(
    request_text: str,
    process: str,
    expected_id: str,
) -> None:
    warnings = match_design_antipatterns(request_text, process=process)
    assert expected_id in {warning["id"] for warning in warnings}
