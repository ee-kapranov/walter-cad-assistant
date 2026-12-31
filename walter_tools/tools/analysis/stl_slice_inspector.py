"""Token-first STL/3MF and live-model cross-section slice inspector for FDM QA."""

from __future__ import annotations

from typing import Any


def run(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    from walter_bridge.analysis import inspect_stl_slices

    return inspect_stl_slices(document, params)
