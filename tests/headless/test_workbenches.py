from __future__ import annotations

import FreeCAD as App
import pytest

from walter_bridge.dispatcher import BridgeDispatcher
from walter_bridge.workbenches import get_workbench_capabilities


@pytest.mark.skipif(
    get_workbench_capabilities()["workbenches"]["assembly"]["status"] != "available",
    reason="Native Assembly workbench is unavailable",
)
def test_native_fixed_joint_solver_converges_offset_components() -> None:
    import JointObject

    document = App.newDocument("WalterHeadlessAssemblySolver")
    bridge = BridgeDispatcher(App, gui=None)
    bridge.revisions.attach(App)
    try:
        first = bridge.execute(
            "create_box",
            {
                "expected_revision": 0,
                "body_name": "FirstBody",
                "object_name": "FirstPart",
                "length": 10.0,
                "width": 10.0,
                "height": 10.0,
            },
        )
        second = bridge.execute(
            "create_box",
            {
                "expected_revision": first["state_revision"],
                "body_name": "SecondBody",
                "object_name": "SecondPart",
                "length": 10.0,
                "width": 10.0,
                "height": 10.0,
            },
        )
        assembly = bridge.execute(
            "create_assembly",
            {
                "expected_revision": second["state_revision"],
                "object_name": "Assembly",
                "joint_group_name": "Joints",
            },
        )
        first_link = bridge.execute(
            "add_assembly_component",
            {
                "expected_revision": assembly["state_revision"],
                "assembly_name": "Assembly",
                "component_name": "FirstBody",
                "object_name": "FirstLink",
            },
        )
        bridge.execute(
            "add_assembly_component",
            {
                "expected_revision": first_link["state_revision"],
                "assembly_name": "Assembly",
                "component_name": "SecondBody",
                "object_name": "SecondLink",
            },
        )
        grounded = document.Joints.newObject("App::FeaturePython", "Grounded")
        JointObject.GroundedJoint(grounded, document.FirstLink)
        document.SecondLink.Placement = App.Placement(
            App.Vector(30.0, 0.0, 0.0),
            App.Rotation(),
        )
        document.recompute()
        revision = bridge.revisions.revision(document)

        joint = bridge.execute(
            "add_assembly_joint",
            {
                "expected_revision": revision,
                "assembly_name": "Assembly",
                "object_name": "FixedJoint",
                "joint_type": "Fixed",
                "references": [
                    {"object_name": "FirstLink", "sub_element": "Vertex1"},
                    {"object_name": "SecondLink", "sub_element": "Vertex1"},
                ],
                "solve_assembly": True,
            },
        )

        assert joint["solver_invoked"] is True
        assert joint["solver"]["solved"] is True
        assert joint["solver"]["placement_converged"] is True
        assert joint["solver"]["connector_alignment_mm"] == pytest.approx(
            0.0,
            abs=1.0e-5,
        )
    finally:
        bridge.revisions.detach(App)
        App.closeDocument(document.Name)


