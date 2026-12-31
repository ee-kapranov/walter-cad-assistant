"""Declarative fabrication vendor DFM profiles."""

from __future__ import annotations

import json
from importlib import resources
from typing import Any

from walter_bridge.protocol import WalterRpcError

PROFILES = ("sendcutsend", "xometry_eu", "laserhub_eu", "ua_workshop")


def vendor_profile(profile_name: str | None) -> dict[str, Any] | None:
    if profile_name is None:
        return None
    if not isinstance(profile_name, str) or not profile_name.strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "vendor_profile must be a non-empty string",
        )
    name = profile_name.strip().lower()
    if name not in PROFILES:
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Unsupported vendor_profile {profile_name!r}",
            data={"supported_profiles": list(PROFILES)},
        )
    filename = f"{name}.json"
    try:
        raw = resources.files(__package__).joinpath(filename).read_text(
            encoding="utf-8"
        )
        profile = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        raise WalterRpcError(
            "WORKBENCH_UNAVAILABLE",
            f"Vendor DFM profile {name!r} could not be loaded",
        ) from exc
    if not isinstance(profile, dict):
        raise WalterRpcError(
            "VERIFICATION_FAILED",
            f"Vendor DFM profile {name!r} is invalid",
        )
    return {"name": name, **profile}
