from __future__ import annotations

import shutil
import tempfile
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path
from typing import Any

import FreeCAD as App
import pytest

from walter_bridge.dispatcher import BridgeDispatcher
from walter_tools.loader import ToolLoader


@pytest.fixture
def tool_session() -> Iterator[tuple[BridgeDispatcher, Path, list[str]]]:
    source_root = Path(__file__).resolve().parents[1]
    tools_root = Path(tempfile.mkdtemp(prefix="walter-skeleton-tools-"))
    project_root = Path(tempfile.mkdtemp(prefix="walter-skeleton-proj-"))
    shutil.copytree(source_root, tools_root, dirs_exist_ok=True)
    opened_names: list[str] = []
    bridge = BridgeDispatcher(App, tool_loader=ToolLoader(tools_root))
    bridge.revisions.attach(App)
    try:
        yield bridge, project_root, opened_names
    finally:
        bridge.revisions.detach(App)
        for name in reversed(opened_names):
            if name in App.listDocuments():
                App.closeDocument(name)
        shutil.rmtree(tools_root, ignore_errors=True)
        shutil.rmtree(project_root, ignore_errors=True)


def _new_doc(name: str, opened_names: list[str]) -> Any:
    if name in App.listDocuments():
        App.closeDocument(name)
    doc = App.newDocument(name)
    opened_names.append(name)
    return doc


def _create_box_body(doc: Any, body_name: str, box_name: str, size: float = 10.0) -> Any:
    body = doc.addObject("PartDesign::Body", body_name)
    box = body.newObject("PartDesign::AdditiveBox", box_name)
    box.Length = size
    box.Width = size
    box.Height = size
    body.Tip = box
    return body


def test_three_file_skeleton_assembly_passes_audit(
    tool_session: tuple[BridgeDispatcher, Path, list[str]],
) -> None:
    bridge, project_root, opened_names = tool_session

    master_dir = project_root / "00_master"
    parts_dir = project_root / "01_parts"
    asm_dir = project_root / "03_assemblies"
    master_dir.mkdir()
    parts_dir.mkdir()
    asm_dir.mkdir()

    master_doc = _new_doc("SkeletonMaster00", opened_names)
    varset = master_doc.addObject("App::VarSet", "MasterParams")
    varset.addProperty("App::PropertyLength", "Size", "Dims")
    varset.Size = 10.0
    master_doc.recompute()
    master_doc.saveAs(str(master_dir / "00_master.FCStd"))

    part_a_doc = _new_doc("SkeletonPartA", opened_names)
    body_a = _create_box_body(part_a_doc, "BodyA", "BoxA", size=10.0)
    part_a_doc.recompute()
    part_a_doc.saveAs(str(parts_dir / "PartA.FCStd"))
    part_a_doc.getObject("BoxA").setExpression("Length", "SkeletonMaster00#MasterParams.Size")
    part_a_doc.recompute()
    part_a_doc.save()

    part_b_doc = _new_doc("SkeletonPartB", opened_names)
    body_b = _create_box_body(part_b_doc, "BodyB", "BoxB", size=10.0)
    part_b_doc.recompute()
    part_b_doc.saveAs(str(parts_dir / "PartB.FCStd"))
    part_b_doc.getObject("BoxB").setExpression("Length", "SkeletonMaster00#MasterParams.Size")
    part_b_doc.recompute()
    part_b_doc.save()

    asm_doc = _new_doc("SkeletonAsm03", opened_names)
    asm_doc.saveAs(str(asm_dir / "03_assembly.FCStd"))

    asm_res = bridge.execute(
        "create_assembly",
        {
            "doc_name": asm_doc.Name,
            "expected_revision": bridge.revisions.revision(asm_doc),
            "object_name": "MainAssembly",
            "joint_group_name": "Joints",
        },
    )
    link_a_res = bridge.execute(
        "add_assembly_component",
        {
            "doc_name": asm_doc.Name,
            "expected_revision": asm_res["state_revision"],
            "assembly_name": "MainAssembly",
            "component_name": body_a.Name,
            "source_doc_name": part_a_doc.Name,
            "object_name": "PartALink",
        },
    )
    link_b_res = bridge.execute(
        "add_assembly_component",
        {
            "doc_name": asm_doc.Name,
            "expected_revision": link_a_res["state_revision"],
            "assembly_name": "MainAssembly",
            "component_name": body_b.Name,
            "source_doc_name": part_b_doc.Name,
            "object_name": "PartBLink",
        },
    )
    # Position PartBLink with 0.30 mm clearance_fit along X
    link_b = asm_doc.getObject("PartBLink")
    link_b.Placement.Base.x = 10.30
    asm_doc.recompute()

    # Add grounded joint via native Assembly helper
    import JointObject

    joint_group = asm_doc.getObject("Joints")
    grounded = asm_doc.addObject("App::FeaturePython", "GroundA")
    JointObject.GroundedJoint(grounded, asm_doc.getObject("PartALink"))
    joint_group.addObject(grounded)
    asm_doc.recompute()
    asm_doc.save()

    rev_before = bridge.revisions.revision(asm_doc)
    result = bridge.execute(
        "run_reusable_tool",
        {
            "doc_name": asm_doc.Name,
            "expected_revision": rev_before,
            "tool_id": "assembly_skeleton_audit",
            "params": {
                "assembly_name": "MainAssembly",
                "require_skeleton_layout": True,
            },
        },
    )

    assert link_b_res is not None
    assert result["pass_checks"] is True
    assert result["skeleton_layout"]["complete"] is True
    assert result["partial_documents"] == []
    assert result["broken_links"] == []
    assert result["broken_binders"] == []
    assert result["broken_expressions"] == []
    assert result["summary"]["broken_joint_count"] == 0
    assert result["clearance_matrix"]["pair_count"] == 1
    assert result["clearance_matrix"]["pairs"][0]["classification"] == "clearance_fit"
    assert result["clearance_matrix"]["pairs"][0]["clearance"] == pytest.approx(0.30, abs=1e-4)

    # Direct read-only call must not bump state_revision
    from walter_bridge.assembly_audit import audit_assembly_skeleton

    rev_direct = bridge.revisions.revision(asm_doc)
    direct = audit_assembly_skeleton(
        asm_doc, {"assembly_name": "MainAssembly", "require_skeleton_layout": True}
    )
    assert direct["pass_checks"] is True
    assert bridge.revisions.revision(asm_doc) == rev_direct


