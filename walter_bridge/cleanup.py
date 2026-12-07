"""Atomic cleanup operations for the live FreeCAD document tree."""

from __future__ import annotations

from typing import Any

from walter_bridge.inspector import object_summary
from walter_bridge.protocol import WalterRpcError


def _object_names(params: dict[str, Any], key: str) -> list[str]:
    value = params.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise WalterRpcError("INVALID_REQUEST", f"{key} must be an array")
    names: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"{key}[{index}] must be a non-empty object Name",
            )
        name = item.strip()
        if name in names:
            raise WalterRpcError(
                "INVALID_REQUEST",
                f"{key} must not contain duplicates",
                data={key: names + [name]},
            )
        names.append(name)
    return names


def cleanup_model_tree(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    """Hide and/or remove explicitly named objects in one caller transaction."""
    hide_names = _object_names(params, "hide_object_names")
    delete_names = _object_names(params, "delete_object_names")
    if not hide_names and not delete_names:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "At least one hide_object_names or delete_object_names entry is required",
        )
    overlap = sorted(set(hide_names).intersection(delete_names))
    if overlap:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "An object cannot be both hidden and deleted",
            data={"object_names": overlap},
        )

    requested_names = hide_names + delete_names
    resolved: dict[str, Any] = {}
    missing: list[str] = []
    for name in requested_names:
        obj = document.getObject(name)
        if obj is None:
            missing.append(name)
        else:
            resolved[name] = obj
    if missing:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "One or more requested objects were not found",
            data={"missing_object_names": missing},
        )

    hidden_without_view: list[str] = []
    for name in hide_names:
        if getattr(resolved[name], "ViewObject", None) is None:
            hidden_without_view.append(name)
    if hidden_without_view:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Visibility can only be changed for objects in a running FreeCAD GUI",
            data={"object_names": hidden_without_view},
        )

    hidden = [
        object_summary(resolved[name], include_visibility=True) for name in hide_names
    ]
    deleted = [
        object_summary(resolved[name], include_visibility=True) for name in delete_names
    ]

    try:
        for name in hide_names:
            resolved[name].ViewObject.Visibility = False
        for name in reversed(delete_names):
            document.removeObject(name)
    except Exception as exc:
        phase = "hide" if resolved[name].Name in hide_names else "delete"
        raise WalterRpcError(
            "RECOMPUTE_FAILED",
            f"Model-tree cleanup failed while trying to {phase} {name!r}: "
            f"{type(exc).__name__}: {exc}",
            data={
                "object_name": name,
                "cleanup_phase": phase,
                "exception_type": type(exc).__name__,
            },
        ) from exc

    return {
        "hidden_objects": hidden,
        "deleted_objects": deleted,
    }
