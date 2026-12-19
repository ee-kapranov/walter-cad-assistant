from __future__ import annotations

from pathlib import Path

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


def test_repeated_solved_artifact_import_keeps_one_source_tree(
    document,
    tmp_path: Path,
) -> None:
    original_body = document.addObject("PartDesign::Body", "BeamBody")
    original_body.newObject("PartDesign::Feature", "Beam")
    original_sketch = document.addObject("Sketcher::SketchObject", "Sketch")
    original_varset = document.addObject("App::VarSet", "Parameters")
    document.recompute()

    source_name = "WalterHeadlessFemArtifact"
    if source_name in App.listDocuments():
        App.closeDocument(source_name)
    source = App.newDocument(source_name)
    source.addObject("PartDesign::Body", "BeamBody").newObject(
        "PartDesign::Feature",
        "Beam",
    )
    source.addObject("Sketcher::SketchObject", "Sketch")
    source.addObject("App::VarSet", "Parameters")
    source.addObject("Fem::FemResultObject", "FEMResult")
    source.recompute()
    artifact = tmp_path / "solved.FCStd"
    source.saveCopy(str(artifact))
    App.closeDocument(source_name)

    for _ in range(2):
        BridgeDispatcher._merge_fem_artifact(
            document,
            artifact,
            fem_object_names=["FEMResult"],
        )
        document.recompute()
        assert [
            obj.Name
            for obj in document.Objects
            if obj.TypeId == "PartDesign::Body"
        ] == ["BeamBody"]
        assert [
            obj.Name
            for obj in document.Objects
            if obj.TypeId == "Sketcher::SketchObject"
        ] == ["Sketch"]
        assert [
            obj.Name
            for obj in document.Objects
            if obj.TypeId == "App::VarSet"
        ] == ["Parameters"]

    assert original_body in document.Objects
    assert original_sketch in document.Objects
    assert original_varset in document.Objects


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
            "check_convergence": True,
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
    assert solved["convergence"]["coarse_mesh_size_mm"] == 5.0
    assert solved["convergence"]["fine_mesh_size_mm"] == pytest.approx(5.0 / 1.5)
    assert solved["convergence"]["displacement_delta_percent"] >= 0.0
    assert solved["convergence"]["peak_von_mises_delta_percent"] >= 0.0
    assert document.getObject("StaticFEM") is not None
    assert document.getObject("StaticFEMCoarse") is None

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


def test_disjoint_multi_body_fem_aborts_before_solver(bridge, document) -> None:
    first = _create_beam(bridge)
    bridge.execute(
        "create_box",
        {
            "expected_revision": first["state_revision"],
            "body_name": "SecondBody",
            "object_name": "SecondBeam",
            "length": 10.0,
            "width": 10.0,
            "height": 10.0,
        },
    )
    document.SecondBeam.Placement.Base.x = 120.0
    document.recompute()
    revision = bridge.revisions.revision(document)

    with pytest.raises(Exception) as exc_info:
        bridge.execute(
            "run_fem_analysis",
            {
                "expected_revision": revision,
                "object_names": ["Beam", "SecondBeam"],
                "object_name": "Beam",
                "fixed_sub_elements": ["Face1"],
                "loads": [
                    {
                        "type": "force",
                        "references": ["Face2"],
                        "force_n": 100.0,
                        "direction_sub_element": "Edge1",
                    }
                ],
                "tie_tolerance": 0.05,
                "mesh_size_mm": 5.0,
                "analysis_name": "DisjointFEM",
            },
        )

    assert exc_info.value.error_code == "DISJOINT_ASSEMBLY_FEM"
    assert exc_info.value.data["disjoint_pairs"][0]["distance"] > 0.05
    assert document.getObject("DisjointFEM") is None
