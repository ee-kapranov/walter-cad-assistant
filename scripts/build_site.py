#!/usr/bin/env python3
"""Sync repository metadata into static assets for the W.A.L.T.E.R. website."""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import tomllib

ROOT = Path(__file__).resolve().parents[1]
PYPROJECT_PATH = ROOT / "pyproject.toml"
MCP_SERVER_PATH = ROOT / "walter_mcp" / "server.py"
REGISTRY_PATH = ROOT / "walter_tools" / "registry.json"
ADR_README_PATH = ROOT / "docs" / "adr" / "README.md"
VERIFY_SCRIPT_PATH = ROOT / "scripts" / "verify_local.sh"
BRIDGE_RUNTIME_PATH = ROOT / "walter_bridge" / "runtime.py"

OUTPUT_JSON_PATH = ROOT / "docs" / "assets" / "data" / "site-data.json"
OUTPUT_JS_PATH = ROOT / "docs" / "assets" / "js" / "site-data.js"

MCP_CATEGORY_MAP: dict[str, str] = {
    # Modeling
    "create_body": "Modeling",
    "attach_reference_image": "Modeling",
    "create_box": "Modeling",
    "resize_box": "Modeling",
    "create_varset": "Modeling",
    "set_parameter": "Modeling",
    "set_object_property": "Modeling",
    "create_sketch": "Modeling",
    "add_sketch_geometry_and_constraints": "Modeling",
    "add_datum_plane": "Modeling",
    "add_pad": "Modeling",
    "add_pocket": "Modeling",
    "add_revolution": "Modeling",
    "add_loft": "Modeling",
    "add_pattern": "Modeling",
    "add_dressup": "Modeling",
    "add_countersunk_hole_pattern": "Modeling",
    # Inspection & Lifecycle
    "bridge_hello": "Inspection & Lifecycle",
    "list_toolsets": "Inspection & Lifecycle",
    "inspect_document": "Inspection & Lifecycle",
    "query_document": "Inspection & Lifecycle",
    "get_selection": "Inspection & Lifecycle",
    "capture_viewport": "Inspection & Lifecycle",
    "get_workbench_capabilities": "Inspection & Lifecycle",
    "get_fem_capabilities": "Inspection & Lifecycle",
    "get_request_status": "Inspection & Lifecycle",
    "set_agent_status": "Inspection & Lifecycle",
    "get_agent_status": "Inspection & Lifecycle",
    "get_background_job_status": "Inspection & Lifecycle",
    "cancel_background_job": "Inspection & Lifecycle",
    "get_mcp_audit_summary": "Inspection & Lifecycle",
    "get_mcp_result": "Inspection & Lifecycle",
    "query_mcp_result": "Inspection & Lifecycle",
    "query_mcp_audit": "Inspection & Lifecycle",
    "get_project_memory": "Inspection & Lifecycle",
    "query_project_memory": "Inspection & Lifecycle",
    "append_project_memory": "Inspection & Lifecycle",
    "get_project_handoff": "Inspection & Lifecycle",
    "save_project_handoff": "Inspection & Lifecycle",
    "get_verification_results": "Inspection & Lifecycle",
    "query_verification_results": "Inspection & Lifecycle",
    "record_verification_result": "Inspection & Lifecycle",
    "create_document": "Inspection & Lifecycle",
    "save_document_as": "Inspection & Lifecycle",
    "open_document": "Inspection & Lifecycle",
    "activate_document": "Inspection & Lifecycle",
    "cleanup_model_tree": "Inspection & Lifecycle",
    "query_sub_elements": "Inspection & Lifecycle",
    # Audit & DFM
    "audit_geometry": "Audit & DFM",
    "brep_local_clearance": "Audit & DFM",
    "audit_dfm": "Audit & DFM",
    # FEM
    "run_fem_analysis": "FEM",
    # Assembly & SheetMetal
    "create_assembly": "Assembly & SheetMetal",
    "add_assembly_component": "Assembly & SheetMetal",
    "add_assembly_joint": "Assembly & SheetMetal",
    "add_sheetmetal_base_wall": "Assembly & SheetMetal",
    "add_sheetmetal_bend": "Assembly & SheetMetal",
    "unfold_sheetmetal": "Assembly & SheetMetal",
    "add_fastener": "Assembly & SheetMetal",
    "add_fastener_to_holes": "Assembly & SheetMetal",
    # CAM
    "get_cam_capabilities": "CAM",
    "create_cam_job": "CAM",
    "add_cam_toolbit": "CAM",
    "add_cam_operation": "CAM",
    "inspect_cam_job": "CAM",
    "export_gcode": "CAM",
    # Export & Docs
    "export_manufacturing": "Export & Docs",
    "export_semantic_snapshot": "Export & Docs",
    "create_techdraw_page": "Export & Docs",
    "export_techdraw_pdf": "Export & Docs",
    "slice_for_3d_printing": "Export & Docs",
    "export_robotics_model": "Export & Docs",
    # Tools & Python
    "search_reusable_tools": "Tools & Python",
    "run_reusable_tool": "Tools & Python",
    "execute_freecad_python": "Tools & Python",
    "search_engineering_knowledge": "Tools & Python",
    "record_engineering_lesson": "Tools & Python",
}


