from __future__ import annotations

from dataclasses import dataclass

import pytest

from walter_bridge.modeling import (
    _SKETCH_FAILURES,
    _assert_sketch_fully_constrained,
    _reset_sketch_failures,
    _sketch_diagnostics,
    add_sketch_geometry_and_constraints,
)
from walter_bridge.protocol import WalterRpcError


@dataclass
class Document:
    Name: str


@dataclass
class Sketch:
    Name: str


@pytest.fixture(autouse=True)
def clear_sketch_failures() -> None:
    _SKETCH_FAILURES.clear()


def _failure_diagnostics(dof: int = 2) -> dict[str, object]:
    return {
        "solver_ok": True,
        "fully_constrained": False,
        "dof": dof,
        "conflicting_constraints": [1],
        "redundant_constraints": [2],
        "partially_redundant_constraints": [],
    }


def test_sketch_diagnostics_report_exact_solver_dof() -> None:
    class SolverSketch:
        FullyConstrained = False
        SolverMessages = {"dof": 3}
        ConflictingConstraints = [1]
        RedundantConstraints = [2]
        PartiallyRedundantConstraints = []

        @staticmethod
        def solve() -> int:
            return 0

    assert _sketch_diagnostics(SolverSketch()) == {
        "solver_ok": True,
        "solver_status": "ok",
        "fully_constrained": False,
        "dof": 3,
        "conflicting_constraints": [1],
        "redundant_constraints": [2],
        "partially_redundant_constraints": [],
    }


def test_sketch_circuit_breaker_trips_on_second_failure() -> None:
    document = Document("Bracket")
    sketch = Sketch("Profile")

    with pytest.raises(WalterRpcError) as first:
        _assert_sketch_fully_constrained(
            document,
            sketch,
            _failure_diagnostics(),
        )

    assert first.value.error_code == "SKETCH_CONFLICT"
    assert first.value.data["circuit_breaker_tripped"] is False
    assert first.value.data["consecutive_failures"] == 1

    with pytest.raises(WalterRpcError) as second:
        _assert_sketch_fully_constrained(
            document,
            sketch,
            _failure_diagnostics(),
        )

    assert second.value.data == {
        "sketch_name": "Profile",
        "dof": 2,
        "conflicting_constraints": [1],
        "redundant_constraints": [2],
        "consecutive_failures": 2,
        "circuit_breaker_tripped": True,
        "recommended_action": "handoff_to_engineer_or_simplify",
    }


def test_sketch_circuit_breaker_resets_on_success() -> None:
    document = Document("Bracket")
    sketch = Sketch("Profile")

    with pytest.raises(WalterRpcError):
        _assert_sketch_fully_constrained(
            document,
            sketch,
            _failure_diagnostics(),
        )

    _assert_sketch_fully_constrained(
        document,
        sketch,
        {
            **_failure_diagnostics(0),
            "solver_ok": True,
            "fully_constrained": True,
            "conflicting_constraints": [],
            "redundant_constraints": [],
        },
    )

    with pytest.raises(WalterRpcError) as failure:
        _assert_sketch_fully_constrained(
            document,
            sketch,
            _failure_diagnostics(),
        )
    assert failure.value.data["consecutive_failures"] == 1
    assert failure.value.data["circuit_breaker_tripped"] is False


def test_new_sketch_resets_its_failure_history() -> None:
    document = Document("Bracket")
    sketch = Sketch("Profile")

    for _ in range(2):
        with pytest.raises(WalterRpcError):
            _assert_sketch_fully_constrained(
                document,
                sketch,
                _failure_diagnostics(),
            )

    _reset_sketch_failures(document, "Profile")
    with pytest.raises(WalterRpcError) as failure:
        _assert_sketch_fully_constrained(
            document,
            sketch,
            _failure_diagnostics(),
        )
    assert failure.value.data["consecutive_failures"] == 1


def test_sketch_constraint_failure_serializes_solver_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sketch = Sketch("Profile")
    sketch.TypeId = "Sketcher::SketchObject"
    document = type(
        "FailureDocument",
        (),
        {"Name": "FailureDocument", "getObject": lambda self, name: sketch},
    )()
    diagnostics = {
        "solver_ok": False,
        "solver_status": "failed",
        "fully_constrained": False,
        "dof": 2,
        "conflicting_constraints": [4],
        "redundant_constraints": [3],
        "partially_redundant_constraints": [],
    }
    monkeypatch.setattr(
        "walter_bridge.modeling._add_geometry",
        lambda _sketch, _geometry: (_ for _ in ()).throw(
            RuntimeError("Angle constraint rejected")
        ),
    )
    monkeypatch.setattr(
        "walter_bridge.modeling._sketch_diagnostics",
        lambda _sketch: diagnostics,
    )

    with pytest.raises(WalterRpcError) as failure:
        add_sketch_geometry_and_constraints(
            document,
            {
                "object_name": "Profile",
                "constraints": [{"type": "angle", "geometry": 0, "value": 1.0}],
            },
        )

    assert failure.value.error_code == "INVALID_REQUEST"
    assert failure.value.data["freecad_error_message"] == "Angle constraint rejected"
    assert failure.value.data["sketch_diagnostics"] == diagnostics