@pytest.mark.skipif(
    get_workbench_capabilities()["workbenches"]["assembly"]["status"] != "available",
    reason="Native Assembly workbench is unavailable",
)
def test_add_assembly_component_cross_document_and_joint_solver() -> None:
    import tempfile

    import JointObject

    from walter_bridge.protocol import WalterRpcError

    ext_name = "WalterHeadlessExternalPart"
    ext2_name = "WalterHeadlessExternalPart2"
    unsaved_name = "WalterHeadlessUnsavedPart"
    asm_name = "WalterHeadlessCrossDocAssembly"
    for name in (ext_name, ext2_name, unsaved_name, asm_name):
        if name in App.listDocuments():
            App.closeDocument(name)

    ext_doc = App.newDocument(ext_name)
    ext2_doc = App.newDocument(ext2_name)
    unsaved_doc = App.newDocument(unsaved_name)
    document = App.newDocument(asm_name)
    bridge = BridgeDispatcher(App, gui=None)
    bridge.revisions.attach(App)
    try:
        ext_body = ext_doc.addObject("PartDesign::Body", "Body")
        ext_box = ext_body.newObject("PartDesign::AdditiveBox", "Box")
        ext_box.Length = 10.0
        ext_box.Width = 10.0
        ext_box.Height = 10.0
        ext_doc.recompute()

        ext2_body = ext2_doc.addObject("PartDesign::Body", "Body")
        ext2_box = ext2_body.newObject("PartDesign::AdditiveBox", "Box")
        ext2_box.Length = 10.0
        ext2_box.Width = 10.0
        ext2_box.Height = 10.0
        ext2_doc.recompute()

        unsaved_body = unsaved_doc.addObject("PartDesign::Body", "Body")
        unsaved_body.newObject("PartDesign::AdditiveBox", "Box")
        unsaved_doc.recompute()

        local = bridge.execute(
            "create_box",
            {
                "expected_revision": 0,
                "doc_name": asm_name,
                "body_name": "LocalBody",
                "object_name": "LocalPart",
                "length": 10.0,
                "width": 10.0,
                "height": 10.0,
            },
        )
        bridge.execute(
            "create_assembly",
            {
                "expected_revision": local["state_revision"],
                "doc_name": asm_name,
                "object_name": "Assembly",
                "joint_group_name": "Joints",
            },
        )

        with tempfile.TemporaryDirectory(prefix="walter-cross-doc-asm-") as directory:
            ext_doc.saveAs(f"{directory}/ext1.FCStd")
            ext2_doc.saveAs(f"{directory}/ext2.FCStd")
            document.saveAs(f"{directory}/asm.FCStd")
            rev = bridge.revisions.revision(document)

            # Unsaved source doc fails before creating orphan link
            with pytest.raises(WalterRpcError) as unsaved_err:
                bridge.execute(
                    "add_assembly_component",
                    {
                        "expected_revision": rev,
                        "doc_name": asm_name,
                        "assembly_name": "Assembly",
                        "component_name": "Body",
                        "source_doc_name": unsaved_name,
                        "object_name": "BadLink",
                    },
                )
            assert unsaved_err.value.error_code == "INVALID_REQUEST"
            assert document.getObject("BadLink") is None
            assert bridge.revisions.revision(document) == rev

            # Cross-doc link via explicit source_doc_name
            ext_link = bridge.execute(
                "add_assembly_component",
                {
                    "expected_revision": rev,
                    "doc_name": asm_name,
                    "assembly_name": "Assembly",
                    "component_name": "Body",
                    "source_doc_name": ext_name,
                    "object_name": "ExtLink1",
                },
            )
            assert ext_link["external_link"] is True
            assert ext_link["source_doc_name"] == ext_name
            assert document.getObject("ExtLink1").LinkedObject is ext_body

            # Cross-doc link via DocName#ObjectName
            ext_link2 = bridge.execute(
                "add_assembly_component",
                {
                    "expected_revision": ext_link["state_revision"],
                    "doc_name": asm_name,
                    "assembly_name": "Assembly",
                    "component_name": f"{ext2_name}#Body",
                    "object_name": "ExtLink2",
                },
            )
            assert ext_link2["external_link"] is True
            assert ext_link2["source_doc_name"] == ext2_name
            assert document.getObject("ExtLink2").LinkedObject is ext2_body

            # Local link + native Fixed joint against external component
            local_link = bridge.execute(
                "add_assembly_component",
                {
                    "expected_revision": ext_link2["state_revision"],
                    "doc_name": asm_name,
                    "assembly_name": "Assembly",
                    "component_name": "LocalBody",
                    "object_name": "LocalLink",
                },
            )
            assert local_link["external_link"] is False
            assert local_link["source_doc_name"] == asm_name

            grounded = document.Joints.newObject("App::FeaturePython", "Grounded")
            JointObject.GroundedJoint(grounded, document.ExtLink1)
            document.LocalLink.Placement = App.Placement(
                App.Vector(25.0, 0.0, 0.0),
                App.Rotation(),
            )
            document.recompute()
            rev_before_joint = bridge.revisions.revision(document)

            joint = bridge.execute(
                "add_assembly_joint",
                {
                    "expected_revision": rev_before_joint,
                    "doc_name": asm_name,
                    "assembly_name": "Assembly",
                    "object_name": "FixedCrossDocJoint",
                    "joint_type": "Fixed",
                    "references": [
                        {"object_name": "ExtLink1", "sub_element": "Vertex1"},
                        {"object_name": "LocalLink", "sub_element": "Vertex1"},
                    ],
                    "solve_assembly": True,
                },
            )
            assert joint["solver_invoked"] is True
            assert joint["solver"]["solved"] is True
            assert joint["solver"]["placement_converged"] is True
            assert joint["solver"]["connector_alignment_mm"] == pytest.approx(
                0.0,
                abs=1.0e-5,
            )
    finally:
        bridge.revisions.detach(App)
        for name in (asm_name, ext_name, ext2_name, unsaved_name):
            if name in App.listDocuments():
                App.closeDocument(name)


