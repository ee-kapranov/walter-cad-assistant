from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import walter_bridge.fem as fem_module
from walter_bridge.fem import (
    _load_values,
    _owned_working_directory,
    _result_metrics,
    get_fem_capabilities,
)
from walter_bridge.protocol import WalterRpcError


class FakeShape:
    Faces = [object()] * 6
    Edges = [object()] * 12


def test_fem_capabilities_report_missing_solver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        fem_module.importlib,
        "import_module",
        lambda name: SimpleNamespace(__file__=f"/freecad/{name}.py"),
    )
    monkeypatch.setattr(
        fem_module.shutil,
        "which",
        lambda name: "/app/bin/gmsh" if name == "gmsh" else None,
    )

    capability = get_fem_capabilities()

    assert capability["status"] == "unavailable"
    assert capability["found_modules"] == [
        "ObjectsFem",
        "femmesh.gmshtools",
        "femtools.ccxtools",
    ]
    assert capability["gmsh_path"] == "/app/bin/gmsh"
    assert capability["calculix_path"] is None


@pytest.mark.parametrize(
    ("loads", "message"),
    [
        ([{"type": "force", "references": ["Face1"], "force_n": 0}], "direction"),
        (
            [
                {
                    "type": "force",
                    "references": ["Face7"],
                    "force_n": 1,
                    "direction_sub_element": "Edge1",
                }
            ],
            "topology",
        ),
        (
            [
                {
                    "type": "pressure",
                    "references": ["Face1"],
                    "pressure_mpa": float("inf"),
                }
            ],
            "finite",
        ),
    ],
)
def test_fem_load_validation(loads: list[dict[str, Any]], message: str) -> None:
    with pytest.raises(WalterRpcError, match=message) as exc_info:
        _load_values({"loads": loads}, FakeShape())

    assert exc_info.value.error_code == "INVALID_REQUEST"


def test_static_result_metrics_include_safety_factor() -> None:
    result = SimpleNamespace(
        Name="CCX_Results",
        DisplacementLengths=[0.1, 0.2],
        vonMises=[50.0, 100.0],
    )

    metrics = _result_metrics("static", [result], 250.0)

    assert metrics == {
        "result_name": "CCX_Results",
        "max_displacement_mm": 0.2,
        "max_von_mises_mpa": 100.0,
        "safety_factor": 2.5,
    }


def test_frequency_result_metrics_are_ordered() -> None:
    first = SimpleNamespace(Name="Mode1", Eigenmode=1, EigenmodeFrequency=110.0)
    second = SimpleNamespace(Name="Mode2", Eigenmode=2, EigenmodeFrequency=220.0)

    metrics = _result_metrics("frequency", [second, first], None)

    assert metrics["frequencies_hz"] == [110.0, 220.0]
    assert [mode["eigenmode"] for mode in metrics["modes"]] == [1, 2]


def test_fem_rejects_non_owned_cleanup_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)

    with pytest.raises(WalterRpcError, match="Refusing") as exc_info:
        _owned_working_directory(".")

    assert exc_info.value.error_code == "MESH_FAILED"
