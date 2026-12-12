from __future__ import annotations

import struct
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from walter_bridge.ecad import run_kicad_checks
from walter_bridge.exporter import _export_glb
from walter_bridge.protocol import WalterRpcError
from walter_bridge.robotics import export_robotics_model
from walter_tools.tools.export.blender_render import run as render_blender


class _Vector:
    def __init__(self, x: float, y: float, z: float) -> None:
        self.x = x
        self.y = y
        self.z = z


class _BoundBox:
    XLength = 100.0
    YLength = 10.0
    ZLength = 5.0
    XMin = 0.0
    YMin = 0.0
    ZMin = 0.0
    XMax = 100.0
    YMax = 10.0
    ZMax = 5.0
    Center = _Vector(50.0, 5.0, 2.5)


class _Shape:
    Volume = 5000.0
    BoundBox = _BoundBox()

    def tessellate(self, _deviation: float) -> tuple[list[_Vector], list[tuple[int, int, int]]]:
        vertices = [
            _Vector(0.0, 0.0, 0.0),
            _Vector(100.0, 0.0, 0.0),
            _Vector(100.0, 10.0, 0.0),
        ]
        return vertices, [(0, 1, 2)]


class _Object:
    def __init__(self, name: str) -> None:
        self.Name = name
        self.Label = name
        self.Shape = _Shape()


class _Document:
    Name = "Phase9"

    def __init__(self) -> None:
        self.Objects = [_Object("Plate1"), _Object("Plate2")]

    def getObject(self, name: str) -> _Object | None:
        return next((obj for obj in self.Objects if obj.Name == name), None)


def test_glb_export_has_valid_gltf_header_and_parity(tmp_path: Path) -> None:
    output = tmp_path / "assembly.glb"

    _source, verification = _export_glb(
        [_Shape(), _Shape()],
        ["Plate1", "Plate2"],
        output,
        0.05,
    )

    payload = output.read_bytes()
    magic, version, length = struct.unpack("<4sII", payload[:12])
    assert magic == b"glTF"
    assert version == 2
    assert length == len(payload)
    assert verification["passed"] is True
    assert verification["gltf_version"] == 2


def test_robotics_export_writes_parseable_urdf(tmp_path: Path) -> None:
    document = _Document()
    output = tmp_path / "robot.urdf"

    result = export_robotics_model(
        document,
        12,
        {
            "format": "urdf",
            "object_names": ["Plate1", "Plate2"],
            "output_path": str(output),
            "joint_axis": [0.0, 0.0, 1.0],
        },
    )

    payload = output.read_text(encoding="utf-8")
    assert '<?xml' in payload
    assert "<robot" in payload
    assert "<joint" in payload
    assert result["verified"] is True
    assert result["state_revision"] == 12


def test_kicad_cli_missing_is_structured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("walter_bridge.ecad.shutil.which", lambda _name: None)

    with pytest.raises(WalterRpcError, match="kicad-cli") as exc_info:
        run_kicad_checks({"input_path": "/tmp/board.kicad_pcb", "check": "drc"})

    assert exc_info.value.error_code == "TOOL_NOT_FOUND"


def test_blender_render_reports_missing_binary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "model.glb"
    source.write_bytes(b"glTF")
    monkeypatch.setattr("walter_tools.tools.export.blender_render.shutil.which", lambda _name: None)

    result = render_blender(
        {
            "input_path": str(source),
            "output_path": str(tmp_path / "studio.png"),
        }
    )

    assert result["status"] == "blender_unavailable"
    assert result["rendered"] is False