def _is_server_tool_decorator(node: ast.AST) -> bool:
    if isinstance(node, ast.Call):
        node = node.func
    return (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "server"
        and node.attr == "tool"
    )


def iter_mcp_tool_paths(path: Path = MCP_SERVER_PATH) -> list[Path]:
    """Return all Python modules scanned for @server.tool definitions."""
    if path.is_dir():
        return sorted(path.glob("*.py"))
    tools_dir = path.parent / "tools"
    if path == MCP_SERVER_PATH and tools_dir.is_dir():
        return [path, *sorted(tools_dir.glob("*.py"))]
    return [path]


def extract_mcp_tools(path: Path = MCP_SERVER_PATH) -> list[dict[str, Any]]:
    """Extract all @server.tool definitions from walter_mcp/server.py and tools/."""
    tools: list[dict[str, Any]] = []
    for module_path in iter_mcp_tool_paths(path):
        tree = ast.parse(module_path.read_text(encoding="utf-8"))
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef):
                continue
            if not any(_is_server_tool_decorator(dec) for dec in node.decorator_list):
                continue
            name = node.name
            if name not in MCP_CATEGORY_MAP:
                raise ValueError(
                    f"Unmapped MCP tool {name!r} in {module_path}. Add it to MCP_CATEGORY_MAP."
                )
            docstring = ast.get_docstring(node) or ""
            summary = " ".join(docstring.splitlines()[0].split()) if docstring else ""

            args = node.args.args
            defaults_offset = len(args) - len(node.args.defaults)
            required_params: list[str] = []
            optional_params: list[str] = []
            for index, arg in enumerate(args):
                if index < defaults_offset:
                    required_params.append(arg.arg)
                else:
                    optional_params.append(arg.arg)

            tools.append(
                {
                    "name": name,
                    "category": MCP_CATEGORY_MAP[name],
                    "description": summary,
                    "required_params": required_params,
                    "optional_params": optional_params,
                }
            )
    return tools


