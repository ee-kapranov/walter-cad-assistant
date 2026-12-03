from __future__ import annotations

import FreeCAD as App
import pytest

from walter_bridge.dispatcher import BridgeDispatcher
from walter_bridge.fem import get_fem_capabilities


@pytest.fixture
def document():
    name = "WalterHeadlessFemTest"
    if name in App.listDocuments():
        App.closeDocument(name)
    value = App.newDocument(name)
    value.UndoMode = 1
    yield value
    if name in App.listDocuments():
        App.closeDocument(name)


@pytest.fixture
def bridge(document):
    dispatcher = BridgeDispatcher(App, gui=None)
    dispatcher.revisions.attach(App)
    yield dispatcher
    dispatcher.revisions.detach(App)


def _create_beam(bridge: BridgeDispatcher, expected_revision: int = 0) -> dict:
    return bridge.execute(
        "create_box",
        {
            "expected_revision": expected_revision,
            "body_name": "BeamBody",
            "object_name": "Beam",
            "length": 100.0,
            "width": 10.0,
            "height": 10.0,
        },
    )


def test_fem_capabilities_include_bundled_solvers() -> None:
    capability = get_fem_capabilities()

    assert capability["status"] == "available"
    assert capability["gmsh_path"]
    assert capability["calculix_path"]


def test_static_cantilever_matches_euler_bernoulli_and_undoes_atomically(
    bridge,
    document,
) -> None:
    created = _create_beam(bridge)

    solved = bridge.execute(
        "run_fem_analysis",
        {
            "expected_revision": created["state_revision"],
            "object_name": "Beam",
            "fixed_sub_elements": ["Face1"],
            "loads": [
                {
                    "type": "force",
                    "references": ["Face2"],
                    "force_n": 100.0,
                    "direction_sub_element": "Edge1",
                    "reversed": True,
                }
            ],
            "youngs_modulus_mpa": 210_000.0,
            "poisson_ratio": 0.3,
            "density_kg_m3": 7_850.0,
            "yield_strength_mpa": 250.0,
            "mesh_size_mm": 5.0,
            "timeout_seconds": 45.0,
            "analysis_name": "StaticFEM",
        },
    )

    moment_of_inertia = 10.0 * 10.0**3 / 12.0
    analytical_displacement = 100.0 * 100.0**3 / (
        3.0 * 210_000.0 * moment_of_inertia
    )
    analytical_stress = 100.0 * 100.0 * 5.0 / moment_of_inertia
    displacement = solved["results"]["max_displacement_mm"]
    stress = solved["results"]["max_von_mises_mpa"]

    assert abs(displacement - analytical_displacement) / analytical_displacement < 0.05
    assert abs(stress - analytical_stress) / analytical_stress < 0.05
    assert solved["results"]["safety_factor"] == pytest.approx(250.0 / stress)
    assert solved["mesh"]["node_count"] > 100
    assert solved["mesh"]["volume_count"] > 50
    assert document.getObject("StaticFEM") is not None

    object_names_before_undo = {obj.Name for obj in document.Objects}
    document.undo()
    object_names_after_undo = {obj.Name for obj in document.Objects}

    assert "StaticFEM" in object_names_before_undo
    assert "StaticFEM" not in object_names_after_undo
    assert document.getObject("Beam") is not None

    document.redo()
    assert document.getObject("StaticFEM") is not None


def test_frequency_analysis_returns_ordered_modes(bridge, document) -> None:
    created = _create_beam(bridge)

    solved = bridge.execute(
        "run_fem_analysis",
        {
            "expected_revision": created["state_revision"],
            "object_name": "Beam",
            "fixed_sub_elements": ["Face1"],
            "analysis_type": "frequency",
            "loads": [],
            "mesh_size_mm": 5.0,
            "eigenmodes_count": 3,
            "timeout_seconds": 45.0,
            "analysis_name": "ModalFEM",
        },
    )

    frequencies = solved["results"]["frequencies_hz"]
    assert len(frequencies) == 3
    assert frequencies == sorted(frequencies)
    assert all(frequency > 0 for frequency in frequencies)
    assert [mode["eigenmode"] for mode in solved["results"]["modes"]] == [1, 2, 3]
    assert document.getObject("ModalFEM") is not None


def test_pressure_load_creates_native_constraint_and_solves(bridge, document) -> None:
    created = _create_beam(bridge)

    solved = bridge.execute(
        "run_fem_analysis",
        {
            "expected_revision": created["state_revision"],
            "object_name": "Beam",
            "fixed_sub_elements": ["Face1"],
            "analysis_type": "static",
            "loads": [
                {
                    "type": "pressure",
                    "references": ["Face2"],
                    "pressure_mpa": 1.0,
                }
            ],
            "mesh_size_mm": 5.0,
            "timeout_seconds": 45.0,
            "analysis_name": "PressureFEM",
        },
    )

    constraint = document.getObject("PressureFEMPressure1")
    assert constraint is not None
    assert constraint.TypeId == "Fem::ConstraintPressure"
    assert solved["results"]["max_displacement_mm"] > 0
    assert solved["results"]["max_von_mises_mpa"] > 0
