from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

import walter_bridge.slicer as slicer_module
from walter_bridge.dfm_profiles import vendor_profile
from walter_bridge.drawing import export_techdraw_pdf
from walter_bridge.protocol import WalterRpcError
from walter_mcp.toolsets import resolve_toolsets


def test_vendor_profile_loader_is_monotonic_and_named() -> None:
    profile = vendor_profile("sendcutsend")
    assert profile is not None
    assert profile["name"] == "sendcutsend"
    assert profile["rules"]["closed_contour_required"] is True
    assert vendor_profile(None) is None


def test_vendor_profile_rejects_unknown_profile() -> None:
    with pytest.raises(WalterRpcError) as exc_info:
        vendor_profile("unknown-fab")
    assert exc_info.value.error_code == "INVALID_REQUEST"


class FakeBox:
    def __init__(self) -> None:
        self.XLength = 20.0
        self.YLength = 10.0
        self.ZLength = 5.0


class FakePage:
    TypeId = "TechDraw::DrawPage"
    State = ["Up-to-date"]

    def exportPdf(self, path: str) -> None:
        Path(path).write_bytes(b"%PDF-1.7\nPhase7")

    def exportSvg(self, path: str) -> None:
        Path(path).write_text("<svg></svg>", encoding="utf-8")


class FakeDrawingDocument:
    Name = "Phase7Drawing"

    def __init__(self) -> None:
        self.page = FakePage()
        self.projection_group = SimpleNamespace(Views=[])

    def recompute(self) -> None:
        return None

    def getObject(self, name: str) -> FakePage | None:
        if name == "WALTERDrawing":
            return self.page
        if name == "WALTERDrawingProjections":
            return self.projection_group
        return None


def test_export_techdraw_pdf_writes_pdf_and_preview(tmp_path: Path) -> None:
    pdf_path = tmp_path / "sheet.pdf"
    preview_path = tmp_path / "sheet.png"
    result = export_techdraw_pdf(
        SimpleNamespace(),
        FakeDrawingDocument(),
        7,
        {
            "page_name": "WALTERDrawing",
            "output_path": str(pdf_path),
            "preview_path": str(preview_path),
            "deadline_ms": 1000,
            "overwrite": False,
        },
    )
    assert result["verified"] is True
    assert result["state_revision"] == 7
    assert pdf_path.read_bytes().startswith(b"%PDF")
    assert preview_path.is_file()


def test_export_techdraw_pdf_rejects_layout_before_writing(tmp_path: Path) -> None:
    document = FakeDrawingDocument()
    document.projection_group.Views = [
        SimpleNamespace(
            Label="Front",
            X=5.0,
            Y=50.0,
            Width=20.0,
            Height=20.0,
        )
    ]
    pdf_path = tmp_path / "sheet.pdf"

    with pytest.raises(WalterRpcError) as exc_info:
        export_techdraw_pdf(
            SimpleNamespace(),
            document,
            7,
            {
                "page_name": "WALTERDrawing",
                "output_path": str(pdf_path),
                "overwrite": False,
            },
        )

    assert exc_info.value.error_code == "VERIFICATION_FAILED"
    assert not pdf_path.exists()


class FakeSliceObject:
    Name = "Box"
    Label = "Box"


class FakeSliceDocument:
    Name = "Phase7Slice"
    Objects = [FakeSliceObject()]


def test_slice_for_3d_printing_missing_orca_is_structured(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output_3mf = tmp_path / "part.3mf"
    monkeypatch.setattr(
        slicer_module,
        "export_manufacturing",
        lambda *_args, **_kwargs: {
            "output_path": str(output_3mf),
            "verified": True,
        },
    )
    with pytest.raises(WalterRpcError) as exc_info:
        slicer_module.slice_for_3d_printing(
            SimpleNamespace(),
            FakeSliceDocument(),
            3,
            {
                "object_names": ["Box"],
                "output_3mf": str(output_3mf),
                "orca_slicer_binary": "/missing/orca-slicer",
            },
        )
    assert exc_info.value.error_code in {"SLICER_UNAVAILABLE", "SLICER_FAILED"}


def test_phase7_slicer_and_drawing_are_export_toolset() -> None:
    tools = resolve_toolsets("export")
    assert "export_techdraw_pdf" in tools
    assert "slice_for_3d_printing" in tools