def extract_reusable_tools(path: Path = REGISTRY_PATH) -> list[dict[str, Any]]:
    """Extract promoted tool entries from walter_tools/registry.json."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    tools: list[dict[str, Any]] = []
    for entry in payload.get("tools", []):
        required_params = list(entry.get("parameters", {}).get("required", []))
        tools.append(
            {
                "id": entry["id"],
                "category": entry["category"],
                "description": entry["description"],
                "tags": entry.get("tags", []),
                "test_status": entry.get("test_status", "untested"),
                "verified_freecad_version": entry.get("verified_freecad_version", ""),
                "native_objects_created": entry.get("native_objects_created", []),
                "required_params": required_params,
            }
        )
    return tools


def extract_adrs(path: Path = ADR_README_PATH) -> list[dict[str, Any]]:
    """Parse ADR rows from docs/adr/README.md."""
    adrs: list[dict[str, Any]] = []
    row_pattern = re.compile(r"^\|(.+)\|$")
    link_pattern = re.compile(r"^\[(ADR-\d{4})]\(([^)]+)\)$")

    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not row_pattern.match(stripped):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) < 5:
            continue
        id_cell = cells[0]
        if id_cell in {"ID", ":---", "---"} or set(id_cell) <= {":", "-"}:
            continue

        link_match = link_pattern.match(id_cell)
        if link_match:
            adr_id = link_match.group(1)
            href: str | None = f"adr/{link_match.group(2)}"
        else:
            adr_id = id_cell
            href = None

        modules = [m.strip().strip("`") for m in cells[4].split(",") if m.strip()]
        adrs.append(
            {
                "id": adr_id,
                "href": href,
                "title": cells[1],
                "status": cells[2],
                "date": cells[3],
                "affected_modules": modules,
            }
        )
    return adrs


def _count_ast_tests(paths: list[Path]) -> tuple[int, int]:
    """Return (test_function_count, test_file_count) across directories."""
    func_count = 0
    file_count = 0
    for base in paths:
        for test_file in sorted(base.rglob("test_*.py")):
            file_count += 1
            tree = ast.parse(test_file.read_text(encoding="utf-8"))
            func_count += sum(
                1
                for node in ast.walk(tree)
                if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
            )
    return func_count, file_count


def _collect_unit_test_count() -> int:
    """Collect exact pytest unit test count when .venv/bin/pytest is available."""
    pytest_bin = ROOT / ".venv" / "bin" / "pytest"
    if pytest_bin.is_file():
        result = subprocess.run(
            [str(pytest_bin), "--collect-only", "-q", "tests/unit/"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            match = re.search(r"(\d+)\s+tests?\s+collected", result.stdout)
            if match:
                return int(match.group(1))
    funcs, _ = _count_ast_tests([ROOT / "tests" / "unit"])
    return funcs


def extract_verification_metrics() -> dict[str, Any]:
    """Extract live test suite counts, FreeCAD target version, and bridge port."""
    verify_text = VERIFY_SCRIPT_PATH.read_text(encoding="utf-8")
    fc_match = re.search(r"FreeCAD_(\d+\.\d+\.\d+)", verify_text)
    freecad_version = fc_match.group(1) if fc_match else "1.1.1"

    gui_scripts = re.findall(r"run_gui\s+\d+\s+(tests/gui/\S+)", verify_text)
    e2e_scripts = [s for s in gui_scripts if "run_e2e" in s]

    runtime_text = BRIDGE_RUNTIME_PATH.read_text(encoding="utf-8")
    port_match = re.search(r"DEFAULT_BRIDGE_PORT\s*=\s*(\d+)", runtime_text)
    bridge_port = int(port_match.group(1)) if port_match else 43871

    unit_test_cases = _collect_unit_test_count()
    unit_test_funcs, unit_files = _count_ast_tests([ROOT / "tests" / "unit"])
    headless_funcs, headless_files = _count_ast_tests(
        [ROOT / "tests" / "headless", ROOT / "walter_tools" / "tests"]
    )

    return {
        "freecad_version": freecad_version,
        "bridge_port": bridge_port,
        "unit_tests": unit_test_cases,
        "unit_test_functions": unit_test_funcs,
        "unit_test_files": unit_files,
        "headless_tests": headless_funcs,
        "headless_test_files": headless_files,
        "gui_scripts": gui_scripts,
        "gui_script_count": len(gui_scripts),
        "e2e_script_count": len(e2e_scripts),
    }


def build_site_data() -> dict[str, Any]:
    """Build the complete deterministic payload for the static site."""
    mcp_tools = extract_mcp_tools()
    reusable_tools = extract_reusable_tools()
    adrs = extract_adrs()
    verification = extract_verification_metrics()
    with PYPROJECT_PATH.open("rb") as stream:
        project = tomllib.load(stream)["project"]
    protocol_version = project["version"]

    mcp_categories: dict[str, int] = {}
    for tool in mcp_tools:
        cat = tool["category"]
        mcp_categories[cat] = mcp_categories.get(cat, 0) + 1

    return {
        "project": {
            "name": "W.A.L.T.E.R.",
            "full_name": "Workbench Assistant for Live Topology, Engineering & Review",
            "protocol_version": protocol_version,
            "bridge_host": "127.0.0.1",
            "bridge_port": verification["bridge_port"],
            "freecad_version": verification["freecad_version"],
        },
        "counts": {
            "mcp_tools": len(mcp_tools),
            "reusable_tools": len(reusable_tools),
            "adrs": len(adrs),
            "unit_tests": verification["unit_tests"],
            "headless_tests": verification["headless_tests"],
            "gui_scripts": verification["gui_script_count"],
            "e2e_scripts": verification["e2e_script_count"],
        },
        "mcp_categories": mcp_categories,
        "mcp_tools": mcp_tools,
        "reusable_tools": reusable_tools,
        "adrs": adrs,
        "verification": verification,
    }


def render_outputs(data: dict[str, Any]) -> tuple[str, str]:
    """Render formatted JSON and compact ES-module JS payloads."""
    json_text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    compact_data = {
        "project": {
            "protocol_version": data["project"]["protocol_version"],
            "freecad_version": data["project"]["freecad_version"],
        },
        "counts": data["counts"],
        "mcp_categories": data["mcp_categories"],
        "mcp_tools": [
            [
                tool["name"],
                tool["category"],
                tool["description"],
                tool["required_params"],
                tool["optional_params"],
            ]
            for tool in data["mcp_tools"]
        ],
        "reusable_tools": [
            [
                tool["id"],
                tool["category"],
                tool["description"],
                tool["tags"],
                tool["test_status"],
                tool["verified_freecad_version"],
                tool["native_objects_created"],
                tool["required_params"],
            ]
            for tool in data["reusable_tools"]
        ],
        "adrs": [
            [
                adr["id"],
                adr["href"],
                adr["title"],
                None if adr["status"] == "Accepted" else adr["status"],
                adr["date"],
                adr["affected_modules"],
            ]
            for adr in data["adrs"]
        ],
    }
    compact_payload = json.dumps(
        compact_data,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    js_text = (
        "// Generated by scripts/build_site.py — do not edit manually.\n"
        f"export const SITE_DATA = {compact_payload};\n"
    )
    return json_text, js_text


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="build_site",
        description=__doc__,
        epilog=(
            "Examples:\n"
            "  python3 scripts/build_site.py\n"
            "  python3 scripts/build_site.py --check"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify generated site-data files are up to date without writing.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    data = build_site_data()
    json_text, js_text = render_outputs(data)

    if args.check:
        mismatches: list[str] = []
        if (
            not OUTPUT_JSON_PATH.is_file()
            or OUTPUT_JSON_PATH.read_text(encoding="utf-8") != json_text
        ):
            mismatches.append(str(OUTPUT_JSON_PATH.relative_to(ROOT)))
        if not OUTPUT_JS_PATH.is_file() or OUTPUT_JS_PATH.read_text(encoding="utf-8") != js_text:
            mismatches.append(str(OUTPUT_JS_PATH.relative_to(ROOT)))
        if mismatches:
            print(
                "Site data is out of date. Run `python3 scripts/build_site.py`: "
                + ", ".join(mismatches),
                file=sys.stderr,
            )
            return 1
        print(
            f"Site data is up to date: {data['counts']['mcp_tools']} MCP tools, "
            f"{data['counts']['reusable_tools']} walter_tools, "
            f"{data['counts']['adrs']} ADRs."
        )
        return 0

    OUTPUT_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_JS_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_JSON_PATH.write_text(json_text, encoding="utf-8")
    OUTPUT_JS_PATH.write_text(js_text, encoding="utf-8")
    print(
        f"Generated {OUTPUT_JSON_PATH.relative_to(ROOT)} and "
        f"{OUTPUT_JS_PATH.relative_to(ROOT)} "
        f"({data['counts']['mcp_tools']} MCP tools, "
        f"{data['counts']['reusable_tools']} walter_tools, "
        f"{data['counts']['adrs']} ADRs)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
