from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from walter_bridge import cam
from walter_bridge.protocol import WalterRpcError


def test_validate_gcode_rejects_missing_safety_values() -> None:
    result = cam.validate_gcode("G1 X101 Y0 Z-1\n", (-100.0, 100.0, -100.0, 100.0, 0.0, 100.0))
    assert result["valid"] is False
    codes = {item["code"] for item in result["violations"]}
    assert "XY_STOCK_BOUNDS" in codes
    assert "NEGATIVE_STOCK_CRASH" in codes
    assert "ZERO_OR_MISSING_SPINDLE_RPM" in codes
    assert "ZERO_OR_MISSING_FEED" in codes
    assert "MISSING_SAFE_RETRACT" in codes


def test_validate_gcode_accepts_safe_motion_and_values() -> None:
    result = cam.validate_gcode(
        "G21\nG0 Z5\nS12000\nF600\nG1 X10 Y10 Z5\nM5\n",
        (-100.0, 100.0, -100.0, 100.0, 0.0, 100.0),
    )
    assert result["valid"] is True


def test_export_gcode_rejects_existing_output_without_overwrite(tmp_path) -> None:
    output = tmp_path / "job.nc"
    output.write_text("existing", encoding="ascii")
    job = SimpleNamespace(Name="CAMJob")
    document = SimpleNamespace(getObject=lambda name: job if name == "CAMJob" else None)
    with pytest.raises(WalterRpcError) as exc_info:
        cam.export_gcode(
            document,
            {
                "job_name": "CAMJob",
                "post_processor": "grbl",
                "output_path": str(output),
                "stock_bounds": [-100, 100, -100, 100, 0, 100],
                "expected_revision": 1,
            },
        )
    assert exc_info.value.error_code == "OUTPUT_EXISTS"


def test_get_cam_capabilities_reports_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable() -> Any:
        raise WalterRpcError("NO_COMPATIBLE_WORKBENCH", "CAM unavailable")

    monkeypatch.setattr(cam, "resolve_cam_module", unavailable)
    result = cam.get_cam_capabilities()
    assert result["status"] == "unavailable"
    assert result["module_aliases"] == ["CAM", "Path"]
