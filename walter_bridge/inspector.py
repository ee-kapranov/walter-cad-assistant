"""Compact live-document and native selection inspection (facade re-exports)."""

from __future__ import annotations

from knowledge.index import ensure_project_memory_scaffold
from walter_bridge.inspector_dag import inspect_document, query_document
from walter_bridge.inspector_metrics import (
    _COMMON_PROPERTIES,
    MAX_METADATA_LENGTH,
    MAX_SUB_ELEMENT_SCAN,
    _duplicate_geometry,
    _is_assembly_editor,
    _matches_object_filter,
    _object_fingerprint,
    _round_numbers,
    _varset_signature,
    _world_bound_box,
    build_revision_snapshot,
    compact_value,
    expression_value,
    is_edit_mode_active,
    mesh_metrics,
    object_summary,
    parameter_sets,
    relationship_names,
    resolve_document,
    sanitize_model_string,
    tree_hygiene_warnings,
)
from walter_bridge.inspector_subelements import (
    _bounding_box,
    _geometry,
    _provenance,
    get_selection,
    query_sub_elements,
)

__all__ = [
    "_COMMON_PROPERTIES",
    "MAX_METADATA_LENGTH",
    "MAX_SUB_ELEMENT_SCAN",
    "_bounding_box",
    "_duplicate_geometry",
    "_geometry",
    "_is_assembly_editor",
    "_matches_object_filter",
    "_object_fingerprint",
    "_provenance",
    "_round_numbers",
    "_varset_signature",
    "_world_bound_box",
    "build_revision_snapshot",
    "compact_value",
    "ensure_project_memory_scaffold",
    "expression_value",
    "get_selection",
    "inspect_document",
    "is_edit_mode_active",
    "mesh_metrics",
    "object_summary",
    "parameter_sets",
    "query_document",
    "query_sub_elements",
    "relationship_names",
    "resolve_document",
    "sanitize_model_string",
    "tree_hygiene_warnings",
]
