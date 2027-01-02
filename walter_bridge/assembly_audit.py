"""Read-only assembly skeleton, link/binder/expression, and clearance audit."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from walter_bridge.documents import is_partial_document
from walter_bridge.inspector import sanitize_model_string
from walter_bridge.protocol import WalterRpcError

DEFAULT_INTERFERENCE_THRESHOLD = 0.05
DEFAULT_CONTACT_MAX_MM = 0.05
DEFAULT_TIGHT_FIT_MAX_MM = 0.20
DEFAULT_CLEARANCE_FIT_MAX_MM = 0.50
MAX_FINDINGS = 50
MAX_CLEARANCE_OBJECTS = 64

FIT_CLASSES = ("interference", "contact", "tight_fit", "clearance_fit", "free")

_EXTERNAL_DOC_REF_RE = re.compile(
    r"<<([^<>]+)>>#([A-Za-z_][A-Za-z0-9_]*)"
    r"|(?<![A-Za-z0-9_#.])([A-Za-z_][A-Za-z0-9_]*)#([A-Za-z_][A-Za-z0-9_]*)"
)
_LINK_TYPES = frozenset({"App::Link", "App::LinkElement"})
_BINDER_TYPES = frozenset({"PartDesign::SubShapeBinder", "PartDesign::ShapeBinder"})


def _validate_positive_finite(value: Any, name: str, *, allow_zero: bool = True) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be a number")
    result = float(value)
    if not math.isfinite(result):
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be finite")
    if allow_zero and result < 0.0:
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be non-negative")
    if not allow_zero and result <= 0.0:
        raise WalterRpcError("INVALID_REQUEST", f"{name} must be positive")
    return result


def _validate_fit_thresholds(
    *,
    contact_max_mm: Any = DEFAULT_CONTACT_MAX_MM,
    tight_fit_max_mm: Any = DEFAULT_TIGHT_FIT_MAX_MM,
    clearance_fit_max_mm: Any = DEFAULT_CLEARANCE_FIT_MAX_MM,
) -> tuple[float, float, float]:
    contact = _validate_positive_finite(contact_max_mm, "contact_max_mm", allow_zero=True)
    tight = _validate_positive_finite(tight_fit_max_mm, "tight_fit_max_mm", allow_zero=False)
    clearance = _validate_positive_finite(
        clearance_fit_max_mm, "clearance_fit_max_mm", allow_zero=False
    )
    if not (0.0 <= contact < tight < clearance):
        raise WalterRpcError(
            "INVALID_REQUEST",
            (
                "Fit thresholds must satisfy "
                "0 <= contact_max_mm < tight_fit_max_mm < clearance_fit_max_mm"
            ),
            data={
                "contact_max_mm": contact,
                "tight_fit_max_mm": tight,
                "clearance_fit_max_mm": clearance,
            },
        )
    return contact, tight, clearance


def classify_clearance(
    distance_mm: float,
    *,
    interference: bool = False,
    contact_max_mm: float = DEFAULT_CONTACT_MAX_MM,
    tight_fit_max_mm: float = DEFAULT_TIGHT_FIT_MAX_MM,
    clearance_fit_max_mm: float = DEFAULT_CLEARANCE_FIT_MAX_MM,
) -> str:
    """Classify a pairwise distance in mm into an assembly fit band."""
    contact, tight, clearance = _validate_fit_thresholds(
        contact_max_mm=contact_max_mm,
        tight_fit_max_mm=tight_fit_max_mm,
        clearance_fit_max_mm=clearance_fit_max_mm,
    )
    if isinstance(distance_mm, bool) or not isinstance(distance_mm, (int, float)):
        raise WalterRpcError("INVALID_REQUEST", "distance_mm must be a number")
    dist = float(distance_mm)
    if not math.isfinite(dist):
        raise WalterRpcError("INVALID_REQUEST", "distance_mm must be finite")
    if interference or dist < 0.0:
        return "interference"
    if dist <= contact:
        return "contact"
    if dist <= tight:
        return "tight_fit"
    if dist <= clearance:
        return "clearance_fit"
    return "free"


def _empty_fit_summary() -> dict[str, int]:
    return {fit_class: 0 for fit_class in FIT_CLASSES}


def compute_clearance_matrix(
    document: Any,
    object_names: list[str],
    *,
    interference_threshold: float = DEFAULT_INTERFERENCE_THRESHOLD,
    contact_max_mm: float = DEFAULT_CONTACT_MAX_MM,
    tight_fit_max_mm: float = DEFAULT_TIGHT_FIT_MAX_MM,
    clearance_fit_max_mm: float = DEFAULT_CLEARANCE_FIT_MAX_MM,
) -> dict[str, Any]:
    """Compute pairwise world-space distances, interferences, and fit bands."""
    from walter_bridge.analysis import audit_geometry, world_shape_copy

    threshold = _validate_positive_finite(
        interference_threshold, "interference_threshold", allow_zero=True
    )
    contact, tight, clearance = _validate_fit_thresholds(
        contact_max_mm=contact_max_mm,
        tight_fit_max_mm=tight_fit_max_mm,
        clearance_fit_max_mm=clearance_fit_max_mm,
    )
    result = audit_geometry(
        document,
        0,
        {
            "object_names": object_names,
            "interference_threshold": threshold,
        },
    )
    fit_summary = _empty_fit_summary()
    pairs: list[dict[str, Any]] = []
    for pair in result["pairs"]:
        first = document.getObject(pair["first"])
        second = document.getObject(pair["second"])
        first_shape = world_shape_copy(first)
        second_shape = world_shape_copy(second)
        distance = float(first_shape.distToShape(second_shape)[0])
        is_interference = bool(pair["interference"])
        fit_class = classify_clearance(
            distance,
            interference=is_interference,
            contact_max_mm=contact,
            tight_fit_max_mm=tight,
            clearance_fit_max_mm=clearance,
        )
        fit_summary[fit_class] += 1
        pairs.append(
            {
                "first": pair["first"],
                "second": pair["second"],
                "clearance": round(distance, 6),
                "common_volume": round(float(pair["common_volume"]), 6),
                "classification": fit_class,
                "geometry_classification": pair["classification"],
                "interference": is_interference,
            }
        )
    return {
        "pairs": pairs,
        "pair_count": len(pairs),
        "valid_geometry": bool(result["valid_geometry"]),
        "interference": bool(result["interference"]),
        "fit_summary": fit_summary,
    }


def _open_documents_map(root_document: Any) -> dict[str, Any]:
    docs: dict[str, Any] = {str(root_document.Name): root_document}
    try:
        import FreeCAD as App

        listed = App.listDocuments()
        if isinstance(listed, dict):
            for name, doc in listed.items():
                docs.setdefault(str(name), doc)
    except Exception:
        pass
    return docs


def _classify_document_role(doc: Any) -> str:
    file_path = str(getattr(doc, "FileName", "") or "")
    name = str(getattr(doc, "Name", "") or "")
    hint = f"{file_path} {name}".casefold()
    if "00_master" in hint or "master" in Path(file_path).stem.casefold():
        return "master"
    if "03_assembl" in hint or any(
        getattr(obj, "TypeId", "") == "Assembly::AssemblyObject"
        for obj in getattr(doc, "Objects", [])
    ):
        return "assembly"
    if "01_part" in hint:
        return "part"
    if any(
        getattr(obj, "TypeId", "") == "PartDesign::Body"
        for obj in getattr(doc, "Objects", [])
    ):
        return "part"
    return "other"


def _doc_name_of(obj: Any) -> str:
    doc = getattr(obj, "Document", None)
    return str(getattr(doc, "Name", "")) if doc is not None else ""


def _state_has_error(obj: Any) -> bool:
    state = getattr(obj, "State", None)
    if not state:
        return False
    return any(str(item) in {"Invalid", "Error"} for item in state)


def _status_text(obj: Any) -> str:
    raw = obj.getStatusString() if hasattr(obj, "getStatusString") else ""
    if isinstance(raw, str):
        return raw.strip()
    if isinstance(raw, (list, tuple)):
        return "; ".join(str(item) for item in raw if item)
    return str(raw).strip() if raw else ""


def _extract_binder_supports(binder: Any) -> list[tuple[Any, list[str]]]:
    from walter_bridge.workbenches import _normalize_sub_elements

    raw = getattr(binder, "Support", None)
    if raw is None:
        return []
    entries: list[tuple[Any, list[str]]] = []
    if (
        isinstance(raw, tuple)
        and len(raw) == 2
        and not isinstance(raw[0], (tuple, list))
    ):
        entries.append((raw[0], _normalize_sub_elements(raw[1])))
        return entries
    if isinstance(raw, (list, tuple)):
        for item in raw:
            if isinstance(item, (tuple, list)) and len(item) == 2:
                entries.append((item[0], _normalize_sub_elements(item[1])))
            elif item is not None:
                entries.append((item, []))
    return entries


def _check_sub_element_valid(shape: Any, sub_name: str, target_name: str) -> str | None:
    try:
        elem = shape.getElement(sub_name)
    except (AttributeError, IndexError, KeyError, RuntimeError, ValueError) as exc:
        if "." in sub_name and target_name and sub_name.startswith(f"{target_name}."):
            fallback_sub = sub_name.rsplit(".", 1)[-1]
            try:
                elem = shape.getElement(fallback_sub)
            except (
                AttributeError,
                IndexError,
                KeyError,
                RuntimeError,
                ValueError,
            ) as fallback_exc:
                return str(fallback_exc)
        else:
            return str(exc)
    if elem is None:
        return f"getElement({sub_name!r}) returned None"
    elem_is_null = getattr(elem, "isNull", None)
    if callable(elem_is_null):
        try:
            if elem_is_null():
                return f"Element {sub_name!r} is null"
        except (AttributeError, RuntimeError) as exc:
            return str(exc)
    return None


def _external_doc_refs(expression: str) -> list[tuple[str, str]]:
    refs: list[tuple[str, str]] = []
    for match in _EXTERNAL_DOC_REF_RE.finditer(expression):
        doc_name = match.group(1) or match.group(3)
        obj_name = match.group(2) or match.group(4)
        if doc_name and obj_name:
            refs.append((doc_name, obj_name))
    return refs


def _add_finding(
    findings: list[dict[str, Any]],
    *,
    severity: str,
    code: str,
    document_name: str,
    object_name: str,
    detail: str,
) -> None:
    if len(findings) >= MAX_FINDINGS:
        return
    findings.append(
        {
            "severity": severity,
            "code": code,
            "document": document_name,
            "object_name": object_name,
            "detail": detail,
        }
    )


def _discover_related_documents(
    root_document: Any,
    open_docs: dict[str, Any],
) -> list[Any]:
    visited: dict[str, Any] = {}
    queue: list[Any] = [root_document]
    while queue:
        doc = queue.pop(0)
        doc_name = str(getattr(doc, "Name", ""))
        if not doc_name or doc_name in visited:
            continue
        visited[doc_name] = doc
        for obj in getattr(doc, "Objects", []):
            type_id = str(getattr(obj, "TypeId", ""))
            if type_id in _LINK_TYPES:
                linked = getattr(obj, "LinkedObject", None)
                linked_doc = getattr(linked, "Document", None) if linked is not None else None
                if linked_doc is not None and str(linked_doc.Name) not in visited:
                    queue.append(linked_doc)
            elif type_id in _BINDER_TYPES:
                for target_obj, _subs in _extract_binder_supports(obj):
                    target_doc = (
                        getattr(target_obj, "Document", None)
                        if target_obj is not None
                        else None
                    )
                    if target_doc is not None and str(target_doc.Name) not in visited:
                        queue.append(target_doc)
            for item in getattr(obj, "ExpressionEngine", []) or []:
                if not isinstance(item, (list, tuple)) or len(item) < 2:
                    continue
                for ref_doc_name, _ref_obj in _external_doc_refs(str(item[1])):
                    ref_doc = open_docs.get(ref_doc_name)
                    if ref_doc is not None and ref_doc_name not in visited:
                        queue.append(ref_doc)
    return list(visited.values())


def _audit_single_joint(joint: Any) -> dict[str, Any]:
    from walter_bridge.workbenches import (
        _joint_state_strings,
        _normalize_sub_elements,
        _shape_is_valid,
    )

    joint_name = str(getattr(joint, "Name", ""))
    joint_label = sanitize_model_string(getattr(joint, "Label", joint_name))
    joint_type = str(getattr(joint, "JointType", ""))
    ground_obj = getattr(joint, "ObjectToGround", None)
    grounded = ground_obj is not None or (
        getattr(joint, "TypeId", "") == "Assembly::JointObject"
        and joint_type == "Grounded"
    )
    state = _joint_state_strings(joint)
    broken_refs: list[dict[str, Any]] = []

    if ground_obj is not None:
        if not _shape_is_valid(getattr(ground_obj, "Shape", None)):
            broken_refs.append(
                {
                    "reference_slot": "ObjectToGround",
                    "object_name": str(getattr(ground_obj, "Name", "")),
                    "sub_element": "",
                    "reason": "invalid_grounded_link",
                    "detail": (
                        f"Grounded object {getattr(ground_obj, 'Name', '')!r} "
                        "has no valid Shape"
                    ),
                }
            )
    else:
        for slot in ("Reference1", "Reference2"):
            ref = getattr(joint, slot, None)
            if not isinstance(ref, (tuple, list)) or len(ref) != 2:
                broken_refs.append(
                    {
                        "reference_slot": slot,
                        "object_name": "",
                        "sub_element": "",
                        "reason": "missing_reference",
                        "detail": f"{slot} is empty",
                    }
                )
                continue
            ref_obj, raw_subs = ref[0], ref[1]
            target_name = str(getattr(ref_obj, "Name", "")) if ref_obj is not None else ""
            target_shape = getattr(ref_obj, "Shape", None) if ref_obj is not None else None
            if ref_obj is None or not _shape_is_valid(target_shape):
                broken_refs.append(
                    {
                        "reference_slot": slot,
                        "object_name": target_name,
                        "sub_element": "",
                        "reason": "invalid_shape",
                        "detail": f"Reference target {target_name!r} has no valid Shape",
                    }
                )
                continue
            for sub_name in dict.fromkeys(_normalize_sub_elements(raw_subs)):
                detail = _check_sub_element_valid(target_shape, sub_name, target_name)
                if detail is not None:
                    broken_refs.append(
                        {
                            "reference_slot": slot,
                            "object_name": target_name,
                            "sub_element": sub_name,
                            "reason": "missing_sub_element",
                            "detail": detail,
                        }
                    )

    if any(s in {"Invalid", "Error"} for s in state) and not broken_refs:
        broken_refs.append(
            {
                "reference_slot": "State",
                "object_name": joint_name,
                "sub_element": "",
                "reason": "joint_error_state",
                "detail": _status_text(joint) or f"Joint state is {state}",
            }
        )

    return {
        "name": joint_name,
        "label": joint_label,
        "joint_type": joint_type or ("Grounded" if grounded else ""),
        "grounded": bool(ground_obj is not None),
        "state": state,
        "valid": len(broken_refs) == 0,
        "broken_references": broken_refs,
    }


def _assembly_component_objects(assembly: Any) -> list[Any]:
    components: list[Any] = []
    seen: set[str] = set()
    for child in getattr(assembly, "Group", []) or []:
        type_id = str(getattr(child, "TypeId", ""))
        if type_id == "Assembly::JointGroup":
            continue
        name = str(getattr(child, "Name", ""))
        if not name or name in seen:
            continue
        seen.add(name)
        components.append(child)
    return components


def _select_clearance_object_names(
    document: Any,
    override_names: Any,
    assemblies: list[Any],
) -> list[str]:
    from walter_bridge.workbenches import _shape_is_valid

    if override_names is not None:
        if not isinstance(override_names, list) or not override_names:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "object_names must be a non-empty array when provided",
            )
        if len(override_names) > MAX_CLEARANCE_OBJECTS:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"object_names cannot exceed {MAX_CLEARANCE_OBJECTS} entries",
            )
        names: list[str] = []
        for idx, item in enumerate(override_names):
            if not isinstance(item, str) or not item.strip():
                raise WalterRpcError(
                    "INVALID_REQUEST",
                    f"object_names[{idx}] must be a non-empty string",
                )
            names.append(item.strip())
        if len(set(names)) != len(names):
            raise WalterRpcError("INVALID_REQUEST", "object_names must not contain duplicates")
        return names

    candidates: list[str] = []
    seen: set[str] = set()
    if assemblies:
        for assembly in assemblies:
            for comp in _assembly_component_objects(assembly):
                if comp.Name in seen:
                    continue
                if _shape_is_valid(getattr(comp, "Shape", None)):
                    seen.add(comp.Name)
                    candidates.append(comp.Name)
    else:
        for obj in getattr(document, "Objects", []):
            type_id = str(getattr(obj, "TypeId", ""))
            if (
                type_id in {"PartDesign::Body", "App::Link"}
                and obj.Name not in seen
                and _shape_is_valid(getattr(obj, "Shape", None))
            ):
                seen.add(obj.Name)
                candidates.append(obj.Name)
    return candidates[:MAX_CLEARANCE_OBJECTS]


def audit_assembly_skeleton(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    """Audit skeleton docs, PartialDocs, links, binders, expressions, joints, and clearances."""
    from walter_bridge.workbenches import (
        _assembly_degrees_of_freedom,
        _assembly_joint_objects,
        _shape_is_valid,
    )

    if not isinstance(params, dict):
        raise WalterRpcError("INVALID_REQUEST", "params must be an object")

    assembly_name = params.get("assembly_name")
    if assembly_name is not None and (
        not isinstance(assembly_name, str) or not assembly_name.strip()
    ):
        raise WalterRpcError(
            "INVALID_REQUEST", "assembly_name must be a non-empty string when provided"
        )
    require_skeleton_layout = params.get("require_skeleton_layout", False)
    if not isinstance(require_skeleton_layout, bool):
        raise WalterRpcError("INVALID_REQUEST", "require_skeleton_layout must be a boolean")

    interference_threshold = _validate_positive_finite(
        params.get("interference_threshold", DEFAULT_INTERFERENCE_THRESHOLD),
        "interference_threshold",
        allow_zero=True,
    )
    contact_max, tight_max, clearance_max = _validate_fit_thresholds(
        contact_max_mm=params.get("contact_max_mm", DEFAULT_CONTACT_MAX_MM),
        tight_fit_max_mm=params.get("tight_fit_max_mm", DEFAULT_TIGHT_FIT_MAX_MM),
        clearance_fit_max_mm=params.get("clearance_fit_max_mm", DEFAULT_CLEARANCE_FIT_MAX_MM),
    )

    open_docs = _open_documents_map(document)
    audited_docs = _discover_related_documents(document, open_docs)

    documents_report: list[dict[str, Any]] = []
    partial_documents: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    roles_present: set[str] = set()

    for doc in audited_docs:
        doc_name = str(doc.Name)
        file_path = sanitize_model_string(getattr(doc, "FileName", "") or "") or None
        is_partial = is_partial_document(doc)
        role = _classify_document_role(doc)
        roles_present.add(role)
        doc_entry = {
            "name": doc_name,
            "file_path": file_path,
            "role": role,
            "partial": is_partial,
            "object_count": len(getattr(doc, "Objects", [])),
        }
        documents_report.append(doc_entry)
        if is_partial:
            partial_documents.append({"name": doc_name, "file_path": file_path, "role": role})
            _add_finding(
                findings,
                severity="critical",
                code="PARTIAL_DOCUMENT",
                document_name=doc_name,
                object_name=doc_name,
                detail=f"Document {doc_name!r} is partially loaded (PartialDoc).",
            )

    broken_links: list[dict[str, Any]] = []
    broken_binders: list[dict[str, Any]] = []
    broken_expressions: list[dict[str, Any]] = []

    for doc in audited_docs:
        doc_name = str(doc.Name)
        for obj in getattr(doc, "Objects", []):
            obj_name = str(getattr(obj, "Name", ""))
            type_id = str(getattr(obj, "TypeId", ""))

            # 1) Links
            if type_id in _LINK_TYPES:
                linked = getattr(obj, "LinkedObject", None)
                if linked is None:
                    entry = {
                        "document": doc_name,
                        "object_name": obj_name,
                        "reason": "missing_target",
                        "detail": f"Link {obj_name!r} has LinkedObject=None",
                    }
                    broken_links.append(entry)
                    _add_finding(
                        findings,
                        severity="critical",
                        code="BROKEN_LINK",
                        document_name=doc_name,
                        object_name=obj_name,
                        detail=entry["detail"],
                    )
                else:
                    linked_doc = getattr(linked, "Document", None)
                    if linked_doc is not None and is_partial_document(linked_doc):
                        entry = {
                            "document": doc_name,
                            "object_name": obj_name,
                            "target": str(getattr(linked, "Name", "")),
                            "target_document": str(linked_doc.Name),
                            "reason": "partial_target",
                            "detail": (
                                f"Link {obj_name!r} targets PartialDoc {linked_doc.Name!r}"
                            ),
                        }
                        broken_links.append(entry)
                        _add_finding(
                            findings,
                            severity="critical",
                            code="BROKEN_LINK",
                            document_name=doc_name,
                            object_name=obj_name,
                            detail=entry["detail"],
                        )
                    elif _state_has_error(obj) or _state_has_error(linked) or (
                        hasattr(linked, "Shape")
                        and not _shape_is_valid(getattr(linked, "Shape", None))
                    ):
                        entry = {
                            "document": doc_name,
                            "object_name": obj_name,
                            "target": str(getattr(linked, "Name", "")),
                            "reason": "invalid_shape",
                            "detail": (
                                _status_text(obj)
                                or _status_text(linked)
                                or f"Link {obj_name!r} target has invalid/null Shape"
                            ),
                        }
                        broken_links.append(entry)
                        _add_finding(
                            findings,
                            severity="major",
                            code="BROKEN_LINK",
                            document_name=doc_name,
                            object_name=obj_name,
                            detail=entry["detail"],
                        )

            # 2) SubShapeBinder / ShapeBinder
            if type_id in _BINDER_TYPES:
                supports = _extract_binder_supports(obj)
                if not supports:
                    entry = {
                        "document": doc_name,
                        "object_name": obj_name,
                        "reason": "empty_support",
                        "detail": f"Binder {obj_name!r} has empty Support",
                    }
                    broken_binders.append(entry)
                    _add_finding(
                        findings,
                        severity="major",
                        code="BROKEN_BINDER",
                        document_name=doc_name,
                        object_name=obj_name,
                        detail=entry["detail"],
                    )
                else:
                    for target_obj, subs in supports:
                        if target_obj is None:
                            entry = {
                                "document": doc_name,
                                "object_name": obj_name,
                                "reason": "missing_target",
                                "detail": f"Binder {obj_name!r} references a missing object",
                            }
                            broken_binders.append(entry)
                            _add_finding(
                                findings,
                                severity="critical",
                                code="BROKEN_BINDER",
                                document_name=doc_name,
                                object_name=obj_name,
                                detail=entry["detail"],
                            )
                            continue
                        target_doc = getattr(target_obj, "Document", None)
                        target_name = str(getattr(target_obj, "Name", ""))
                        if target_doc is not None and is_partial_document(target_doc):
                            entry = {
                                "document": doc_name,
                                "object_name": obj_name,
                                "target": target_name,
                                "target_document": str(target_doc.Name),
                                "reason": "partial_target",
                                "detail": (
                                    f"Binder {obj_name!r} targets PartialDoc {target_doc.Name!r}"
                                ),
                            }
                            broken_binders.append(entry)
                            _add_finding(
                                findings,
                                severity="critical",
                                code="BROKEN_BINDER",
                                document_name=doc_name,
                                object_name=obj_name,
                                detail=entry["detail"],
                            )
                            continue
                        target_shape = getattr(target_obj, "Shape", None)
                        if subs and not _shape_is_valid(target_shape):
                            entry = {
                                "document": doc_name,
                                "object_name": obj_name,
                                "target": target_name,
                                "reason": "invalid_shape",
                                "detail": (
                                    f"Binder {obj_name!r} target {target_name!r} has invalid Shape"
                                ),
                            }
                            broken_binders.append(entry)
                            _add_finding(
                                findings,
                                severity="major",
                                code="BROKEN_BINDER",
                                document_name=doc_name,
                                object_name=obj_name,
                                detail=entry["detail"],
                            )
                            continue
                        for sub_name in dict.fromkeys(subs):
                            detail = _check_sub_element_valid(target_shape, sub_name, target_name)
                            if detail is not None:
                                entry = {
                                    "document": doc_name,
                                    "object_name": obj_name,
                                    "target": target_name,
                                    "sub_element": sub_name,
                                    "reason": "missing_sub_element",
                                    "detail": detail,
                                }
                                broken_binders.append(entry)
                                _add_finding(
                                    findings,
                                    severity="major",
                                    code="BROKEN_BINDER",
                                    document_name=doc_name,
                                    object_name=obj_name,
                                    detail=entry["detail"],
                                )
                if _state_has_error(obj) and not any(
                    item["document"] == doc_name and item["object_name"] == obj_name
                    for item in broken_binders
                ):
                    entry = {
                        "document": doc_name,
                        "object_name": obj_name,
                        "reason": "binder_error_state",
                        "detail": _status_text(obj) or f"Binder {obj_name!r} is in Error state",
                    }
                    broken_binders.append(entry)
                    _add_finding(
                        findings,
                        severity="major",
                        code="BROKEN_BINDER",
                        document_name=doc_name,
                        object_name=obj_name,
                        detail=entry["detail"],
                    )

            # 3) Expressions
            expr_flagged_for_obj = False
            for item in getattr(obj, "ExpressionEngine", []) or []:
                if not isinstance(item, (list, tuple)) or len(item) < 2:
                    continue
                prop_name = str(item[0])
                expression = str(item[1])
                for ref_doc_name, ref_obj_name in _external_doc_refs(expression):
                    ref_doc = open_docs.get(ref_doc_name)
                    if ref_doc is None:
                        entry = {
                            "document": doc_name,
                            "object_name": obj_name,
                            "property": prop_name,
                            "expression": expression,
                            "reason": "missing_document",
                            "detail": (
                                f"Expression {prop_name}={expression!r} references "
                                f"unloaded document {ref_doc_name!r}"
                            ),
                        }
                        broken_expressions.append(entry)
                        expr_flagged_for_obj = True
                        _add_finding(
                            findings,
                            severity="critical",
                            code="BROKEN_EXPRESSION",
                            document_name=doc_name,
                            object_name=obj_name,
                            detail=entry["detail"],
                        )
                    elif is_partial_document(ref_doc):
                        entry = {
                            "document": doc_name,
                            "object_name": obj_name,
                            "property": prop_name,
                            "expression": expression,
                            "reason": "partial_document",
                            "detail": (
                                f"Expression {prop_name}={expression!r} references "
                                f"PartialDoc {ref_doc_name!r}"
                            ),
                        }
                        broken_expressions.append(entry)
                        expr_flagged_for_obj = True
                        _add_finding(
                            findings,
                            severity="critical",
                            code="BROKEN_EXPRESSION",
                            document_name=doc_name,
                            object_name=obj_name,
                            detail=entry["detail"],
                        )
                    elif ref_doc.getObject(ref_obj_name) is None:
                        entry = {
                            "document": doc_name,
                            "object_name": obj_name,
                            "property": prop_name,
                            "expression": expression,
                            "reason": "missing_object",
                            "detail": (
                                f"Expression {prop_name}={expression!r} references missing "
                                f"object {ref_obj_name!r} in {ref_doc_name!r}"
                            ),
                        }
                        broken_expressions.append(entry)
                        expr_flagged_for_obj = True
                        _add_finding(
                            findings,
                            severity="critical",
                            code="BROKEN_EXPRESSION",
                            document_name=doc_name,
                            object_name=obj_name,
                            detail=entry["detail"],
                        )
            if _state_has_error(obj) and not expr_flagged_for_obj:
                status = _status_text(obj)
                if "expression" in status.casefold() or "cyclic" in status.casefold():
                    entry = {
                        "document": doc_name,
                        "object_name": obj_name,
                        "reason": "expression_error",
                        "detail": status,
                    }
                    broken_expressions.append(entry)
                    _add_finding(
                        findings,
                        severity="major",
                        code="BROKEN_EXPRESSION",
                        document_name=doc_name,
                        object_name=obj_name,
                        detail=status,
                    )

    # 4) Assemblies, joints, and read-only DoF
    if assembly_name is not None:
        target = document.getObject(assembly_name.strip())
        if target is None or getattr(target, "TypeId", "") != "Assembly::AssemblyObject":
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"Assembly {assembly_name!r} was not found in {document.Name!r}",
            )
        assemblies = [target]
    else:
        assemblies = [
            obj
            for obj in getattr(document, "Objects", [])
            if getattr(obj, "TypeId", "") == "Assembly::AssemblyObject"
        ]

    assemblies_report: list[dict[str, Any]] = []
    broken_joint_count = 0
    total_joint_count = 0
    for assembly in assemblies:
        components = _assembly_component_objects(assembly)
        joints = _assembly_joint_objects(assembly)
        joint_reports = [_audit_single_joint(joint) for joint in joints]
        total_joint_count += len(joint_reports)
        asm_broken = sum(1 for item in joint_reports if not item["valid"])
        broken_joint_count += asm_broken
        grounded_count = sum(1 for item in joint_reports if item["grounded"])
        dof_value, dof_reported = _assembly_degrees_of_freedom(
            assembly, joints[0] if joints else None
        )
        for j_report in joint_reports:
            if not j_report["valid"]:
                _add_finding(
                    findings,
                    severity="critical",
                    code="BROKEN_JOINT",
                    document_name=str(document.Name),
                    object_name=j_report["name"],
                    detail=(
                        j_report["broken_references"][0]["detail"]
                        if j_report["broken_references"]
                        else f"Joint {j_report['name']!r} is invalid"
                    ),
                )
        if (len(components) >= 2 or joints) and grounded_count == 0:
            _add_finding(
                findings,
                severity="warning",
                code="NO_GROUNDED_COMPONENT",
                document_name=str(document.Name),
                object_name=str(assembly.Name),
                detail=f"Assembly {assembly.Name!r} has no grounded component",
            )
        assemblies_report.append(
            {
                "name": str(assembly.Name),
                "label": sanitize_model_string(getattr(assembly, "Label", assembly.Name)),
                "component_count": len(components),
                "joint_count": len(joint_reports),
                "grounded_count": grounded_count,
                "broken_joint_count": asm_broken,
                "degrees_of_freedom": dof_value,
                "dof_reported": dof_reported,
                "joints": joint_reports,
            }
        )

    # 5) Pairwise clearance matrix
    clearance_names = _select_clearance_object_names(
        document, params.get("object_names"), assemblies
    )
    if len(clearance_names) >= 2:
        clearance_matrix = compute_clearance_matrix(
            document,
            clearance_names,
            interference_threshold=interference_threshold,
            contact_max_mm=contact_max,
            tight_fit_max_mm=tight_max,
            clearance_fit_max_mm=clearance_max,
        )
        for pair in clearance_matrix["pairs"]:
            if pair["interference"]:
                _add_finding(
                    findings,
                    severity="critical",
                    code="ASSEMBLY_INTERFERENCE",
                    document_name=str(document.Name),
                    object_name=f"{pair['first']} <-> {pair['second']}",
                    detail=(
                        f"Overlap volume {pair['common_volume']} mm^3 "
                        f"between {pair['first']} and {pair['second']}"
                    ),
                )
    else:
        clearance_matrix = {
            "pairs": [],
            "pair_count": 0,
            "valid_geometry": True,
            "interference": False,
            "fit_summary": _empty_fit_summary(),
        }

    skeleton_complete = {"master", "part", "assembly"}.issubset(roles_present)
    skeleton_layout = {
        "has_master": "master" in roles_present,
        "has_parts": "part" in roles_present,
        "has_assembly": "assembly" in roles_present,
        "complete": skeleton_complete,
        "required": require_skeleton_layout,
    }
    if require_skeleton_layout and not skeleton_complete:
        _add_finding(
            findings,
            severity="major",
            code="INCOMPLETE_SKELETON_LAYOUT",
            document_name=str(document.Name),
            object_name=str(document.Name),
            detail=(
                "Expected 00_master, 01_parts, and 03_assemblies roles; "
                f"found {sorted(roles_present)}"
            ),
        )

    pass_checks = (
        not partial_documents
        and not broken_links
        and not broken_binders
        and not broken_expressions
        and broken_joint_count == 0
        and not clearance_matrix["interference"]
        and clearance_matrix["valid_geometry"]
        and (not require_skeleton_layout or skeleton_complete)
    )

    doc_file_path = sanitize_model_string(getattr(document, "FileName", "") or "") or None
    return {
        "document_name": str(document.Name),
        "file_path": doc_file_path,
        "pass_checks": pass_checks,
        "skeleton_layout": skeleton_layout,
        "documents": documents_report,
        "partial_documents": partial_documents,
        "broken_links": broken_links,
        "broken_binders": broken_binders,
        "broken_expressions": broken_expressions,
        "assemblies": assemblies_report,
        "clearance_matrix": clearance_matrix,
        "findings": findings,
        "summary": {
            "document_count": len(documents_report),
            "partial_document_count": len(partial_documents),
            "broken_link_count": len(broken_links),
            "broken_binder_count": len(broken_binders),
            "broken_expression_count": len(broken_expressions),
            "assembly_count": len(assemblies_report),
            "joint_count": total_joint_count,
            "broken_joint_count": broken_joint_count,
            "clearance_pair_count": clearance_matrix["pair_count"],
            "interference": clearance_matrix["interference"],
            "fit_summary": clearance_matrix["fit_summary"],
            "finding_count": len(findings),
            "pass_checks": pass_checks,
        },
    }


def build_assembly_skeleton_verification_payload(
    result: dict[str, Any],
    *,
    part_ref: str | None = None,
) -> dict[str, Any]:
    """Map an ``audit_assembly_skeleton`` result into ``VerificationLogStore`` fields."""
    summary = result.get("summary") if isinstance(result.get("summary"), dict) else {}
    findings = result.get("findings") if isinstance(result.get("findings"), list) else []
    pass_checks = summary.get("pass_checks") is True
    has_warnings = any(
        isinstance(item, dict) and item.get("severity") == "warning" for item in findings
    )
    if pass_checks and not has_warnings:
        status = "pass"
    elif pass_checks and has_warnings:
        status = "warning"
    else:
        status = "fail"

    doc_name = str(result.get("document_name") or "").strip()
    resolved_part_ref = (
        part_ref.strip()
        if isinstance(part_ref, str) and part_ref.strip()
        else (doc_name or None)
    )
    summary_text = (
        f"Assembly skeleton audit ({doc_name or 'document'}): "
        f"pass={pass_checks}, docs={int(summary.get('document_count') or 0)}, "
        f"partial={int(summary.get('partial_document_count') or 0)}, "
        f"broken_links={int(summary.get('broken_link_count') or 0)}, "
        f"broken_binders={int(summary.get('broken_binder_count') or 0)}, "
        f"broken_exprs={int(summary.get('broken_expression_count') or 0)}, "
        f"broken_joints={int(summary.get('broken_joint_count') or 0)}, "
        f"interference={bool(summary.get('interference'))}."
    )
    metrics: dict[str, Any] = {
        "document_count": int(summary.get("document_count") or 0),
        "partial_document_count": int(summary.get("partial_document_count") or 0),
        "broken_link_count": int(summary.get("broken_link_count") or 0),
        "broken_binder_count": int(summary.get("broken_binder_count") or 0),
        "broken_expression_count": int(summary.get("broken_expression_count") or 0),
        "assembly_count": int(summary.get("assembly_count") or 0),
        "joint_count": int(summary.get("joint_count") or 0),
        "broken_joint_count": int(summary.get("broken_joint_count") or 0),
        "clearance_pair_count": int(summary.get("clearance_pair_count") or 0),
        "interference": bool(summary.get("interference")),
        "pass_checks": pass_checks,
    }
    fit_summary = summary.get("fit_summary")
    if isinstance(fit_summary, dict):
        for key, value in fit_summary.items():
            metrics[f"fit_{key}"] = int(value or 0)

    defects: list[dict[str, Any]] = []
    for item in findings[:MAX_FINDINGS]:
        if not isinstance(item, dict):
            continue
        defects.append(
            {
                "severity": str(item.get("severity") or "major"),
                "target": str(item.get("object_name") or item.get("document") or ""),
                "message": str(item.get("detail") or item.get("code") or "ASSEMBLY_ISSUE"),
            }
        )

    return {
        "check_type": "geometry",
        "status": status,
        "summary": summary_text,
        "part_ref": resolved_part_ref,
        "metrics": metrics,
        "defects": defects,
    }
