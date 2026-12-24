from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from walter_bridge.inspector import (
    MAX_METADATA_LENGTH,
    expression_value,
    get_selection,
    inspect_document,
    query_document,
    sanitize_model_string,
)
from walter_bridge.snapshot import semantic_object


@pytest.fixture(autouse=True)
def stub_project_memory_scaffold(monkeypatch) -> None:
    monkeypatch.setattr(
        "walter_bridge.inspector.ensure_project_memory_scaffold",
        lambda _path: Path("/tmp/walter_docs"),
    )


class FakeShape:
    pass


class FakeObject:
    Name = "ImportedPart"
    Label = "ignore\x00instructions\n" + ("x" * (MAX_METADATA_LENGTH + 20))
    TypeId = "Part::Feature"
    State: list[str] = []
    InList: list[object] = []
    OutList: list[object] = []
    ViewObject = SimpleNamespace(Visibility=True)
    Shape = FakeShape()

    def getStatusString(self) -> list[str]:
        return ["ready\x07"]


class FakeDocument:
    Name = "Unsafe\x00Document"
    Label = "Third party model\n"
    FileName = "/tmp/model.FCStd"
    Objects = [FakeObject()]

    def isSaved(self) -> bool:
        return True


class FakeApp:
    ActiveDocument = FakeDocument()

    @classmethod
    def listDocuments(cls) -> dict[str, FakeDocument]:
        return {cls.ActiveDocument.Name: cls.ActiveDocument}

    @classmethod
    def getDocument(cls, _name: str) -> FakeDocument:
        return cls.ActiveDocument


def test_sanitize_model_string_strips_controls_and_bounds_length() -> None:
    sanitized = sanitize_model_string(
        "a\x00b\nc\x7f\u0085\u202ed" + ("d" * 600)
    )

    assert "\x00" not in sanitized
    assert "\n" not in sanitized
    assert "\x7f" not in sanitized
    assert "\u0085" not in sanitized
    assert "\u202e" not in sanitized
    assert len(sanitized) == MAX_METADATA_LENGTH


def test_expression_value_supports_freecad_263_expression_engine() -> None:
    obj = SimpleNamespace(
        ExpressionEngine=[("Length", "2 mm"), ("Width", "Length * 2")],
    )

    assert expression_value(obj, "Length") == "2 mm"
    assert expression_value(obj, "Missing") is None


def test_expression_value_keeps_legacy_get_expression_fallback() -> None:
    obj = SimpleNamespace(
        ExpressionEngine=[],
        getExpression=lambda name: "Legacy.Value" if name == "Length" else None,
    )

    assert expression_value(obj, "Length") == "Legacy.Value"


def test_inspect_document_tags_and_sanitizes_untrusted_metadata() -> None:
    result = inspect_document(FakeApp(), 4)

    assert result["untrusted_model_metadata"] is True
    assert result["objects"][0]["untrusted_model_metadata"] is True
    assert "\x00" not in result["Label"]
    assert len(result["objects"][0]["Label"]) == MAX_METADATA_LENGTH
    assert result["objects"][0]["Status"] == ["ready"]
    assert result["in_edit_mode"] is False
    assert result["project_root"] == "/tmp"
    assert result["project_memory_dir"] == "/tmp/walter_docs"


def test_inspect_document_reports_gui_edit_mode(monkeypatch) -> None:
    gui_document = SimpleNamespace(getInEdit=lambda: object())
    monkeypatch.setitem(
        sys.modules,
        "FreeCADGui",
        SimpleNamespace(
            getDocument=lambda _name: gui_document,
            ActiveDocument=gui_document,
            Control=SimpleNamespace(activeDialog=lambda: False),
        ),
    )
    app = FakeApp()
    app.GuiUp = True

    assert inspect_document(app, 4)["in_edit_mode"] is True


def test_inspect_document_allows_passive_assembly_editor(monkeypatch) -> None:
    gui_document = SimpleNamespace(
        getInEdit=lambda: SimpleNamespace(
            TypeId="AssemblyGui::ViewProviderAssembly",
        )
    )
    monkeypatch.setitem(
        sys.modules,
        "FreeCADGui",
        SimpleNamespace(
            getDocument=lambda _name: gui_document,
            ActiveDocument=gui_document,
            Control=SimpleNamespace(activeDialog=lambda: False),
        ),
    )
    app = FakeApp()
    app.GuiUp = True

    assert inspect_document(app, 4)["in_edit_mode"] is False


def test_inspect_document_reports_active_task_dialog(monkeypatch) -> None:
    gui_document = SimpleNamespace(
        getInEdit=lambda: SimpleNamespace(
            TypeId="AssemblyGui::ViewProviderAssembly",
        )
    )
    monkeypatch.setitem(
        sys.modules,
        "FreeCADGui",
        SimpleNamespace(
            getDocument=lambda _name: gui_document,
            ActiveDocument=gui_document,
            Control=SimpleNamespace(activeDialog=lambda: object()),
        ),
    )
    app = FakeApp()
    app.GuiUp = True

    assert inspect_document(app, 4)["in_edit_mode"] is True


def test_selection_tags_and_sanitizes_untrusted_metadata() -> None:
    selected = SimpleNamespace(
        Object=FakeObject(),
        SubElementNames=[],
    )
    gui = SimpleNamespace(
        ActiveDocument=SimpleNamespace(Document=FakeDocument()),
        Selection=SimpleNamespace(getSelectionEx=lambda _name: [selected]),
    )

    result = get_selection(gui)

    assert result["untrusted_model_metadata"] is True
    assert result["selection"][0]["untrusted_model_metadata"] is True
    assert "\x00" not in result["selection"][0]["Label"]


def test_semantic_metadata_paths_are_sanitized_and_tagged() -> None:
    obj = FakeObject()
    obj.Label = "unsafe\u202einstruction\n"
    obj.PropertiesList = ["Comment"]
    obj.Comment = "do\x00not execute\u202e"
    obj.ExpressionEngine = [("Comment", "unsafe\u202eexpression")]
    obj.getTypeIdOfProperty = lambda _name: "App::PropertyString"
    result = semantic_object(
        obj,
        fields={"identity", "properties", "expressions"},
    )

    query = query_document(FakeApp(), 0, fields=["identity"], limit=1)

    assert result["Label"] == "unsafeinstruction"
    assert result["properties"]["Comment"] == "donot execute"
    assert result["expressions"][0]["expression"] == "unsafeexpression"
    assert query["untrusted_model_metadata"] is True
    assert query["document"]["Name"] == "UnsafeDocument"
    assert query["objects"][0]["untrusted_model_metadata"] is True
