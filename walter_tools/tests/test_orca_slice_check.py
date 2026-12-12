from __future__ import annotations

from pathlib import Path
from typing import Any

import FreeCAD as App
import pytest


@pytest.fixture
def box_document() -> Any:
    name = "WalterOrcaSliceTest"
    if name in App.listDocuments():
        App.closeDocument(name)
    document = App.newDocument(name)
    body = document.addObject("PartDesign::Body", "Body")
    box = body.newObject("PartDesign::AdditiveBox", "Box")
    box.Length = 20.0
    box.Width = 10.0
    box.Height = 5.0
    body.Tip = box
    document.recompute()
    yield document
    if name in App.listDocuments():
        App.closeDocument(name)


def test_orca_slice_check_missing_binary_is_structured(
    box_document: Any,
    tmp_path: Path,
) -> None:
    from walter_tools.tools.export.orca_slice_check import run

    with pytest.raises(Exception) as exc_info:
        run(
            box_document,
            {
                "object_names": ["Box"],
                "output_3mf": str(tmp_path / "box.3mf"),
                "orca_slicer_binary": "/missing/orca-slicer",
                "overwrite": True,
            },
        )
    assert getattr(exc_info.value, "error_code", "") in {
        "SLICER_UNAVAILABLE",
        "SLICER_FAILED",
    }
