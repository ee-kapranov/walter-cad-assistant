"""Unit tests for assembly skeleton audit, fit classification, and verification wiring."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

import walter_mcp.server  # noqa: F401
from walter_bridge.assembly_audit import (
    build_assembly_skeleton_verification_payload,
    classify_clearance,
)
from walter_bridge.protocol import WalterRpcError
from walter_mcp.tools._helpers import _auto_record_assembly_skeleton_verification
from walter_mcp.toolsets import (
    CAM,
    CORE,
    DFM,
    EXPORT,
    FEM,
    LOCAL,
    MODELING,
    READ_ONLY,
    ROBOTICS,
)
from walter_tools.sdk import validate_tool_source

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOLS_ROOT = REPO_ROOT / "walter_tools"


def _registry_entry(tool_id: str) -> dict[str, Any]:
    registry = json.loads((TOOLS_ROOT / "registry.json").read_text(encoding="utf-8"))
    for entry in registry["tools"]:
        if entry["id"] == tool_id:
            return entry
    raise AssertionError(f"Tool {tool_id!r} not found in registry.json")


@pytest.mark.parametrize(
    ("tool_id", "rel_path"),
    [
        (
            "assembly_clearance_matrix",
            "tools/analysis/assembly_clearance_matrix.py",
        ),
        (
            "assembly_skeleton_audit",
            "tools/analysis/assembly_skeleton_audit.py",
        ),
    ],
)
def test_analysis_tools_pass_ast_gate_and_sha256(tool_id: str, rel_path: str) -> None:
    source_path = TOOLS_ROOT / rel_path
    source = source_path.read_text(encoding="utf-8")
    validate_tool_source(source)
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    entry = _registry_entry(tool_id)
    assert entry["source_sha256"] == digest
    assert entry["test_status"] == "passing"


@pytest.mark.parametrize(
    ("distance", "interference", "expected"),
    [
        (0.0, True, "interference"),
        (-0.1, False, "interference"),
        (0.0, False, "contact"),
        (0.05, False, "contact"),
        (0.06, False, "tight_fit"),
        (0.20, False, "tight_fit"),
        (0.21, False, "clearance_fit"),
        (0.50, False, "clearance_fit"),
        (0.51, False, "free"),
    ],
)
def test_classify_clearance_boundaries(
    distance: float, interference: bool, expected: str
) -> None:
    assert classify_clearance(distance, interference=interference) == expected


def test_classify_clearance_rejects_invalid_thresholds() -> None:
    with pytest.raises(WalterRpcError, match="Fit thresholds must satisfy"):
        classify_clearance(0.1, contact_max_mm=0.3, tight_fit_max_mm=0.2)
    with pytest.raises(WalterRpcError, match="finite"):
        classify_clearance(float("nan"))


def test_build_verification_payload_and_auto_record(tmp_path: Path) -> None:
    fcstd_path = tmp_path / "03_assemblies" / "03_assembly.FCStd"
    fcstd_path.parent.mkdir(parents=True)
    fcstd_path.write_bytes(b"stub")

    result: dict[str, Any] = {
        "document_name": "AssemblyDoc",
        "file_path": str(fcstd_path),
        "pass_checks": False,
        "findings": [
            {
                "severity": "critical",
                "code": "ASSEMBLY_INTERFERENCE",
                "document": "AssemblyDoc",
                "object_name": "PartALink <-> PartBLink",
                "detail": "Overlap volume 12.5 mm^3",
            }
        ],
        "summary": {
            "document_count": 3,
            "partial_document_count": 0,
            "broken_link_count": 0,
            "broken_binder_count": 0,
            "broken_expression_count": 0,
            "assembly_count": 1,
            "joint_count": 2,
            "broken_joint_count": 0,
            "clearance_pair_count": 1,
            "interference": True,
            "fit_summary": {
                "interference": 1,
                "contact": 0,
                "tight_fit": 0,
                "clearance_fit": 0,
                "free": 0,
            },
            "finding_count": 1,
            "pass_checks": False,
        },
    }

    payload = build_assembly_skeleton_verification_payload(result, part_ref="MainAssembly")
    assert payload["check_type"] == "geometry"
    assert payload["status"] == "fail"
    assert payload["part_ref"] == "MainAssembly"
    assert payload["metrics"]["fit_interference"] == 1
    assert len(payload["defects"]) == 1

    _auto_record_assembly_skeleton_verification(
        result,
        tool_params={"assembly_name": "MainAssembly"},
    )
    assert "verification_log_warning" not in result
    assert "verification_record_id" in result
    verification_md = tmp_path / "walter_docs" / "VERIFICATION.md"
    verification_json = tmp_path / "walter_docs" / "verification.json"
    assert verification_md.is_file()
    assert verification_json.is_file()
    stored = json.loads(verification_json.read_text(encoding="utf-8"))
    assert stored["entries"][0]["source"] == "auto:assembly_skeleton_audit"
    assert stored["entries"][0]["status"] == "fail"


def test_auto_record_warns_without_saved_file_path() -> None:
    result: dict[str, Any] = {
        "document_name": "Unsaved",
        "file_path": None,
        "pass_checks": True,
        "findings": [],
        "summary": {"pass_checks": True},
    }
    _auto_record_assembly_skeleton_verification(result, tool_params={})
    assert "saved active FCStd document" in result["verification_log_warning"]


def test_mcp_tool_budgets_unchanged() -> None:
    unique_tools = CORE | MODELING | LOCAL | READ_ONLY | DFM | FEM | CAM | EXPORT | ROBOTICS
    assert len(unique_tools) == 76
    assert len(LOCAL) == 16
