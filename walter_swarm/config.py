"""Trusted, user-profile-only swarm worker configuration."""

from __future__ import annotations

import json
import os
import stat
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .errors import ConfigError
from .permissions import restrict_private
from .roles import get_role

BACKENDS = frozenset(
    {
        "agy_cli",
        "claude_cli",
        "codex_cli",
        "copilot_cli",
        "gemini_cli",
        "lmstudio_api",
        "mock",
    }
)


DEFAULT_CONFIG: dict[str, Any] = {
    "default": {
        "backend": "mock",
        "model": None,
        "timeout_seconds": 20,
        "max_tool_turns": 16,
        "command": [],
        "endpoint": "http://127.0.0.1:1234/v1",
        "extra_args": [],
    },
    "roles": {},
}


def _normalize_model(value: Any, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ConfigError(f"{name} must be a string or null")
    normalized = value.strip()
    if not normalized:
        return None
    if normalized.casefold() in {"null", "none"}:
        raise ConfigError(f"{name} must not use the null-like string {normalized!r}")
    return normalized


@dataclass(frozen=True)
class BackendSpec:
    backend: str = "mock"
    model: str | None = None
    timeout_seconds: float = 20.0
    command: tuple[str, ...] = ()
    endpoint: str = "http://127.0.0.1:1234/v1"
    extra_args: tuple[str, ...] = ()
    max_tool_turns: int = 16

    def __post_init__(self) -> None:
        object.__setattr__(self, "model", _normalize_model(self.model, "model"))


def trusted_config_path() -> Path:
    if os.name == "nt":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "walter-cad" / "swarm_config.json"
    base = os.environ.get("XDG_CONFIG_HOME")
    directory = Path(base).expanduser() if base else Path.home() / ".config"
    return directory / "walter-cad" / "swarm_config.json"


def _check_trusted_file(path: Path) -> None:
    if path.is_symlink():
        raise ConfigError("Swarm config must not be a symbolic link")
    if os.name == "nt":
        restrict_private(path)
        return
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & 0o077:
        raise ConfigError("Swarm config permissions must be 0600 or stricter")
    if hasattr(os, "getuid") and path.stat().st_uid != os.getuid():
        raise ConfigError("Swarm config must be owned by the current user")


def _parse_spec(value: Any, name: str) -> BackendSpec:
    if not isinstance(value, Mapping):
        raise ConfigError(f"{name} must be a JSON object")
    allowed = {
        "backend",
        "model",
        "timeout_seconds",
        "max_tool_turns",
        "command",
        "endpoint",
        "extra_args",
    }
    extra = set(value) - allowed
    if extra:
        raise ConfigError(f"{name} contains unknown fields", details=sorted(extra))
    backend = value.get("backend", "mock")
    if backend not in BACKENDS:
        raise ConfigError(f"{name}.backend is unsupported", details=backend)
    model = _normalize_model(value.get("model"), f"{name}.model")
    timeout = value.get("timeout_seconds", 20)
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
        raise ConfigError(f"{name}.timeout_seconds must be positive")
    max_tool_turns = value.get("max_tool_turns", 16)
    if (
        not isinstance(max_tool_turns, int)
        or isinstance(max_tool_turns, bool)
        or max_tool_turns <= 0
    ):
        raise ConfigError(f"{name}.max_tool_turns must be a positive integer")
    endpoint = value.get("endpoint", "http://127.0.0.1:1234/v1")
    if not isinstance(endpoint, str):
        raise ConfigError(f"{name}.endpoint must be an HTTP(S) URL")
    parsed_endpoint = urlsplit(endpoint)
    if (
        parsed_endpoint.scheme not in {"http", "https"}
        or parsed_endpoint.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed_endpoint.username is not None
        or parsed_endpoint.password is not None
        or parsed_endpoint.query
        or parsed_endpoint.fragment
    ):
        raise ConfigError(f"{name}.endpoint must stay on the local loopback interface")
    arrays: dict[str, tuple[str, ...]] = {}
    for key in ("command", "extra_args"):
        raw = value.get(key, [])
        if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
            raise ConfigError(f"{name}.{key} must be an array of strings")
        arrays[key] = tuple(raw)
    return BackendSpec(
        backend=backend,
        model=model,
        timeout_seconds=float(timeout),
        max_tool_turns=max_tool_turns,
        command=arrays["command"],
        endpoint=endpoint.rstrip("/"),
        extra_args=arrays["extra_args"],
    )


class SwarmConfig:
    def __init__(self, *, default: BackendSpec, roles: Mapping[str, BackendSpec]):
        self.default = default
        self.roles = dict(roles)

    @classmethod
    def load(cls, path: str | Path | None = None) -> SwarmConfig:
        trusted_path = trusted_config_path().absolute()
        config_path = (
            trusted_path
            if path is None
            else Path(path).expanduser().absolute()
        )
        if config_path != trusted_path:
            raise ConfigError("Swarm config may only be loaded from the trusted user profile")
        if config_path.is_symlink():
            raise ConfigError("Swarm config must not be a symbolic link")
        if not config_path.exists():
            default = _parse_spec(DEFAULT_CONFIG["default"], "default")
            return cls(default=default, roles={})
        _check_trusted_file(config_path)
        try:
            value = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ConfigError("Cannot read trusted swarm config") from exc
        if not isinstance(value, Mapping) or set(value) != {"default", "roles"}:
            raise ConfigError("swarm config requires exactly default and roles")
        default = _parse_spec(value["default"], "default")
        raw_roles = value["roles"]
        if not isinstance(raw_roles, Mapping):
            raise ConfigError("roles must be a JSON object")
        roles: dict[str, BackendSpec] = {}
        for role_id, spec in raw_roles.items():
            if not isinstance(role_id, str):
                raise ConfigError("role keys must be strings")
            get_role(role_id)
            roles[role_id] = _parse_spec(spec, f"roles.{role_id}")
        return cls(default=default, roles=roles)

    def for_role(self, role_id: str) -> BackendSpec:
        get_role(role_id)
        return self.roles.get(role_id, self.default)


def write_trusted_default(path: str | Path | None = None) -> Path:
    trusted_path = trusted_config_path().absolute()
    target = trusted_path if path is None else Path(path).expanduser().absolute()
    if target != trusted_path:
        raise ConfigError("Swarm config may only be written to the trusted user profile")
    if target.is_symlink():
        raise ConfigError("Swarm config must not be a symbolic link")
    target.parent.mkdir(parents=True, exist_ok=True)
    restrict_private(target.parent, directory=True)
    descriptor, name = tempfile.mkstemp(prefix=f".{target.name}.", dir=str(target.parent))
    temporary = Path(name)
    try:
        if os.name != "nt":
            os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(DEFAULT_CONFIG, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
        restrict_private(target)
    finally:
        if temporary.exists():
            temporary.unlink()
    return target


def write_trusted_config(
    default: BackendSpec,
    roles: Mapping[str, BackendSpec] | None = None,
    path: str | Path | None = None,
) -> Path:
    """Write a validated swarm backend configuration to the trusted user profile."""
    trusted_path = trusted_config_path().absolute()
    target = trusted_path if path is None else Path(path).expanduser().absolute()
    if target != trusted_path:
        raise ConfigError("Swarm config may only be written to the trusted user profile")
    if target.is_symlink():
        raise ConfigError("Swarm config must not be a symbolic link")

    role_specs = dict(roles or {})
    for role_id in role_specs:
        get_role(role_id)
    document = {
        "default": {
            "backend": default.backend,
            "model": default.model,
            "timeout_seconds": default.timeout_seconds,
            "max_tool_turns": default.max_tool_turns,
            "command": list(default.command),
            "endpoint": default.endpoint,
            "extra_args": list(default.extra_args),
        },
        "roles": {
            role_id: {
                "backend": spec.backend,
                "model": spec.model,
                "timeout_seconds": spec.timeout_seconds,
                "max_tool_turns": spec.max_tool_turns,
                "command": list(spec.command),
                "endpoint": spec.endpoint,
                "extra_args": list(spec.extra_args),
            }
            for role_id, spec in role_specs.items()
        },
    }
    _parse_spec(document["default"], "default")
    for role_id, raw_spec in document["roles"].items():
        _parse_spec(raw_spec, f"roles.{role_id}")

    target.parent.mkdir(parents=True, exist_ok=True)
    restrict_private(target.parent, directory=True)
    descriptor, name = tempfile.mkstemp(prefix=f".{target.name}.", dir=str(target.parent))
    temporary = Path(name)
    try:
        if os.name != "nt":
            os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(document, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
        restrict_private(target)
    finally:
        if temporary.exists():
            temporary.unlink()
    return target
