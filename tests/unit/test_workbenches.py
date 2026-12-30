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


def test_resolve_object_reference_and_cross_doc_helpers() -> None:
    from walter_bridge.inspector_metrics import (
        _object_fingerprint,
        qualified_object_name,
        relationship_names,
        resolve_object_reference,
        validate_cross_document_link,
    )

    asm_doc = SimpleNamespace(Name="AssemblyDoc", FileName="/tmp/asm.FCStd")
    src_doc = SimpleNamespace(Name="PartDoc", FileName="/tmp/part.FCStd")
    unsaved_doc = SimpleNamespace(Name="UnsavedDoc", FileName="")

    local_body = SimpleNamespace(
        Name="Body",
        Label="Local Body",
        TypeId="PartDesign::Body",
        Document=asm_doc,
        State=[],
        InList=[],
        OutList=[],
    )
    ext_body = SimpleNamespace(
        Name="Body",
        Label="External Body",
        TypeId="PartDesign::Body",
        Document=src_doc,
        State=[],
        InList=[],
        OutList=[],
    )
    asm_doc.getObject = lambda name: {"Body": local_body}.get(name)
    src_doc.getObject = lambda name: {"Body": ext_body}.get(name)
    unsaved_doc.getObject = lambda _name: None

    app = SimpleNamespace(
        listDocuments=lambda: ["AssemblyDoc", "PartDoc", "UnsavedDoc"],
        getDocument=lambda name: {
            "AssemblyDoc": asm_doc,
            "PartDoc": src_doc,
            "UnsavedDoc": unsaved_doc,
        }[name],
    )

    assert qualified_object_name(local_body, asm_doc) == "Body"
    assert qualified_object_name(ext_body, asm_doc) == "PartDoc#Body"

    assert resolve_object_reference(asm_doc, "Body", app=app) == (asm_doc, local_body)
    assert resolve_object_reference(
        asm_doc,
        "Body",
        app=app,
        source_doc_name="PartDoc",
    ) == (src_doc, ext_body)
    assert resolve_object_reference(
        asm_doc,
        "PartDoc#Body",
        app=app,
    ) == (src_doc, ext_body)
    assert resolve_object_reference(
        asm_doc,
        "PartDoc#Body",
        app=app,
        source_doc_name="PartDoc",
    ) == (src_doc, ext_body)

    with pytest.raises(WalterRpcError) as conflict:
        resolve_object_reference(
            asm_doc,
            "PartDoc#Body",
            app=app,
            source_doc_name="OtherDoc",
        )
    assert conflict.value.error_code == "INVALID_REQUEST"

    for bad_ref in ("#Body", "PartDoc#", "A#B#C", " "):
        with pytest.raises(WalterRpcError) as malformed:
            resolve_object_reference(asm_doc, bad_ref, app=app)
        assert malformed.value.error_code == "INVALID_REQUEST"

    with pytest.raises(WalterRpcError) as not_open:
        resolve_object_reference(asm_doc, "MissingDoc#Body", app=app)
    assert not_open.value.error_code == "NO_ACTIVE_DOCUMENT"

    with pytest.raises(WalterRpcError) as missing_obj:
        resolve_object_reference(asm_doc, "PartDoc#Missing", app=app)
    assert missing_obj.value.error_code == "INVALID_REQUEST"

    with pytest.raises(WalterRpcError) as unsaved_target:
        validate_cross_document_link(unsaved_doc, src_doc)
    assert unsaved_target.value.error_code == "INVALID_REQUEST"
    assert unsaved_target.value.data["unsaved_document"] == "target"

    with pytest.raises(WalterRpcError) as unsaved_source:
        validate_cross_document_link(asm_doc, unsaved_doc)
    assert unsaved_source.value.error_code == "INVALID_REQUEST"
    assert unsaved_source.value.data["unsaved_document"] == "source"

    link_node = SimpleNamespace(
        Name="CompLink",
        Label="Comp",
        TypeId="App::Link",
        Document=asm_doc,
        State=[],
        InList=[],
        OutList=[local_body, ext_body],
        LinkedObject=local_body,
    )
    assert relationship_names(link_node, "OutList", 1) == ["Body", "PartDoc#Body"]
    fp_local = _object_fingerprint(link_node)
    link_node.LinkedObject = ext_body
    fp_external = _object_fingerprint(link_node)
    assert fp_local != fp_external


def test_add_assembly_component_and_property_reject_invalid_cross_doc(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from walter_bridge import modeling

    asm_doc = SimpleNamespace(Name="AssemblyDoc", FileName="/tmp/asm.FCStd")
    src_doc = SimpleNamespace(Name="PartDoc", FileName="/tmp/part.FCStd")
    ext_body = SimpleNamespace(
        Name="Body",
        Label="Ext Body",
        TypeId="PartDesign::Body",
        Document=src_doc,
        State=[],
        InList=[],
        OutList=[],
    )
    src_doc.getObject = lambda name: {"Body": ext_body}.get(name)

    created_links: dict[str, Any] = {}

    class AssemblyObj:
        Name = "Assembly"
        Label = "Assembly"
        TypeId = "Assembly::AssemblyObject"
        State: list[str] = []
        InList: list[Any] = []
        OutList: list[Any] = []

        def isDerivedFrom(self, type_id: str) -> bool:
            return type_id == "Assembly::AssemblyObject"

        def newObject(self, _type_id: str, name: str) -> Any:
            link = SimpleNamespace(
                Name=name,
                Label="",
                TypeId="App::Link",
                Document=asm_doc,
                State=[],
                InList=[],
                OutList=[],
                LinkedObject=None,
            )
            created_links[name] = link
            return link

    assembly = AssemblyObj()
    pad = SimpleNamespace(
        Name="Pad",
        Label="Pad",
        TypeId="PartDesign::Pad",
        Document=asm_doc,
        PropertiesList=["Profile"],
        Profile=None,
        State=[],
        InList=[],
        OutList=[],
        getPropertyStatus=lambda _name: [],
        getTypeIdOfProperty=lambda _name: "App::PropertyLinkSub",
        ExpressionEngine=[],
    )
    asm_doc.getObject = lambda name: {
        "Assembly": assembly,
        "Pad": pad,
        **created_links,
    }.get(name)
    app = SimpleNamespace(
        listDocuments=lambda: ["AssemblyDoc", "PartDoc"],
        getDocument=lambda name: {"AssemblyDoc": asm_doc, "PartDoc": src_doc}[name],
    )
    monkeypatch.setattr(workbenches, "_require_assembly", lambda: SimpleNamespace())

    result = workbenches.add_assembly_component(
        asm_doc,
        {
            "assembly_name": "Assembly",
            "component_name": "Body",
            "source_doc_name": "PartDoc",
            "object_name": "ExtLink",
        },
        app=app,
    )
    assert result["external_link"] is True
    assert result["source_doc_name"] == "PartDoc"
    assert created_links["ExtLink"].LinkedObject is ext_body

    with pytest.raises(WalterRpcError) as non_xlink:
        modeling.set_object_property(
            asm_doc,
            {
                "object_name": "Pad",
                "property_name": "Profile",
                "mode": "reference",
                "references": [{"object_name": "PartDoc#Body"}],
            },
            app=app,
        )
    assert non_xlink.value.error_code == "INVALID_REQUEST"
    assert "does not support cross-document" in non_xlink.value.message
