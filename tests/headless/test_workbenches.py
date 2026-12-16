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