@pytest.mark.skipif(
    get_workbench_capabilities()["workbenches"]["assembly"]["status"] != "available",
    reason="Native Assembly workbench is unavailable",
)
def test_replace_assembly_component_compatible_and_interference_rollback() -> None:
    import JointObject

    from walter_bridge.protocol import WalterRpcError

    doc_name = "WalterHeadlessReplaceCompatible"
    if doc_name in App.listDocuments():
        App.closeDocument(doc_name)
    document = App.newDocument(doc_name)
    bridge = BridgeDispatcher(App, gui=None)
    bridge.revisions.attach(App)
    try:
        rev = bridge.execute(
            "create_box",
            {
                "expected_revision": 0,
                "doc_name": doc_name,
                "body_name": "BaseBody",
                "object_name": "BaseBox",
                "length": 10.0,
                "width": 10.0,
                "height": 10.0,
            },
        )["state_revision"]
        rev = bridge.execute(
            "create_box",
            {
                "expected_revision": rev,
                "doc_name": doc_name,
                "body_name": "PartV1",
                "object_name": "BoxV1",
                "length": 10.0,
                "width": 10.0,
                "height": 10.0,
            },
        )["state_revision"]
        rev = bridge.execute(
            "create_box",
            {
                "expected_revision": rev,
                "doc_name": doc_name,
                "body_name": "PartV2",
                "object_name": "BoxV2",
                "length": 10.0,
                "width": 10.0,
                "height": 20.0,
            },
        )["state_revision"]
        rev = bridge.execute(
            "create_box",
            {
                "expected_revision": rev,
                "doc_name": doc_name,
                "body_name": "PartWide",
                "object_name": "BoxWide",
                "length": 40.0,
                "width": 10.0,
                "height": 10.0,
            },
        )["state_revision"]
        rev = bridge.execute(
            "create_box",
            {
                "expected_revision": rev,
                "doc_name": doc_name,
                "body_name": "ObstacleBody",
                "object_name": "ObstacleBox",
                "length": 10.0,
                "width": 10.0,
                "height": 10.0,
            },
        )["state_revision"]
        rev = bridge.execute(
            "create_assembly",
            {
                "expected_revision": rev,
                "doc_name": doc_name,
                "object_name": "Assembly",
                "joint_group_name": "Joints",
            },
        )["state_revision"]
        for comp, link_name in (
            ("BaseBody", "BaseLink"),
            ("PartV1", "PartLink"),
            ("ObstacleBody", "ObstacleLink"),
        ):
            rev = bridge.execute(
                "add_assembly_component",
                {
                    "expected_revision": rev,
                    "doc_name": doc_name,
                    "assembly_name": "Assembly",
                    "component_name": comp,
                    "object_name": link_name,
                },
            )["state_revision"]

        document.ObstacleLink.Placement = App.Placement(
            App.Vector(20.0, 0.0, 10.0),
            App.Rotation(),
        )
        grounded = document.Joints.newObject("App::FeaturePython", "Grounded")
        JointObject.GroundedJoint(grounded, document.BaseLink)

        # Attached joint (Detach1/2 = False) mating BaseLink top (Face6, z=10)
        # to PartLink bottom (Face5, z=0) so updateJCSPlacements runs on swap.
        attached = document.Joints.newObject("App::FeaturePython", "AttachedMate")
        JointObject.Joint(attached, 0)
        attached.Detach1 = False
        attached.Detach2 = False
        prefs = JointObject.Preferences.preferences()
        prev_auto = prefs.GetBool("SolveInJointCreation", True)
        prefs.SetBool("SolveInJointCreation", False)
        try:
            attached.Proxy.setJointConnectors(
                attached,
                [
                    (document.BaseLink, ["Face6", "Face6"]),
                    (document.PartLink, ["Face5", "Face5"]),
                ],
            )
        finally:
            prefs.SetBool("SolveInJointCreation", prev_auto)
        attached.Proxy.updateJCSPlacements(attached)
        document.recompute()
        assert document.Assembly.solve(False) == 0
        document.recompute()
        rev = bridge.revisions.revision(document)

        # Compatible v1 -> v2 swap updates volume & keeps joint valid with 0 collision
        swapped = bridge.execute(
            "add_assembly_component",
            {
                "expected_revision": rev,
                "doc_name": doc_name,
                "assembly_name": "Assembly",
                "component_name": "PartV2",
                "replace_link_name": "PartLink",
            },
        )
        assert swapped["replaced"] is True
        assert swapped["joints_valid"] is True
        assert swapped["broken_joints"] == []
        assert swapped["has_new_interference"] is False
        assert swapped["solver"]["solved"] is True
        assert document.PartLink.LinkedObject is document.PartV2
        assert document.PartLink.Shape.Volume == pytest.approx(2000.0, abs=1.0e-3)
        assert document.PartLink.Placement.Base.z == pytest.approx(10.0, abs=1.0e-5)

        rev_after_v2 = swapped["state_revision"]

        # Swapping to a wider part that hits ObstacleLink rolls back under strict_joints=True
        with pytest.raises(WalterRpcError) as collide_err:
            bridge.execute(
                "add_assembly_component",
                {
                    "expected_revision": rev_after_v2,
                    "doc_name": doc_name,
                    "assembly_name": "Assembly",
                    "component_name": "PartWide",
                    "replace_link_name": "PartLink",
                    "strict_joints": True,
                },
            )
        assert collide_err.value.error_code == "VERIFICATION_FAILED"
        assert collide_err.value.data["rolled_back"] is True
        assert any(
            item["second"] == "ObstacleLink"
            for item in collide_err.value.data["new_interferences"]
        )
        assert document.PartLink.LinkedObject is document.PartV2
        assert document.PartLink.Shape.Volume == pytest.approx(2000.0, abs=1.0e-3)
        assert bridge.revisions.revision(document) == rev_after_v2

        # strict_joints=False commits and surfaces the new interference
        lenient = bridge.execute(
            "add_assembly_component",
            {
                "expected_revision": rev_after_v2,
                "doc_name": doc_name,
                "assembly_name": "Assembly",
                "component_name": "PartWide",
                "replace_link_name": "PartLink",
                "strict_joints": False,
            },
        )
        assert lenient["replaced"] is True
        assert lenient["has_new_interference"] is True
        assert lenient["new_interferences"][0]["second"] == "ObstacleLink"
    finally:
        bridge.revisions.detach(App)
        if doc_name in App.listDocuments():
            App.closeDocument(doc_name)


