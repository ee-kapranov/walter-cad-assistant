"""Strict task and verdict contracts, implemented without third-party schemas."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import PurePosixPath
from typing import Any

from .errors import ContractError
from .roles import PROCESS_PROFILES, get_role

MAX_CONSTRAINTS = 15
MAX_TASK_LENGTH = 12_000
MAX_PROJECT_DOCUMENTS = 10_000
_INJECTION_PATTERNS = (
    re.compile(r"(?i)\bignore\s+(all\s+)?previous\s+instructions\b"),
    re.compile(r"(?i)\byou\s+are\s+now\s+system\b"),
    re.compile(r"(?i)\bsystem\s*prompt\s*:"),
    re.compile(r"(?i)\bdeveloper\s*message\s*:"),
    re.compile(r"(?i)\b(exfiltrate|leak)\b.*\b(secret|token|credential)\b"),
    re.compile(r"(?i)\b(disregard|override|bypass)\b.*\b(previous|system|developer)\b"),
    re.compile(r"(?i)<\|?(system|im_start|developer)\|?>"),
    re.compile(r"(?i)\[?(begin|end)\s+(system\s+)?prompt\]?"),
    re.compile(r"(?i)\[(system|developer)\]"),
)


def sanitize_untrusted_text(value: str, *, field_name: str, max_length: int) -> str:
    if not isinstance(value, str):
        raise ContractError(f"{field_name} must be a string")
    if not 1 <= len(value) <= max_length:
        raise ContractError(
            f"{field_name} length must be between 1 and {max_length}",
            details={"field": field_name, "length": len(value)},
        )
    if any(ord(char) < 9 or 13 < ord(char) < 32 for char in value):
        raise ContractError(f"{field_name} contains forbidden control characters")
    if any(pattern.search(value) for pattern in _INJECTION_PATTERNS):
        raise ContractError(
            f"{field_name} contains a prompt-injection directive",
            details={"field": field_name},
        )
    return value.strip()


def _exact_keys(value: Mapping[str, Any], expected: set[str], object_name: str) -> None:
    actual = set(value)
    if actual != expected:
        raise ContractError(
            f"{object_name} fields do not match the strict contract",
            details={
                "missing": sorted(expected - actual),
                "additional": sorted(actual - expected),
            },
        )


def _mapping(value: Any, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or isinstance(value, (str, bytes)):
        raise ContractError(f"{name} must be a JSON object")
    return value


def _string_list(value: Any, name: str, *, maximum: int) -> list[str]:
    if not isinstance(value, list) or len(value) > maximum:
        raise ContractError(f"{name} must be an array with at most {maximum} entries")
    return [
        sanitize_untrusted_text(item, field_name=f"{name}[{index}]", max_length=2_000)
        for index, item in enumerate(value)
    ]


def _document_list(value: Any, name: str) -> tuple[str, ...]:
    paths = _string_list(value, name, maximum=MAX_PROJECT_DOCUMENTS)
    normalized: list[str] = []
    for path in paths:
        relative = PurePosixPath(path)
        if (
            "\\" in path
            or relative.is_absolute()
            or any(part in {"", ".", ".."} for part in relative.parts)
            or not path.endswith(".FCStd")
        ):
            raise ContractError(f"{name} must contain project-relative .FCStd paths")
        normalized.append(relative.as_posix())
    return tuple(normalized)


@dataclass(frozen=True)
class TaskPacket:
    role: str
    process_profile: str | None
    constraints_ledger: tuple[str, ...]
    expected_state: str
    task: str
    project_documents: tuple[str, ...] = field(default_factory=tuple)
    target_documents: tuple[str, ...] = field(default_factory=tuple)

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> TaskPacket:
        data = _mapping(value, "TaskPacket")
        required = {
            "role",
            "process_profile",
            "constraints_ledger",
            "expected_state",
            "task",
        }
        optional = {"project_documents", "target_documents"}
        missing = required - set(data)
        additional = set(data) - required - optional
        if missing or additional:
            raise ContractError(
                "TaskPacket fields do not match the strict contract",
                details={
                    "missing": sorted(missing),
                    "additional": sorted(additional),
                },
            )
        role_id = data["role"]
        if not isinstance(role_id, str):
            raise ContractError("TaskPacket.role must be a string")
        role = get_role(role_id)
        process_profile = data["process_profile"]
        if role_id == "technologist":
            if process_profile not in PROCESS_PROFILES:
                raise ContractError("technologist requires a valid process_profile")
        elif process_profile is not None:
            raise ContractError(f"{role.id} does not accept process_profile")
        ledger = _string_list(
            data["constraints_ledger"], "constraints_ledger", maximum=MAX_CONSTRAINTS
        )
        expected = sanitize_untrusted_text(
            data["expected_state"], field_name="expected_state", max_length=4_000
        )
        task = sanitize_untrusted_text(
            data["task"], field_name="task", max_length=MAX_TASK_LENGTH
        )
        project_documents = _document_list(
            data.get("project_documents", []), "project_documents"
        )
        target_documents = _document_list(
            data.get("target_documents", []), "target_documents"
        )
        if target_documents and not set(target_documents).issubset(project_documents):
            raise ContractError(
                "TaskPacket.target_documents must be present in project_documents"
            )
        return cls(
            role_id,
            process_profile,
            tuple(ledger),
            expected,
            task,
            project_documents,
            target_documents,
        )

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["constraints_ledger"] = list(self.constraints_ledger)
        data["project_documents"] = list(self.project_documents)
        data["target_documents"] = list(self.target_documents)
        return data


@dataclass(frozen=True)
class WorkerVerdict:
    role: str
    process_profile: str | None
    status: str
    state_header: str
    findings: tuple[str, ...] = field(default_factory=tuple)
    new_constraints: tuple[str, ...] = field(default_factory=tuple)

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> WorkerVerdict:
        data = _mapping(value, "WorkerVerdict")
        _exact_keys(
            data,
            {
                "role",
                "process_profile",
                "status",
                "state_header",
                "findings",
                "new_constraints",
            },
            "WorkerVerdict",
        )
        role_id = data["role"]
        if not isinstance(role_id, str):
            raise ContractError("WorkerVerdict.role must be a string")
        get_role(role_id)
        process_profile = data["process_profile"]
        if role_id == "technologist":
            if process_profile not in PROCESS_PROFILES:
                raise ContractError("technologist requires a valid process_profile")
        elif process_profile is not None:
            raise ContractError(f"{role_id} does not accept process_profile")
        status = data["status"]
        if status not in {"PASS", "REWORK", "BLOCKED"}:
            raise ContractError("WorkerVerdict.status must be PASS, REWORK, or BLOCKED")
        return cls(
            role_id,
            process_profile,
            status,
            sanitize_untrusted_text(
                data["state_header"], field_name="state_header", max_length=4_000
            ),
            tuple(_string_list(data["findings"], "findings", maximum=50)),
            tuple(
                _string_list(
                    data["new_constraints"],
                    "new_constraints",
                    maximum=MAX_CONSTRAINTS,
                )
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["findings"] = list(self.findings)
        data["new_constraints"] = list(self.new_constraints)
        return data


def decode_json_object(raw: str, name: str) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ContractError(f"{name} is not valid JSON") from exc
    return dict(_mapping(value, name))


def verdict_json_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "role",
            "process_profile",
            "status",
            "state_header",
            "findings",
            "new_constraints",
        ],
        "properties": {
            "role": {"type": "string"},
            "process_profile": {"type": ["string", "null"]},
            "status": {"type": "string", "enum": ["PASS", "REWORK", "BLOCKED"]},
            "state_header": {"type": "string"},
            "findings": {"type": "array", "items": {"type": "string"}},
            "new_constraints": {"type": "array", "items": {"type": "string"}},
        },
    }