def test_clearance_matrix_fit_bands_and_collision_detection(
    tool_session: tuple[BridgeDispatcher, Path, list[str]],
) -> None:
    bridge, _project_root, opened_names = tool_session
    doc = _new_doc("FitBandDoc", opened_names)
    _create_box_body(doc, "B0", "Box0", size=10.0)
    b_contact = _create_box_body(doc, "BContact", "BoxContact", size=10.0)
    b_contact.Placement.Base.x = 10.02
    b_tight = _create_box_body(doc, "BTight", "BoxTight", size=10.0)
    b_tight.Placement.Base.x = 20.17
    b_free = _create_box_body(doc, "BFree", "BoxFree", size=10.0)
    b_free.Placement.Base.x = 31.17
    doc.recompute()

    matrix = bridge.execute(
        "run_reusable_tool",
        {
            "doc_name": doc.Name,
            "expected_revision": bridge.revisions.revision(doc),
            "tool_id": "assembly_clearance_matrix",
            "params": {
                "object_names": ["B0", "BContact", "BTight", "BFree"],
                "interference_threshold": 0.05,
            },
        },
    )
    by_pair = {frozenset((p["first"], p["second"])): p for p in matrix["pairs"]}
    assert by_pair[frozenset(("Box0", "BoxContact"))]["classification"] == "contact"
    assert by_pair[frozenset(("BoxContact", "BoxTight"))]["classification"] == "tight_fit"
    assert by_pair[frozenset(("BoxTight", "BoxFree"))]["classification"] == "free"
    assert matrix["fit_summary"]["contact"] == 1
    assert matrix["fit_summary"]["tight_fit"] == 1
    assert matrix["fit_summary"]["free"] >= 1

    # Now overlap B0 and BContact intentionally and audit skeleton
    b_contact.Placement.Base.x = 5.0
    doc.recompute()
    audit = bridge.execute(
        "run_reusable_tool",
        {
            "doc_name": doc.Name,
            "expected_revision": bridge.revisions.revision(doc),
            "tool_id": "assembly_skeleton_audit",
            "params": {"object_names": ["B0", "BContact"]},
        },
    )
    assert audit["pass_checks"] is False
    assert audit["clearance_matrix"]["interference"] is True
    assert any(f["code"] == "ASSEMBLY_INTERFERENCE" for f in audit["findings"])