@pytest.mark.skipif(
    get_workbench_capabilities()["workbenches"]["assembly"]["status"] != "available",
    reason="Native Assembly workbench is unavailable",
)
def test_replace_assembly_component_rolls_back_on_broken_topology() -> None:
    import JointObject

    from walter_bridge.protocol import WalterRpcError

    doc_name = "WalterHeadlessReplaceBrokenTopo"
    if doc_name in App.listDocuments():
        App.closeDocument(doc_name)
    document = App.newDocument(doc_name)
    bridge = BridgeDispatcher(App, gui=None)
    bridge.revisions.attach(App)
    try:
        rev = bridge.execute(
            "create_box",
            {
                "expected_revision": 0,
                "doc_name": doc_name,
                "body_name": "BaseBody",
                "object_name": "BaseBox",
                "length": 10.0,
                "width": 10.0,
                "height": 10.0,
            },
        )["state_revision"]
        rev = bridge.execute(
            "create_box",
            {
                "expected_revision": rev,
                "doc_name": doc_name,
                "body_name": "BoxBody",
                "object_name": "BoxPart",
                "length": 10.0,
                "width": 10.0,
                "height": 10.0,
            },
        )["state_revision"]
        cyl_body = document.addObject("PartDesign::Body", "CylBody")
        cyl = cyl_body.newObject("PartDesign::AdditiveCylinder", "Cyl")
        cyl.Radius = 5.0
        cyl.Height = 10.0
        document.recompute()
        rev = bridge.revisions.revision(document)

        rev = bridge.execute(
            "create_assembly",
            {
                "expected_revision": rev,
                "doc_name": doc_name,
                "object_name": "Assembly",
                "joint_group_name": "Joints",
            },
        )["state_revision"]
        rev = bridge.execute(
            "add_assembly_component",
            {
                "expected_revision": rev,
                "doc_name": doc_name,
                "assembly_name": "Assembly",
                "component_name": "BaseBody",
                "object_name": "BaseLink",
            },
        )["state_revision"]
        rev = bridge.execute(
            "add_assembly_component",
            {
                "expected_revision": rev,
                "doc_name": doc_name,
                "assembly_name": "Assembly",
                "component_name": "BoxBody",
                "object_name": "PartLink",
            },
        )["state_revision"]

        grounded = document.Joints.newObject("App::FeaturePython", "Grounded")
        JointObject.GroundedJoint(grounded, document.BaseLink)
        document.recompute()
        rev = bridge.revisions.revision(document)

        # add_assembly_joint sets Detach1/2 = True — verify sub-element check
        # still catches missing Face6.
        rev = bridge.execute(
            "add_assembly_joint",
            {
                "expected_revision": rev,
                "doc_name": doc_name,
                "assembly_name": "Assembly",
                "object_name": "FixedJoint",
                "joint_type": "Fixed",
                "references": [
                    {"object_name": "BaseLink", "sub_element": "Face6"},
                    {"object_name": "PartLink", "sub_element": "Face6"},
                ],
                "solve_assembly": True,
            },
        )["state_revision"]

        with pytest.raises(WalterRpcError) as broken_err:
            bridge.execute(
                "add_assembly_component",
                {
                    "expected_revision": rev,
                    "doc_name": doc_name,
                    "assembly_name": "Assembly",
                    "component_name": "CylBody",
                    "replace_link_name": "PartLink",
                    "strict_joints": True,
                },
            )
        assert broken_err.value.error_code == "VERIFICATION_FAILED"
        assert broken_err.value.data["rolled_back"] is True
        broken = broken_err.value.data["broken_joints"]
        assert len(broken) == 1
        assert broken[0]["joint_name"] == "FixedJoint"
        assert broken[0]["broken_references"][0]["sub_element"] == "Face6"
        assert broken[0]["broken_references"][0]["reason"] == "missing_sub_element"
        assert document.PartLink.LinkedObject is document.BoxBody
        assert document.PartLink.Shape.Volume == pytest.approx(1000.0, abs=1.0e-3)
        assert bridge.revisions.revision(document) == rev

        lenient = bridge.execute(
            "add_assembly_component",
            {
                "expected_revision": rev,
                "doc_name": doc_name,
                "assembly_name": "Assembly",
                "component_name": "CylBody",
                "replace_link_name": "PartLink",
                "strict_joints": False,
            },
        )
        assert lenient["replaced"] is True
        assert lenient["joints_valid"] is False
        assert lenient["broken_joints"][0]["joint_name"] == "FixedJoint"
        assert document.PartLink.LinkedObject is document.CylBody
    finally:
        bridge.revisions.detach(App)
        if doc_name in App.listDocuments():
            App.closeDocument(doc_name)


