"""Report pairwise native assembly clearances, fit bands, and interferences."""

from __future__ import annotations

from typing import Any


def run(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    from walter_bridge.analysis import compute_clearance_matrix

    return compute_clearance_matrix(
        document,
        params["object_names"],
        interference_threshold=params["interference_threshold"],
        contact_max_mm=params.get("contact_max_mm", 0.05),
        tight_fit_max_mm=params.get("tight_fit_max_mm", 0.20),
        clearance_fit_max_mm=params.get("clearance_fit_max_mm", 0.50),
    )
