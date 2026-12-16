from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from walter_bridge import workbenches
from walter_bridge.protocol import WalterRpcError


def _modules(*, missing_unfold: bool = False) -> dict[str, Any]:
    modules = {
        "SheetMetalTools": SimpleNamespace(),
        "SheetMetalBaseCmd": SimpleNamespace(SMBaseBend=object),
        "SheetMetalCmd": SimpleNamespace(SMBendWall=object),
        "SheetMetalUnfoldCmd": SimpleNamespace(SMUnfold=object),
    }
    if missing_unfold:
        modules["SheetMetalUnfoldCmd"] = SimpleNamespace()
    return modules


def test_sheetmetal_capability_requires_all_native_entry_points(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        workbenches,
        "_import_sheetmetal_modules",
        lambda: ({}, [], None),
    )
    runtime, unavailable = workbenches._sheetmetal_runtime()
    assert runtime is None
    assert unavailable["status"] == "unavailable"
    assert unavailable["found_modules"] == []

    monkeypatch.setattr(
        workbenches,
        "_import_sheetmetal_modules",
        lambda: (_modules(missing_unfold=True), [], "/sheetmetal"),
    )
    runtime, unverified = workbenches._sheetmetal_runtime()
    assert runtime is None
    assert unverified["status"] == "unverified"
    assert unverified["missing_entry_points"] == ["SheetMetalUnfoldCmd.SMUnfold"]

    monkeypatch.setattr(
        workbenches,
        "_import_sheetmetal_modules",
        lambda: (_modules(), [], "/sheetmetal"),
    )
    runtime, available = workbenches._sheetmetal_runtime()
    assert runtime is not None
    assert available["status"] == "available"
    assert available["source_path"] == "/sheetmetal"


def test_unverified_sheetmetal_rejects_before_document_mutation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capability = {
        "display_name": "SheetMetal",
        "status": "unverified",
        "found_modules": ["SheetMetalTools"],
        "missing_entry_points": ["SheetMetalCmd.SMBendWall"],
    }
    monkeypatch.setattr(
        workbenches,
        "_sheetmetal_runtime",
        lambda: (None, capability),
    )

    with pytest.raises(WalterRpcError) as rejected:
        workbenches.add_sheetmetal_base_wall(
            SimpleNamespace(),
            {
                "body_name": "Body",
                "sketch_name": "Sketch",
                "thickness": 1,
            },
        )

    assert rejected.value.error_code == "WORKBENCH_UNAVAILABLE"
    assert rejected.value.data["capability"] == capability


def test_fasteners_capability_is_reported_and_missing_addon_is_structured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(workbenches, "_module_available", lambda name: False)
    capability = workbenches._capability("fasteners")
    assert capability["status"] == "unavailable"
    assert capability["found_modules"] == []

    with pytest.raises(WalterRpcError) as exc_info:
        workbenches.add_fastener(
            SimpleNamespace(),
            {"fastener_type": "ISO4762", "thread": "M4"},
        )
    assert exc_info.value.error_code == "WORKBENCH_UNAVAILABLE"


def test_add_fastener_rejects_unknown_type(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        workbenches,
        "_require_fasteners",
        lambda: {"status": "available"},
    )
    with pytest.raises(WalterRpcError) as exc_info:
        workbenches.add_fastener(
            SimpleNamespace(),
            {"fastener_type": "UNKNOWN", "thread": "M4"},
        )
    assert exc_info.value.error_code == "INVALID_REQUEST"