@pytest.mark.skipif(
    get_workbench_capabilities()["workbenches"]["assembly"]["status"] != "available",
    reason="Native Assembly workbench is unavailable",
)
def test_replace_assembly_component_cross_doc_partial_doc_guard() -> None:
    import os
    import tempfile

    import JointObject

    from walter_bridge.protocol import WalterRpcError

    names = ("WalterSpike4V1", "WalterSpike4V2", "WalterSpike4Asm", "WalterSpike4Asm2")
    for name in names:
        if name in App.listDocuments():
            App.closeDocument(name)

    bridge = BridgeDispatcher(App, gui=None)
    bridge.revisions.attach(App)
    opened_names: list[str] = []
    try:
        with tempfile.TemporaryDirectory(prefix="walter-replace-partial-") as directory:
            v1_path = os.path.join(directory, "part_v1.FCStd")
            v2_path = os.path.join(directory, "part_v2.FCStd")
            asm_path = os.path.join(directory, "asm.FCStd")
            asm2_path = os.path.join(directory, "asm2.FCStd")

            # Unreferenced VarSet forces FreeCAD to load linked docs as PartialDoc
            d1 = App.newDocument("WalterSpike4V1")
            vs1 = d1.addObject("App::VarSet", "Params")
            vs1.addProperty("App::PropertyLength", "Height", "Base")
            vs1.Height = 10.0
            b1 = d1.addObject("PartDesign::Body", "Body")
            x1 = b1.newObject("PartDesign::AdditiveBox", "Box")
            x1.Length = 10.0
            x1.Width = 10.0
            x1.Height = 10.0
            d1.recompute()
            d1.saveAs(v1_path)

            d2 = App.newDocument("WalterSpike4V2")
            vs2 = d2.addObject("App::VarSet", "Params")
            vs2.addProperty("App::PropertyLength", "Height", "Base")
            vs2.Height = 20.0
            b2 = d2.addObject("PartDesign::Body", "Body")
            x2 = b2.newObject("PartDesign::AdditiveBox", "Box")
            x2.Length = 10.0
            x2.Width = 10.0
            x2.Height = 20.0
            d2.recompute()
            d2.saveAs(v2_path)

            asm_doc = App.newDocument("WalterSpike4Asm")
            base = asm_doc.addObject("PartDesign::Body", "BaseBody")
            bx = base.newObject("PartDesign::AdditiveBox", "BaseBox")
            bx.Length = 10.0
            bx.Width = 10.0
            bx.Height = 10.0
            asm_doc.recompute()
            asm = asm_doc.addObject("Assembly::AssemblyObject", "Assembly")
            jg = asm.newObject("Assembly::JointGroup", "Joints")
            base_link = asm.newObject("App::Link", "BaseLink")
            base_link.LinkedObject = base
            asm_doc.saveAs(asm_path)
            part_link = asm.newObject("App::Link", "PartLink")
            part_link.LinkedObject = b1
            grounded = jg.newObject("App::FeaturePython", "Grounded")
            JointObject.GroundedJoint(grounded, base_link)
            joint = jg.newObject("App::FeaturePython", "FixedJoint")
            JointObject.Joint(joint, 0)
            joint.Detach1 = False
            joint.Detach2 = False
            prefs = JointObject.Preferences.preferences()
            prev_auto = prefs.GetBool("SolveInJointCreation", True)
            prefs.SetBool("SolveInJointCreation", False)
            try:
                joint.Proxy.setJointConnectors(
                    joint,
                    [(base_link, ["Face6", "Face6"]), (part_link, ["Face5", "Face5"])],
                )
            finally:
                prefs.SetBool("SolveInJointCreation", prev_auto)
            joint.Proxy.updateJCSPlacements(joint)
            asm_doc.recompute()
            assert asm.solve(False) == 0
            asm_doc.save()

            asm2_doc = App.newDocument("WalterSpike4Asm2")
            a2 = asm2_doc.addObject("Assembly::AssemblyObject", "Asm2")
            asm2_doc.saveAs(asm2_path)
            l2 = a2.newObject("App::Link", "L2")
            l2.LinkedObject = b2
            asm2_doc.recompute()
            asm2_doc.save()

            for name in list(App.listDocuments().keys()):
                if name.startswith("WalterSpike4"):
                    App.closeDocument(name)

            reopened_asm = App.openDocument(asm_path)
            reopened_asm2 = App.openDocument(asm2_path)
            opened_names.extend([reopened_asm.Name, reopened_asm2.Name])
            docs_by_file = {
                os.path.basename(doc.FileName): doc
                for doc in App.listDocuments().values()
                if doc.FileName
            }
            v1_partial = docs_by_file["part_v1.FCStd"]
            v2_partial = docs_by_file["part_v2.FCStd"]
            opened_names.extend([v1_partial.Name, v2_partial.Name])
            assert v1_partial.Partial is True
            assert v2_partial.Partial is True

            rev = bridge.revisions.revision(reopened_asm)
            # PartialDoc source fails fast before modifying assembly
            with pytest.raises(WalterRpcError) as partial_err:
                bridge.execute(
                    "add_assembly_component",
                    {
                        "expected_revision": rev,
                        "doc_name": reopened_asm.Name,
                        "assembly_name": "Assembly",
                        "component_name": "Body",
                        "source_doc_name": v2_partial.Name,
                        "replace_link_name": "PartLink",
                    },
                )
            assert partial_err.value.error_code == "PARTIAL_DOCUMENT"
            assert partial_err.value.data["role"] == "source_document"
            assert partial_err.value.data["recommended_rpc"] == "open_document"
            assert reopened_asm.getObject("PartLink").Shape.Volume == pytest.approx(
                1000.0,
                abs=1.0e-3,
            )
            assert bridge.revisions.revision(reopened_asm) == rev

            # Promote part_v2 in place without reloading asm.FCStd
            promoted = bridge.execute("open_document", {"file_path": v2_path})
            assert promoted["promoted_from_partial"] is True
            assert promoted["is_partial"] is False

            swapped = bridge.execute(
                "add_assembly_component",
                {
                    "expected_revision": rev,
                    "doc_name": reopened_asm.Name,
                    "assembly_name": "Assembly",
                    "component_name": "Body",
                    "source_doc_name": promoted["doc_name"],
                    "replace_link_name": "PartLink",
                },
            )
            assert swapped["replaced"] is True
            assert swapped["external_link"] is True
            assert swapped["joints_valid"] is True
            assert swapped["solver"]["solved"] is True
            assert reopened_asm.getObject("PartLink").Shape.Volume == pytest.approx(
                2000.0,
                abs=1.0e-3,
            )
            audit = bridge.execute(
                "audit_geometry",
                {
                    "doc_name": reopened_asm.Name,
                    "object_names": ["PartLink"],
                },
            )
            assert audit["objects"][0]["valid_geometry"] is True
    finally:
        bridge.revisions.detach(App)
        for name in list(dict.fromkeys([*names, *opened_names])):
            if name in App.listDocuments():
                App.closeDocument(name)
