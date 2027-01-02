"""Headless-safe matching for the local engineering anti-pattern catalog."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

CATALOG_PATH = Path(__file__).with_name("anti_patterns.json")
REQUIRED_FIELDS = {
    "id",
    "process",
    "triggers",
    "risk",
    "physics_reason",
    "recommended_default",
    "severity",
}
PROCESSES = {
    "fdm",
    "cnc",
    "sheetmetal",
    "sla",
    "mjf",
    "injection_molding",
    "finishing",
    "general",
}
SEVERITIES = {"critical", "warning"}
_SEVERITY_RANK = {"critical": 0, "warning": 1}
_PROCESS_ALIASES = {
    "fdm": "fdm",
    "fused filament fabrication": "fdm",
    "cnc": "cnc",
    "milling": "cnc",
    "sheetmetal": "sheetmetal",
    "sheet metal": "sheetmetal",
    "sheet-metal": "sheetmetal",
    "sheet_metal": "sheetmetal",
    "sla": "sla",
    "msla": "sla",
    "resin": "sla",
    "stereolithography": "sla",
    "mjf": "mjf",
    "sls": "mjf",
    "powder bed": "mjf",
    "powder-bed": "mjf",
    "injection_molding": "injection_molding",
    "injection molding": "injection_molding",
    "injection-molding": "injection_molding",
    "molding": "injection_molding",
    "finishing": "finishing",
    "coating": "finishing",
    "anodizing": "finishing",
    "plating": "finishing",
    "painting": "finishing",
    "general": "general",
}


class AntiPatternCatalogError(ValueError):
    """Raised when the anti-pattern catalog violates its required schema."""


def _require_non_empty_string(entry: dict[str, Any], field: str, identifier: str) -> None:
    value = entry[field]
    if not isinstance(value, str) or not value.strip():
        raise AntiPatternCatalogError(
            f"Anti-pattern {identifier!r} field {field!r} must be a non-empty string"
        )


@lru_cache(maxsize=4)
def _load_validated_catalog(path_value: str) -> tuple[dict[str, Any], ...]:
    path = Path(path_value)
    try:
        raw_catalog = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise AntiPatternCatalogError(f"Anti-pattern catalog not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise AntiPatternCatalogError(f"Invalid anti-pattern catalog JSON: {path}: {exc}") from exc

    if not isinstance(raw_catalog, list) or not raw_catalog:
        raise AntiPatternCatalogError("Anti-pattern catalog must be a non-empty JSON array")

    identifiers: set[str] = set()
    validated: list[dict[str, Any]] = []
    for index, raw_entry in enumerate(raw_catalog):
        if not isinstance(raw_entry, dict):
            raise AntiPatternCatalogError(f"Catalog entry {index} must be a JSON object")
        fields = set(raw_entry)
        if fields != REQUIRED_FIELDS:
            missing = sorted(REQUIRED_FIELDS - fields)
            unexpected = sorted(fields - REQUIRED_FIELDS)
            raise AntiPatternCatalogError(
                f"Catalog entry {index} fields differ from schema; "
                f"missing={missing}, unexpected={unexpected}"
            )

        identifier = raw_entry["id"]
        if not isinstance(identifier, str) or not identifier.strip():
            raise AntiPatternCatalogError(f"Catalog entry {index} has an invalid id")
        if identifier in identifiers:
            raise AntiPatternCatalogError(f"Duplicate anti-pattern id: {identifier}")
        identifiers.add(identifier)

        for field in ("id", "risk", "physics_reason", "recommended_default"):
            _require_non_empty_string(raw_entry, field, identifier)

        process = raw_entry["process"]
        if process not in PROCESSES:
            raise AntiPatternCatalogError(
                f"Anti-pattern {identifier!r} has invalid process {process!r}"
            )
        severity = raw_entry["severity"]
        if severity not in SEVERITIES:
            raise AntiPatternCatalogError(
                f"Anti-pattern {identifier!r} has invalid severity {severity!r}"
            )

        triggers = raw_entry["triggers"]
        if (
            not isinstance(triggers, list)
            or not triggers
            or any(not isinstance(trigger, str) or not trigger for trigger in triggers)
        ):
            raise AntiPatternCatalogError(
                f"Anti-pattern {identifier!r} triggers must be a non-empty string array"
            )
        compiled_triggers: list[str] = []
        for trigger in triggers:
            try:
                re.compile(trigger, flags=re.IGNORECASE)
            except re.error as exc:
                raise AntiPatternCatalogError(
                    f"Anti-pattern {identifier!r} has invalid trigger {trigger!r}: {exc}"
                ) from exc
            compiled_triggers.append(trigger)

        validated.append({**raw_entry, "triggers": compiled_triggers})

    return tuple(validated)


def load_antipattern_catalog(catalog_path: str | Path | None = None) -> list[dict[str, Any]]:
    """Load and schema-validate the anti-pattern catalog."""
    path = Path(catalog_path) if catalog_path is not None else CATALOG_PATH
    entries = _load_validated_catalog(str(path.resolve()))
    return [{**entry, "triggers": list(entry["triggers"])} for entry in entries]


def _normalize_process(process: str | None) -> str | None:
    if process is None:
        return None
    if not isinstance(process, str):
        raise TypeError("process must be a string or None")
    normalized = process.strip().casefold()
    if normalized not in _PROCESS_ALIASES:
        valid = ", ".join(sorted(PROCESSES))
        raise ValueError(f"Unknown process {process!r}; expected one of: {valid}")
    return _PROCESS_ALIASES[normalized]


def match_design_antipatterns(
    request_text: str,
    process: str | None = None,
    material: str | None = None,
) -> list[dict[str, Any]]:
    """Return deterministic, severity-ranked warnings for a design request."""
    if not isinstance(request_text, str):
        raise TypeError("request_text must be a string")
    if not request_text.strip():
        raise ValueError("request_text must not be empty")
    if material is not None and not isinstance(material, str):
        raise TypeError("material must be a string or None")

    process_filter = _normalize_process(process)
    search_text = request_text.strip()
    if material and material.strip():
        search_text = f"{material.strip()} {search_text}"

    matches: list[dict[str, Any]] = []
    for entry in _load_validated_catalog(str(CATALOG_PATH.resolve())):
        if (
            process_filter is not None
            and entry["process"] not in {process_filter, "general"}
        ):
            continue

        matched_triggers = [
            trigger
            for trigger in entry["triggers"]
            if re.search(trigger, search_text, flags=re.IGNORECASE)
        ]
        if not matched_triggers:
            continue
        matches.append(
            {
                **entry,
                "triggers": list(entry["triggers"]),
                "matched_triggers": matched_triggers,
            }
        )

    matches.sort(
        key=lambda warning: (
            _SEVERITY_RANK[warning["severity"]],
            -len(warning["matched_triggers"]),
            warning["id"],
        )
    )
    for rank, warning in enumerate(matches, start=1):
        warning["rank"] = rank
    return matches