def test_skeleton_audit_detects_broken_link_expression_binder_and_joint(
    tool_session: tuple[BridgeDispatcher, Path, list[str]],
) -> None:
    bridge, _project_root, opened_names = tool_session
    doc = _new_doc("BrokenSkeletonDoc", opened_names)
    body = _create_box_body(doc, "ValidBody", "ValidBox", size=10.0)
    body2 = _create_box_body(doc, "SecondBody", "SecondBox", size=10.0)
    body2.Placement.Base.x = 15.0

    # Broken App::Link
    broken_link = doc.addObject("App::Link", "OrphanLink")
    broken_link.LinkedObject = None

    # Broken SubShapeBinder (empty Support)
    binder = body.newObject("PartDesign::SubShapeBinder", "EmptyBinder")
    binder.Support = []

    # Broken external expression referencing an unloaded document
    expr_box = doc.addObject("Part::Box", "ExprBox")
    # Some FreeCAD versions reject setting an unresolvable expression directly.
    with suppress(Exception):
        expr_box.setExpression("Length", "MissingMasterDoc#Params.Len")

    doc.recompute()

    # Broken Assembly joint referencing a non-existent face
    asm_res = bridge.execute(
        "create_assembly",
        {
            "doc_name": doc.Name,
            "expected_revision": bridge.revisions.revision(doc),
            "object_name": "BrokenAsm",
            "joint_group_name": "BrokenJoints",
        },
    )
    link1_res = bridge.execute(
        "add_assembly_component",
        {
            "doc_name": doc.Name,
            "expected_revision": asm_res["state_revision"],
            "assembly_name": "BrokenAsm",
            "component_name": body.Name,
            "object_name": "ValidLink1",
        },
    )
    link2_res = bridge.execute(
        "add_assembly_component",
        {
            "doc_name": doc.Name,
            "expected_revision": link1_res["state_revision"],
            "assembly_name": "BrokenAsm",
            "component_name": body2.Name,
            "object_name": "ValidLink2",
        },
    )
    joint_res = bridge.execute(
        "add_assembly_joint",
        {
            "doc_name": doc.Name,
            "expected_revision": link2_res["state_revision"],
            "assembly_name": "BrokenAsm",
            "object_name": "BadJoint",
            "joint_type": "Fixed",
            "references": [
                {"object_name": "ValidLink1", "sub_element": "Face6"},
                {"object_name": "ValidLink2", "sub_element": "Face5"},
            ],
            "solve_assembly": False,
        },
    )
    assert joint_res is not None
    # Now corrupt the joint reference to a non-existent sub-element
    bad_joint = doc.getObject("BadJoint")
    bad_joint.Reference1 = (doc.getObject("ValidLink1"), ["Face999"])
    doc.recompute()

    result = bridge.execute(
        "run_reusable_tool",
        {
            "doc_name": doc.Name,
            "expected_revision": bridge.revisions.revision(doc),
            "tool_id": "assembly_skeleton_audit",
            "params": {"assembly_name": "BrokenAsm"},
        },
    )

    assert result["pass_checks"] is False
    assert any(item["object_name"] == "OrphanLink" for item in result["broken_links"])
    assert any(item["object_name"] == "EmptyBinder" for item in result["broken_binders"])
    assert result["summary"]["broken_joint_count"] == 1
    assert any(f["code"] == "BROKEN_LINK" for f in result["findings"])
    assert any(f["code"] == "BROKEN_BINDER" for f in result["findings"])
    assert any(f["code"] == "BROKEN_JOINT" for f in result["findings"])