def test_assembly_joint_invokes_solver_and_reports_placement_delta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    placements = []

    def placement(x: float) -> Any:
        value = SimpleNamespace(
            Base=SimpleNamespace(x=x, y=0.0, z=0.0),
            Rotation=SimpleNamespace(Q=(0.0, 0.0, 0.0, 1.0)),
        )
        placements.append(value)
        return value

    first_link = SimpleNamespace(
        Name="FirstLink",
        Label="First",
        TypeId="App::Link",
        LinkedObject=object(),
        Placement=placement(10.0),
    )
    second_link = SimpleNamespace(
        Name="SecondLink",
        Label="Second",
        TypeId="App::Link",
        LinkedObject=object(),
        Placement=placement(30.0),
    )

    joint = SimpleNamespace(Name="Joint", Label="Joint")

    class JointGroup:
        TypeId = "Assembly::JointGroup"
        Name = "Joints"

        def newObject(self, _type_id: str, name: str) -> Any:
            joint.Name = name
            return joint

    def solve(_redo: bool) -> int:
        first_link.Placement = placement(0.0)
        second_link.Placement = placement(5.0)
        return 0

    group = JointGroup()
    assembly = SimpleNamespace(
        Name="Assembly",
        TypeId="Assembly::AssemblyObject",
        OutList=[group, first_link, second_link],
        solve=solve,
        getDegreesOfFreedom=lambda: 0,
        isDerivedFrom=lambda type_id: type_id == "Assembly::AssemblyObject",
    )
    document = SimpleNamespace(
        getObject=lambda name: {
            "Assembly": assembly,
            "FirstLink": first_link,
            "SecondLink": second_link,
        }.get(name),
        recompute=lambda: None,
    )
    monkeypatch.setattr(
        workbenches,
        "_require_assembly",
        lambda: SimpleNamespace(Joint=lambda _joint, _kind: None),
    )
    monkeypatch.setattr(
        workbenches,
        "object_summary",
        lambda obj, **_kwargs: {"Name": obj.Name},
    )

    result = workbenches.add_assembly_joint(
        document,
        {
            "assembly_name": "Assembly",
            "joint_type": "Fixed",
            "references": [
                {"object_name": "FirstLink"},
                {"object_name": "SecondLink"},
            ],
        },
    )

    assert result["solver_invoked"] is True
    assert result["solver"]["solved"] is True
    assert result["solver"]["degrees_of_freedom"] == 0
    assert result["solver"]["degrees_of_freedom_available"] is True
    assert result["solver"]["placement_converged"] is True
    assert result["solver"]["placement_changed"] is True
    assert result["placement_delta"]["FirstLink"]["translation"] == [-10.0, 0.0, 0.0]
    assert result["placement_delta"]["SecondLink"]["translation"] == [-25.0, 0.0, 0.0]


def test_assembly_joint_can_skip_solver(monkeypatch: pytest.MonkeyPatch) -> None:
    joint = SimpleNamespace(Name="Joint", Label="Joint")
    group = SimpleNamespace(
        TypeId="Assembly::JointGroup",
        Name="Joints",
        newObject=lambda *_args: joint,
    )
    link = SimpleNamespace(
        Name="Link",
        Label="Link",
        TypeId="App::Link",
        LinkedObject=object(),
        Placement=SimpleNamespace(
            Base=SimpleNamespace(x=0.0, y=0.0, z=0.0),
            Rotation=SimpleNamespace(Q=(0.0, 0.0, 0.0, 1.0)),
        ),
    )
    assembly = SimpleNamespace(
        Name="Assembly",
        OutList=[group, link],
        isDerivedFrom=lambda _type: True,
    )
    document = SimpleNamespace(
        getObject=lambda name: {
            "Assembly": assembly,
            "Link": link,
        }.get(name)
    )
    monkeypatch.setattr(
        workbenches,
        "_require_assembly",
        lambda: SimpleNamespace(Joint=lambda *_args: None),
    )
    monkeypatch.setattr(
        workbenches,
        "object_summary",
        lambda obj, **_kwargs: {"Name": obj.Name},
    )

    result = workbenches.add_assembly_joint(
        document,
        {
            "assembly_name": "Assembly",
            "joint_type": "Fixed",
            "references": [{"object_name": "Link"}, {"object_name": "Link"}],
            "solve_assembly": False,
        },
    )
    assert result["solver_invoked"] is False
    assert result["solver"]["requested"] is False
