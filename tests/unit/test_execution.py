from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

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


def test_controlled_python_reads_json_from_workspace(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "parameters.json").write_text(
        '{"depth": 7, "enabled": true}',
        encoding="utf-8",
    )
    monkeypatch.setattr("walter_bridge.runtime.REPOSITORY_ROOT", workspace)
    monkeypatch.setattr("walter_bridge.runtime.load_config", lambda: {})

    result = execute_python(
        document=Document(values=None),
        params={
            "reason": "Read workspace JSON parameters",
            "code": (
                "parameters = read_json_file('parameters.json')\n"
                "result['depth'] = parameters['depth']\n"
            ),
        },
    )

    assert result["result"] == {"depth": 7}


def test_controlled_python_reads_json_from_copilot_session(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    session_root = tmp_path / "copilot" / "session-state"
    session_root.mkdir(parents=True)
    (session_root / "handoff.json").write_text(
        '{"approved": true}',
        encoding="utf-8",
    )
    workspace.mkdir()
    monkeypatch.setattr("walter_bridge.runtime.REPOSITORY_ROOT", workspace)
    monkeypatch.setattr("walter_bridge.runtime.load_config", lambda: {})
    monkeypatch.setenv("COPILOT_HOME", str(tmp_path / "copilot"))

    result = execute_python(
        document=Document(values=None),
        params={
            "reason": "Read Copilot session JSON",
            "code": (
                "handoff = read_json_file("
                f"{str(session_root / 'handoff.json')!r})\n"
                "result['approved'] = handoff['approved']\n"
            ),
        },
    )

    assert result["result"] == {"approved": True}


def test_controlled_python_rejects_json_outside_allowed_roots(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text('{"secret": true}', encoding="utf-8")
    monkeypatch.setattr("walter_bridge.runtime.REPOSITORY_ROOT", workspace)
    monkeypatch.setattr("walter_bridge.runtime.load_config", lambda: {})

    with pytest.raises(WalterRpcError, match="outside allowed") as exc_info:
        execute_python(
            document=Document(values=None),
            params={
                "reason": "Reject an out-of-root JSON read",
                "code": f"read_json_file({str(outside)!r})\n",
            },
        )

    assert exc_info.value.error_code == "INVALID_REQUEST"


def test_controlled_python_rejects_invalid_json(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "invalid.json").write_text("{bad", encoding="utf-8")
    monkeypatch.setattr("walter_bridge.runtime.REPOSITORY_ROOT", workspace)
    monkeypatch.setattr("walter_bridge.runtime.load_config", lambda: {})

    with pytest.raises(WalterRpcError, match="is invalid") as exc_info:
        execute_python(
            document=Document(values=None),
            params={
                "reason": "Reject malformed JSON",
                "code": "read_json_file('invalid.json')\n",
            },
        )

    assert exc_info.value.error_code == "INVALID_REQUEST"
