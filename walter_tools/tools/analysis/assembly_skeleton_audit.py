"""Audit multi-document assembly skeleton, links, binders, joints, and clearances."""

from __future__ import annotations

from typing import Any


def run(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    from walter_bridge.analysis import audit_assembly_skeleton

    return audit_assembly_skeleton(document, params)
