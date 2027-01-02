from __future__ import annotations

import base64
import json
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import pytest

from walter_mcp.cli import (
    build_lmstudio_deeplink,
    configure_lmstudio,
    parse_args,
)
from walter_mcp.doctor import check_lmstudio, lmstudio_config_path


def test_configure_lmstudio_creates_config(
    tmp_path: Path,
) -> None:
    path, deeplink = configure_lmstudio(
        home=tmp_path,
        command="/opt/walter/bin/walter-mcp",
    )

    document = json.loads(path.read_text(encoding="utf-8"))
    assert path == tmp_path / ".lmstudio" / "mcp.json"
    assert document == {
        "mcpServers": {
            "walter": {
                "command": "/opt/walter/bin/walter-mcp",
                "args": ["mcp", "--toolsets", "local"],
                "env": {"WALTER_BRIDGE_PORT": "43871"},
            }
        }
    }
    assert deeplink.startswith("lmstudio://add_mcp?name=walter&config=")


def test_configure_lmstudio_preserves_other_servers_and_top_level_values(
    tmp_path: Path,
) -> None:
    path = tmp_path / "mcp.json"
    path.write_text(
        json.dumps(
            {
                "theme": "dark",
                "mcpServers": {
                    "filesystem": {"command": "fs-server", "args": ["/data"]},
                    "walter": {"command": "old-walter"},
                },
            }
        ),
        encoding="utf-8",
    )

    configure_lmstudio(
        config_path=path,
        command="/opt/walter-mcp",
        toolsets="core,modeling",
        port=44999,
    )

    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["theme"] == "dark"
    assert document["mcpServers"]["filesystem"] == {
        "command": "fs-server",
        "args": ["/data"],
    }
    assert document["mcpServers"]["walter"] == {
        "command": "/opt/walter-mcp",
        "args": ["mcp", "--toolsets", "core,modeling"],
        "env": {"WALTER_BRIDGE_PORT": "44999"},
    }


def test_configure_lmstudio_refuses_corrupt_json(tmp_path: Path) -> None:
    path = tmp_path / "mcp.json"
    original = '{"mcpServers":'
    path.write_text(original, encoding="utf-8")

    with pytest.raises(ValueError, match="Cannot read existing LM Studio config"):
        configure_lmstudio(config_path=path, command="/opt/walter-mcp")

    assert path.read_text(encoding="utf-8") == original


def test_lmstudio_config_path_resolution() -> None:
    assert lmstudio_config_path(Path("/home/engineer"), platform="linux") == Path(
        "/home/engineer/.lmstudio/mcp.json"
    )
    windows_path = lmstudio_config_path(
        platform="win32",
        environ={"USERPROFILE": "C:/Users/Engineer"},
    )
    assert windows_path == Path("C:/Users/Engineer/.lmstudio/mcp.json")


def test_lmstudio_deeplink_round_trips_exact_config() -> None:
    command = "uvx"
    args = ["mcp", "--toolsets", "local"]
    env = {"WALTER_BRIDGE_PORT": "43871"}

    deeplink = build_lmstudio_deeplink(command, args, env)
    parsed = urlparse(deeplink)
    encoded = parse_qs(parsed.query)["config"][0]
    decoded_json = base64.b64decode(unquote(encoded)).decode("utf-8")

    assert parsed.scheme == "lmstudio"
    assert parsed.netloc == "add_mcp"
    assert parse_qs(parsed.query)["name"] == ["walter"]
    assert decoded_json == json.dumps(
        {"command": command, "args": args, "env": env},
        separators=(",", ":"),
    )


def test_configure_lmstudio_supports_uvx(tmp_path: Path) -> None:
    path = tmp_path / "mcp.json"

    configure_lmstudio(config_path=path, use_uvx=True)

    walter = json.loads(path.read_text(encoding="utf-8"))["mcpServers"]["walter"]
    assert walter["command"] == "uvx"
    assert walter["args"] == [
        "--from",
        "walter-cad-assistant",
        "walter",
        "mcp",
        "--toolsets",
        "local",
    ]


def test_doctor_reports_missing_lmstudio_as_info(tmp_path: Path) -> None:
    check = check_lmstudio(tmp_path)

    assert check["status"] == "INFO"
    assert check["fix"] == "walter mcp configure lmstudio"


def test_doctor_reports_configured_lmstudio_as_pass(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path = tmp_path / "mcp.json"
    config_path.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "walter": {
                        "command": "walter",
                        "args": ["mcp", "--toolsets", "local"],
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    binaries = {"walter": "/opt/bin/walter", "lms": "/opt/bin/lms"}
    monkeypatch.setattr(
        "walter_mcp.doctor.shutil.which",
        lambda binary: binaries.get(binary),
    )

    check = check_lmstudio(config_path=config_path)

    assert check["status"] == "PASS"
    assert "/opt/bin/walter" in check["detail"]
    assert "lms" in check["detail"]


def test_doctor_reports_broken_lmstudio_command_as_warn(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path = tmp_path / "mcp.json"
    config_path.write_text(
        json.dumps(
            {"mcpServers": {"walter": {"command": "/missing/walter-mcp"}}}
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("walter_mcp.doctor.shutil.which", lambda _binary: None)

    check = check_lmstudio(config_path=config_path)

    assert check["status"] == "WARN"
    assert "/missing/walter-mcp" in check["detail"]
    assert check["fix"] == "walter mcp configure lmstudio"


def test_doctor_warns_when_lmstudio_invokes_bare_walter_without_mcp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path = tmp_path / "mcp.json"
    config_path.write_text(
        json.dumps(
            {"mcpServers": {"walter": {"command": "walter", "args": []}}}
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "walter_mcp.doctor.shutil.which",
        lambda binary: "/opt/bin/walter" if binary == "walter" else None,
    )

    check = check_lmstudio(config_path=config_path)

    assert check["status"] == "WARN"
    assert "without the mcp subcommand" in check["detail"]
    assert check["fix"] == "walter mcp configure lmstudio"


def test_doctor_passes_uvx_lmstudio_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path = tmp_path / "mcp.json"
    config_path.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "walter": {
                        "command": "uvx",
                        "args": [
                            "--from",
                            "walter-cad-assistant",
                            "walter",
                            "mcp",
                            "--toolsets",
                            "local",
                        ],
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    binaries = {"uvx": "/opt/bin/uvx", "lms": "/opt/bin/lms"}
    monkeypatch.setattr(
        "walter_mcp.doctor.shutil.which",
        lambda binary: binaries.get(binary),
    )

    check = check_lmstudio(config_path=config_path)

    assert check["status"] == "PASS"
    assert "/opt/bin/uvx" in check["detail"]


def test_cli_parser_accepts_lmstudio_options() -> None:
    args = parse_args(
        [
            "configure",
            "lmstudio",
            "--use-uvx",
            "--toolsets",
            "core,modeling",
        ]
    )

    assert args.client == "lmstudio"
    assert args.use_uvx is True
    assert args.configure_toolsets == "core,modeling"
