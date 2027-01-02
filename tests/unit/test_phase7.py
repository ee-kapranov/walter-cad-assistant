from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

import walter_bridge.slicer as slicer_module
from walter_bridge.dfm_profiles import vendor_profile
from walter_bridge.drawing import export_techdraw_pdf
from walter_bridge.protocol import WalterRpcError
from walter_mcp.toolsets import resolve_toolsets


@pytest.mark.parametrize(
    "profile_name",
    ["sendcutsend", "xometry_eu", "laserhub_eu", "ua_workshop"],
)
def test_vendor_profile_loader_is_monotonic_and_named(profile_name: str) -> None:
    profile = vendor_profile(profile_name)
    assert profile is not None
    assert profile["name"] == profile_name
    assert profile["rules"]["closed_contour_required"] is True
    assert vendor_profile(None) is None


@pytest.mark.parametrize("profile_name", ["unknown-fab", "pcbway", "jlcpcb"])
def test_vendor_profile_rejects_unknown_profile(profile_name: str) -> None:
    with pytest.raises(WalterRpcError) as exc_info:
        vendor_profile(profile_name)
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
    output_3mf = tmp_path / "nested" / "part.3mf"
    monkeypatch.setattr(
        slicer_module,
        "export_manufacturing",
        lambda *_args, **_kwargs: {
            "output_path": str(output_3mf),
            "verified": True,
        },
    )
    monkeypatch.delenv("WALTER_ORCASLICER_BINARY", raising=False)
    monkeypatch.setattr(slicer_module.shutil, "which", lambda _name: None)
    monkeypatch.setattr(slicer_module, "_discover_orca_appimage", lambda: None)

    # Auto-creates missing parent directory and returns SLICER_UNAVAILABLE when none found
    with pytest.raises(WalterRpcError) as exc_info:
        slicer_module.slice_for_3d_printing(
            SimpleNamespace(),
            FakeSliceDocument(),
            3,
            {
                "object_names": ["Box"],
                "output_3mf": str(output_3mf),
            },
        )
    assert output_3mf.parent.is_dir()
    assert exc_info.value.error_code == "SLICER_UNAVAILABLE"


def test_slice_for_3d_printing_uses_orcaslicer_2x_cli_and_parses_statistics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import json
    import subprocess

    output_3mf = tmp_path / "auto_dir" / "box.3mf"
    user_process = tmp_path / "user_process.json"
    user_process.write_text(
        json.dumps(
            {
                "type": "process",
                "name": "MyCustomProcess",
                "inherits": "0.20mm Standard @Creality K1C",
                "wall_loops": "4",
            }
        ),
        encoding="utf-8",
    )
    captured: dict[str, object] = {}

    def fake_export(_app, _doc, _rev, params):
        target = Path(params["output_path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"fake3mf")
        return {"output_path": str(target), "verified": True}

    def fake_run(cmd, **_kwargs):
        captured["cmd"] = list(cmd)
        # Verify flattened JSONs were passed and 'inherits' stripped
        load_idx = cmd.index("--load-settings") + 1
        machine_p, process_p = [Path(p) for p in cmd[load_idx].split(";")]
        fil_p = Path(cmd[cmd.index("--load-filaments") + 1])
        captured["machine"] = json.loads(machine_p.read_text(encoding="utf-8"))
        captured["process"] = json.loads(process_p.read_text(encoding="utf-8"))
        captured["filament"] = json.loads(fil_p.read_text(encoding="utf-8"))

        out_dir = Path(cmd[cmd.index("--outputdir") + 1])
        stats = {
            "summary": {
                "time": 1200.5,
                "travel_time": 180.25,
                "volume": 50000.0,
                "weight": 63.5,
                "layer_count": 100,
                "filaments": [
                    {
                        "length": 20800.1,
                        "support": {"volume": 2500.0},
                    }
                ],
                "features": {
                    "Outer wall": {"time": 300.0, "weight": 15.2},
                    "Inner wall": {"time": 400.0, "weight": 20.1},
                },
            },
            "layers": [
                {"z": 1.0, "time": 100.0, "travel_time": 10.0, "volume": 5000.0, "weight": 6.35},
                {"z": 2.0, "time": 200.0, "travel_time": 20.0, "volume": 10000.0, "weight": 12.7},
                {"z": 10.0, "time": 300.0, "travel_time": 30.0, "volume": 15000.0, "weight": 19.05},
            ],
        }
        (out_dir / "plate_1.statistics.json").write_text(json.dumps(stats), encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(slicer_module, "export_manufacturing", fake_export)
    monkeypatch.setattr(slicer_module.subprocess, "run", fake_run)

    result = slicer_module.slice_for_3d_printing(
        SimpleNamespace(),
        FakeSliceDocument(),
        7,
        {
            "object_names": ["Box"],
            "output_3mf": str(output_3mf),
            "printer_profile": "creality_k1c",
            "process_profile": str(user_process),
            "nozzle_mm": 0.4,
            "layer_height_mm": 0.28,
            "speed_mm_s": 200,
            "infill_percent": 0,
            "material": "PETG",
            "orca_slicer_binary": "/opt/orca/OrcaSlicer.AppImage",
            "z_bands": [
                {"label": "Floor", "z_min": 0.0, "z_max": 3.0},
                {"label": "Walls", "z_min": 3.0, "z_max": 20.0},
            ],
        },
    )

    cmd = captured["cmd"]
    assert isinstance(cmd, list)
    assert "--printer" not in cmd
    assert "--filament" not in cmd
    assert "--load-settings" in cmd
    assert "--load-filaments" in cmd
    assert "--export-statistics" in cmd
    assert captured["machine"]["printer_model"] == "Creality K1C"
    assert captured["machine"]["nozzle_diameter"] == ["0.4"]
    assert "inherits" not in captured["process"]
    assert captured["process"]["wall_loops"] == "4"
    assert captured["process"]["layer_height"] == "0.28"
    assert captured["process"]["outer_wall_speed"] == "200"
    assert captured["process"]["sparse_infill_density"] == "0%"
    assert captured["filament"]["filament_type"] == ["PETG"]
    assert result["print_time_seconds"] == pytest.approx(1200.5)
    assert result["travel_time_seconds"] == pytest.approx(180.25)
    assert result["filament_grams"] == pytest.approx(63.5)
    assert result["filament_length_mm"] == pytest.approx(20800.1)
    assert result["layer_count"] == 100
    assert result["support_volume_ratio"] == pytest.approx(0.05)
    assert result["feature_breakdown"]["Outer wall"] == {"time_s": 300.0, "weight_g": 15.2}
    assert result["z_band_breakdown"] == [
        {
            "label": "Floor",
            "z_min": 0.0,
            "z_max": 3.0,
            "layer_count": 2,
            "time_seconds": 300.0,
            "time_share_pct": pytest.approx(24.99, abs=0.01),
            "travel_time_seconds": 30.0,
            "volume_mm3": 15000.0,
            "weight_grams": 19.05,
        },
        {
            "label": "Walls",
            "z_min": 3.0,
            "z_max": 20.0,
            "layer_count": 1,
            "time_seconds": 300.0,
            "time_share_pct": pytest.approx(24.99, abs=0.01),
            "travel_time_seconds": 30.0,
            "volume_mm3": 15000.0,
            "weight_grams": 19.05,
        },
    ]
    assert result["gcode_output"] is None
    assert result["state_revision"] == 7


def test_phase7_slicer_and_drawing_are_export_toolset() -> None:
    tools = resolve_toolsets("export")
    assert "export_techdraw_pdf" in tools
    assert "slice_for_3d_printing" in tools
