from __future__ import annotations

from dataclasses import dataclass

import pytest

from walter_bridge.execution import execute_python
from walter_bridge.protocol import WalterRpcError


@dataclass
class Document:
    values: object


class EndlessValues:
    def __iter__(self):  # type: ignore[no-untyped-def]
        while True:
            yield 1


class Constraint:
    def __init__(self, *values: object) -> None:
        self.values = values


class Sketch:
    TypeId = "Sketcher::SketchObject"

    def __init__(self, document: object) -> None:
        self.Document = document
        self.Constraints = [Constraint("Horizontal", 0)]
        self.added: list[Constraint] = []

    def addConstraint(self, constraint: Constraint) -> int:
        self.added.append(constraint)
        return len(self.added) - 1


class SketchDocument:
    def __init__(self) -> None:
        self.sketch = Sketch(self)


def test_controlled_python_rejects_direct_solver_calls() -> None:
    class Sketch:
        Document = None

        @staticmethod
        def solve() -> int:
            raise AssertionError("The solver must not be invoked")

    class SketchDocument:
        sketch = Sketch()

    with pytest.raises(WalterRpcError, match="solve") as exc_info:
        execute_python(
            document=SketchDocument(),
            params={
                "reason": "Probe direct solver access",
                "code": "result['value'] = document.sketch.solve()\n",
            },
        )

    assert exc_info.value.error_code == "INVALID_REQUEST"
    assert exc_info.value.data == {
        "policy": "restricted_attribute",
        "attribute": "solve",
    }


def test_controlled_python_exposes_only_sketch_constraint_factory() -> None:
    document = SketchDocument()

    result = execute_python(
        document=document,
        params={
            "reason": "Add a typed Sketcher constraint",
            "code": (
                "s = document.sketch\n"
                "c = make_constraint(s, 'Parallel', -11, 6)\n"
                "result['index'] = s.addConstraint(c)\n"
            ),
        },
    )

    assert result["result"] == {"index": 0}
    assert document.sketch.added[0].values == ("Parallel", -11, 6)


def test_controlled_python_bounds_proxy_iteration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("walter_bridge.execution._MAX_PROXY_ITERATIONS", 3)

    with pytest.raises(WalterRpcError, match="iteration limit") as exc_info:
        execute_python(
            document=Document(values=EndlessValues()),
            params={
                "reason": "Verify the controlled iteration budget",
                "code": "result['values'] = list(document.values)\n",
            },
        )

    assert exc_info.value.error_code == "INVALID_REQUEST"
    assert exc_info.value.data == {
        "policy": "iteration_limit",
        "limit": 3,
    }
