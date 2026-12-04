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
