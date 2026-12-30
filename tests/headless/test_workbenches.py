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
