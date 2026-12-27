from __future__ import annotations

from typing import Any

import FreeCAD as App
import MeshPart
import Part
import pytest

from walter_bridge.inspector import inspect_document, mesh_metrics
from walter_bridge.snapshot import semantic_object
from walter_tools.tools.analysis.mesh_section_inspector import (
    run as inspect_mesh_sections,
)
from walter_tools.tools.analysis.mesh_to_brep_deviation import (
    run as measure_mesh_deviation,
)


@pytest.fixture
def visor_mesh_document() -> Any:
    name = "WalterMeshVisorTest"
    if name in App.listDocuments():
        App.closeDocument(name)
    document = App.newDocument(name)
    polygon = Part.makePolygon(
        [
            App.Vector(0.0, 0.0, 0.0),
            App.Vector(40.0, 0.0, 0.0),
            App.Vector(34.0, 24.0, 0.0),
            App.Vector(6.0, 24.0, 0.0),
            App.Vector(0.0, 0.0, 0.0),
        ]
    )
    visor = Part.Face(polygon).extrude(App.Vector(0.0, 0.0, 3.0))
    visor = visor.cut(
        Part.makeCylinder(
            3.0,
            7.0,
            App.Vector(12.0, 12.0, -2.0),
        )
    )
    body = document.addObject("PartDesign::Body", "VisorBody")
    tip = body.newObject("PartDesign::Feature", "VisorPlate")
    tip.Shape = visor
    body.Tip = tip
    mesh_object = document.addObject("Mesh::Feature", "VisorMesh")
    mesh_object.Mesh = MeshPart.meshFromShape(
        Shape=visor,
        LinearDeflection=0.2,
        AngularDeflection=0.2,
        Relative=False,
    )
    document.recompute()
    try:
        yield document
    finally:
        App.closeDocument(name)


def test_freecad_263_varset_and_mesh_inspection(
    visor_mesh_document: Any,
) -> None:
    document = visor_mesh_document
    varset = document.addObject("App::VarSet", "Parameters")
    varset.addProperty("App::PropertyLength", "Thickness", "Geometry")
    varset.setExpression("Thickness", "3 mm")
    document.recompute()

    inspected = inspect_document(
        App,
        0,
        doc_name=document.Name,
        object_filter="Visor",
        limit=20,
    )
    summary = next(
        item for item in inspected["objects"] if item["TypeId"] == "Mesh::Feature"
    )
    parameter_set = next(
        item
        for item in inspect_document(
            App,
            0,
            doc_name=document.Name,
            object_filter="Parameters",
        )["parameter_sets"]
        if item["Name"] == "Parameters"
    )

    assert parameter_set["Properties"]["Thickness"]["expression"] == "3 mm"
    assert summary["object_type"] == "Mesh::Feature"
    assert summary["facet_count"] == int(document.VisorMesh.Mesh.CountFacets)
    assert summary["point_count"] == int(document.VisorMesh.Mesh.CountPoints)
    assert summary["is_solid"] is True
    assert summary["is_manifold"] is True
    assert len(summary["mesh_sha256"]) == 64
    assert semantic_object(document.VisorMesh, fields={"shape"})["mesh"][
        "mesh_sha256"
    ] == mesh_metrics(document.VisorMesh)["mesh_sha256"]


def test_mesh_section_inspector_summarizes_angled_visor_and_hole(
    visor_mesh_document: Any,
) -> None:
    result = inspect_mesh_sections(
        visor_mesh_document,
        {
            "object_name": "VisorMesh",
            "planes": [
                {"plane": "XY", "offset_mm": 1.5},
                {"plane": "XZ", "offset_mm": 12.0},
            ],
        },
    )

    assert result["section_count"] == 2
    xy_section = result["sections"][0]
    assert xy_section["loop_count"] >= 2
    assert len(xy_section["detected_circular_holes"]) >= 1
    assert all(len(loop["key_vertices"]) <= 12 for loop in xy_section["loops"])
    assert any(
        10.0 <= angle["angle_degrees"] <= 80.0
        for angle in xy_section["loops"][0]["dominant_angles"]
    )


def test_mesh_to_brep_deviation_passes_for_matching_visor(
    visor_mesh_document: Any,
) -> None:
    result = measure_mesh_deviation(
        visor_mesh_document,
        {
            "body_name": "VisorBody",
            "mesh_object_name": "VisorMesh",
            "tolerance_mm": 0.5,
            "samples_per_face": 16,
        },
    )

    assert result["sample_count"] > 0
    assert result["max_deviation_mm"] >= 0
    assert result["p95_deviation_mm"] <= result["max_deviation_mm"]
    assert result["mean_deviation_mm"] <= result["max_deviation_mm"]
    assert result["pass_tolerance"] is True
    assert len(result["worst_deviation_coordinates"]) == 3


def test_mesh_section_inspector_accepts_part_feature_solid(
    visor_mesh_document: Any,
) -> None:
    solid_object = visor_mesh_document.addObject("Part::Feature", "VisorSolidRef")
    solid_object.Shape = visor_mesh_document.VisorBody.Shape.copy()
    visor_mesh_document.recompute()

    result = inspect_mesh_sections(
        visor_mesh_document,
        {
            "object_name": "VisorSolidRef",
            "planes": [
                {"plane": "XY", "offset_mm": 1.5},
                {"plane": "XZ", "offset_mm": 12.0},
            ],
        },
    )

    assert result["object_name"] == "VisorSolidRef"
    assert result["facet_count"] > 0
    assert result["section_count"] == 2
    assert result["sections"][0]["loop_count"] >= 2
    assert len(result["sections"][0]["detected_circular_holes"]) >= 1


def test_mesh_to_brep_deviation_accepts_part_feature_solid(
    visor_mesh_document: Any,
) -> None:
    solid_object = visor_mesh_document.addObject("Part::Feature", "VisorSolidRef")
    solid_object.Shape = visor_mesh_document.VisorBody.Shape.copy()
    visor_mesh_document.recompute()

    result = measure_mesh_deviation(
        visor_mesh_document,
        {
            "body_name": "VisorBody",
            "mesh_object_name": "VisorSolidRef",
            "tolerance_mm": 0.5,
            "samples_per_face": 16,
        },
    )

    assert result["sample_count"] > 0
    assert result["pass_tolerance"] is True
    assert len(result["worst_deviation_coordinates"]) == 3
