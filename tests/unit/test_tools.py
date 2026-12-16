from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from walter_bridge.protocol import WalterRpcError
from walter_tools import loader as loader_module
from walter_tools.loader import ToolLoader
from walter_tools.sdk import validate_tool_source


def _write_fixture(root: Path, source: str, *, test_status: str = "passing") -> ToolLoader:
    module_dir = root / "tools"
    module_dir.mkdir(parents=True)
    module_name = "walter_tools.tools.test_dynamic_tool"
    (module_dir / "test_dynamic_tool.py").write_text(source, encoding="utf-8")
    entry = {
        "id": "dynamic_tool",
        "version": "1.0.0",
        "category": "inspection",
        "description": "A dynamic test tool",
        "tags": ["test"],
        "min_freecad_version": "1.0",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "required": ["value"],
            "properties": {
                "value": {"type": "integer", "minimum": 1},
            },
        },
        "returns": {
            "type": "object",
            "additionalProperties": False,
            "required": ["value"],
            "properties": {
                "value": {"type": "integer", "minimum": 1},
            },
        },
        "native_objects_created": [],
        "usage_count": 0,
        "test_status": test_status,
        "module": module_name,
        "entrypoint": "run",
    }
    if test_status == "passing":
        entry.update(
            {
                "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
                "verified_at": "2026-12-05T00:00:00+00:00",
                "verified_freecad_version": "1.1.1",
            }
        )
    registry = {
        "schema_version": 1,
        "tools": [entry],
    }
    (root / "registry.json").write_text(
        json.dumps(registry, indent=2) + "\n",
        encoding="utf-8",
    )
    return ToolLoader(root)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("import os\n", "forbidden_import"),
        ("import subprocess\n", "forbidden_import"),
        ("import walter_tools.loader\n", "forbidden_import"),
        ("eval('1 + 1')\n", "forbidden_call"),
        (
            "def run(document, params):\n"
            "    importer = __builtins__['__import__']\n"
            "    return importer('subprocess')\n",
            "forbidden_name",
        ),
        (
            "def run(document, params):\n"
            "    return ().__class__.__bases__[0].__subclasses__()\n",
            "forbidden_attribute",
        ),
        ("while True:\n    pass\n", "blocking_loop"),
    ],
)
def test_ast_policy_rejects_unsafe_tool_source(source: str, message: str) -> None:
    with pytest.raises(WalterRpcError, match="Reusable tool") as exc_info:
        validate_tool_source(source)

    assert exc_info.value.data["policy"] == message


@pytest.mark.parametrize(
    ("event", "args"),
    [
        ("subprocess.Popen", (["id"],)),
        ("socket.connect", (object(), ("127.0.0.1", 43871))),
        ("open", ("/etc/walter-security-test", "w", 577)),
    ],
)
def test_promotion_audit_policy_rejects_escape_events(
    event: str,
    args: tuple[object, ...],
) -> None:
    with pytest.raises(PermissionError, match="Promotion verifier blocked"):
        loader_module._promotion_audit_event(event, args)


def test_promotion_audit_policy_allows_null_device_write() -> None:
    loader_module._promotion_audit_event("open", (os.devnull, "w", 577))


def test_promotion_audit_policy_limits_deletions_to_sandbox(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    monkeypatch.setenv("WALTER_PROMOTION_SANDBOX_DIR", str(sandbox))

    loader_module._promotion_audit_event("os.remove", (sandbox / "temporary.txt",))
    loader_module._promotion_audit_event("shutil.rmtree", (sandbox / "temporary",))
    loader_module._promotion_audit_event(
        "os.rename",
        (sandbox / "registry.tmp", sandbox / "registry.json"),
    )
    with pytest.raises(PermissionError, match="outside sandbox"):
        loader_module._promotion_audit_event("os.remove", (tmp_path / "host.txt",))
    with pytest.raises(PermissionError, match="outside sandbox"):
        loader_module._promotion_audit_event(
            "os.rename",
            (sandbox / "registry.tmp", tmp_path / "registry.json"),
        )


def test_promotion_audit_policy_resolves_sandbox_descriptors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    path = sandbox / "temporary.txt"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
    directory_descriptor = os.open(sandbox, os.O_RDONLY)
    try:
        monkeypatch.setenv("WALTER_PROMOTION_SANDBOX_DIR", str(sandbox))
        loader_module._promotion_audit_event("open", (descriptor, "w", os.O_WRONLY))
        loader_module._promotion_audit_event(
            "os.remove",
            (path.name, directory_descriptor),
        )
    finally:
        os.close(descriptor)
        os.close(directory_descriptor)


def test_registry_search_exposes_only_stable_matching_tools(tmp_path: Path) -> None:
    loader = _write_fixture(
        tmp_path,
        "def run(document, params):\n    return {'value': params['value']}\n",
    )
    failing = _write_fixture(
        tmp_path / "failing",
        "def run(document, params):\n    return {'value': params['value']}\n",
        test_status="failing",
    )

    assert loader.search("dynamic")["count"] == 1
    assert loader.search(category="modeling")["count"] == 0
    assert failing.search()["count"] == 0


def test_registry_lock_uses_windows_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loader = _write_fixture(
        tmp_path,
        "def run(document, params):\n    return {'value': params['value']}\n",
    )
    calls: list[tuple[int, int, int]] = []
    fake_msvcrt = SimpleNamespace(
        LK_NBLCK=1,
        LK_UNLCK=2,
        locking=lambda descriptor, operation, length: calls.append(
            (descriptor, operation, length)
        ),
    )
    monkeypatch.setattr(loader_module.sys, "platform", "win32")
    monkeypatch.setattr(loader_module, "msvcrt", fake_msvcrt, raising=False)

    with loader._registry_transaction() as registry:
        assert registry["schema_version"] == 1

    assert [operation for _, operation, _ in calls] == [
        fake_msvcrt.LK_NBLCK,
        fake_msvcrt.LK_UNLCK,
    ]
    assert all(length == 1 for _, _, length in calls)


def test_tool_rejects_unverified_hot_reload(tmp_path: Path) -> None:
    loader = _write_fixture(
        tmp_path,
        "def run(document, params):\n    return {'value': params['value']}\n",
    )
    try:
        first, token = loader.run(
            document=object(),
            tool_id="dynamic_tool",
            params={"value": 1},
            freecad_version="1.1.4",
        )
        assert first == {"value": 1}
        assert token.previous_count == 0

        module_path = tmp_path / "tools" / "test_dynamic_tool.py"
        module_path.write_text(
            "def run(document, params):\n    return {'value': params['value'] + 1}\n",
            encoding="utf-8",
        )
        with pytest.raises(WalterRpcError) as exc_info:
            loader.run(
                document=object(),
                tool_id="dynamic_tool",
                params={"value": 1},
                freecad_version="1.1.4",
            )
        assert exc_info.value.error_code == "TOOL_SOURCE_MISMATCH"
        assert loader.search()["tools"][0]["usage_count"] == 1
    finally:
        sys.modules.pop("walter_tools.tools.test_dynamic_tool", None)


def test_tool_usage_rolls_back_and_parameters_are_strict(tmp_path: Path) -> None:
    loader = _write_fixture(
        tmp_path,
        "def run(document, params):\n    raise ValueError('expected')\n",
    )
    with pytest.raises(ValueError, match="expected"):
        loader.run(
            document=object(),
            tool_id="dynamic_tool",
            params={"value": 1},
            freecad_version="1.1.4",
        )
    assert loader.search()["tools"][0]["usage_count"] == 0

    with pytest.raises(WalterRpcError, match="unexpected fields"):
        loader.run(
            document=object(),
            tool_id="dynamic_tool",
            params={"value": 1, "extra": True},
            freecad_version="1.1.4",
        )


def test_tool_entry_rejects_unavailable_freecad_version(
    tmp_path: Path,
) -> None:
    loader = _write_fixture(
        tmp_path,
        "def run(document, params):\n    return {'value': params['value']}\n",
    )
    with pytest.raises(WalterRpcError) as exc_info:
        loader.run(
            document=object(),
            tool_id="dynamic_tool",
            params={"value": 1},
            freecad_version="0.21",
        )

    assert exc_info.value.error_code == "WORKBENCH_UNAVAILABLE"
    assert loader.search()["tools"][0]["usage_count"] == 0


def test_tool_result_must_match_declared_schema(tmp_path: Path) -> None:
    loader = _write_fixture(
        tmp_path,
        "def run(document, params):\n    return {'value': 0}\n",
    )
    with pytest.raises(WalterRpcError, match=r"dynamic_tool\.params\.value"):
        loader.run(
            document=object(),
            tool_id="dynamic_tool",
            params={"value": 1},
            freecad_version="1.1.4",
        )
    assert loader.search()["tools"][0]["usage_count"] == 0


def test_promotion_candidate_is_validated_and_remains_unstable(tmp_path: Path) -> None:
    loader = _write_fixture(
        tmp_path,
        "def run(document, params):\n    return {'value': params['value']}\n",
    )
    entry = json.loads((tmp_path / "registry.json").read_text(encoding="utf-8"))["tools"][0]
    entry.update(
        {
            "id": "promoted_tool",
            "test_status": "passing",
            "usage_count": 9,
            "module": "walter_tools.tools.inspection.promoted_tool",
        }
    )

    result = loader.register_candidate(
        entry,
        "def run(document, params):\n    return {'value': params['value']}\n",
    )

    assert result["stable"] is False
    assert result["test_status"] == "untested"
    assert loader.search("promoted_tool")["count"] == 0
    registered = json.loads((tmp_path / "registry.json").read_text(encoding="utf-8"))["tools"]
    assert registered[-1]["test_status"] == "untested"
    assert registered[-1]["usage_count"] == 0
    assert Path(result["source_path"]).is_file()


def test_promotion_rejects_duplicates_and_policy_violations_without_mutation(
    tmp_path: Path,
) -> None:
    loader = _write_fixture(
        tmp_path,
        "def run(document, params):\n    return {'value': params['value']}\n",
    )
    entry = json.loads((tmp_path / "registry.json").read_text(encoding="utf-8"))["tools"][0]
    before = (tmp_path / "registry.json").read_text(encoding="utf-8")

    with pytest.raises(WalterRpcError, match="already exists"):
        loader.register_candidate(
            entry,
            "def run(document, params):\n    return {'value': params['value']}\n",
        )
    assert (tmp_path / "registry.json").read_text(encoding="utf-8") == before

    entry["id"] = "unsafe_candidate"
    entry["module"] = "walter_tools.tools.inspection.unsafe_candidate"
    with pytest.raises(WalterRpcError) as exc_info:
        loader.register_candidate(entry, "eval('1 + 1')\n")
    assert exc_info.value.data["policy"] == "forbidden_call"
    assert not (tmp_path / "tools" / "inspection" / "unsafe_candidate.py").exists()


def test_promoted_tool_is_discovered_and_reused_by_a_new_loader(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_one = _write_fixture(
        tmp_path,
        "def run(document, params):\n    return {'value': params['value']}\n",
    )
    entry = json.loads((tmp_path / "registry.json").read_text(encoding="utf-8"))["tools"][0]
    entry.update(
        {
            "id": "snap_fit_clip",
            "module": "walter_tools.tools.modeling.snap_fit_clip",
            "description": "Create a native parametric snap-fit clip.",
            "tags": ["snap", "clip", "enclosure"],
            "category": "modeling",
        }
    )
    source = "def run(document, params):\n    return {'value': params['value']}\n"
    session_one.register_candidate(entry, source)
    test_path = tmp_path / "tests" / "test_snap_fit_clip.py"
    test_path.parent.mkdir()
    test_path.write_text("def test_snap_fit_clip():\n    assert True\n", encoding="utf-8")
    monkeypatch.setattr(
        session_one,
        "_run_headless_test",
        lambda path, tool_id: {
            "freecad_version": "1.1.4",
            "test_path": str(path),
            "tool_id": tool_id,
        },
    )
    session_one.promote_candidate(
        "snap_fit_clip",
        {"tool_id": "other", "passed": True, "source_sha256": "fabricated"},
    )
    session_two = ToolLoader(tmp_path)
    promoted = session_two.search("snap")["tools"][0]
    assert promoted["id"] == "snap_fit_clip"
    assert promoted["source_sha256"] == hashlib.sha256(source.encode()).hexdigest()
    result, token = session_two.run(
        document=object(),
        tool_id="snap_fit_clip",
        params={"value": 3},
        freecad_version="1.1.4",
    )

    assert result == {"value": 3}
    assert token.previous_count == 0


def test_concurrent_usage_updates_are_locked_and_not_lost(tmp_path: Path) -> None:
    loader = _write_fixture(
        tmp_path,
        "def run(document, params):\n    return {'value': params['value']}\n",
    )
    threads = [
        threading.Thread(target=loader._increment_usage, args=("dynamic_tool",))
        for _ in range(20)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert loader.search()["tools"][0]["usage_count"] == 20
    assert json.loads((tmp_path / "registry.json").read_text())["schema_version"] == 1


def test_registry_schema_version_is_enforced(tmp_path: Path) -> None:
    loader = _write_fixture(
        tmp_path,
        "def run(document, params):\n    return {'value': params['value']}\n",
    )
    registry = json.loads((tmp_path / "registry.json").read_text())
    registry["schema_version"] = 999
    (tmp_path / "registry.json").write_text(json.dumps(registry), encoding="utf-8")
    with pytest.raises(WalterRpcError, match="schema_version") as exc_info:
        loader.search()
    assert exc_info.value.data["expected_schema_version"] == 1


def test_flatpak_freecad_verifier_resolution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loader = _write_fixture(tmp_path, "def run(document, params):\n    return {}\n")
    test_path = tmp_path / "tests" / "test_candidate.py"
    test_path.parent.mkdir()

    monkeypatch.delenv("WALTER_FREECAD_VERIFIER", raising=False)
    monkeypatch.delenv("FREECAD_APPIMAGE", raising=False)
    monkeypatch.delenv("APPIMAGE", raising=False)
    monkeypatch.delenv("FREECAD_FLATPAK_ID", raising=False)
    monkeypatch.setattr(
        loader_module.shutil,
        "which",
        lambda name: "/usr/bin/flatpak" if name == "flatpak" else None,
    )
    monkeypatch.setattr(
        loader_module.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=0),
    )

    command = loader._freecad_verifier_command(test_path, "dynamic_tool")

    assert command is not None
    assert command[:7] == [
        "/usr/bin/flatpak",
        "run",
        "--filesystem=host",
        "--command=freecadcmd",
        "org.freecad.FreeCAD",
        "-c",
        command[6],
    ]
    assert command[5] == "-c"
    assert "import json" in command[6]


def test_appimage_freecad_verifier_avoids_fuse_mount(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loader = _write_fixture(tmp_path, "def run(document, params):\n    return {}\n")
    appimage = tmp_path / "FreeCAD.AppImage"
    appimage.write_text("", encoding="utf-8")
    test_path = tmp_path / "tests" / "test_candidate.py"
    test_path.parent.mkdir()

    monkeypatch.delenv("WALTER_FREECAD_VERIFIER", raising=False)
    monkeypatch.setenv("APPIMAGE", str(appimage))
    monkeypatch.delenv("FREECAD_APPIMAGE", raising=False)

    command = loader._freecad_verifier_command(test_path, "dynamic_tool")

    assert command is not None
    assert command[:3] == [
        str(appimage),
        "--appimage-extract-and-run",
        "-c",
    ]
    assert "import json" in command[3]


def test_promotion_without_verifier_keeps_candidate_unstable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loader = _write_fixture(
        tmp_path,
        "def run(document, params):\n    return {'value': params['value']}\n",
    )
    entry = json.loads((tmp_path / "registry.json").read_text())["tools"][0]
    entry.update(
        {
            "id": "missing_verifier",
            "module": "walter_tools.tools.inspection.missing_verifier",
        }
    )
    loader.register_candidate(
        entry,
        "def run(document, params):\n    return {'value': params['value']}\n",
    )
    test_path = tmp_path / "tests" / "test_missing_verifier.py"
    test_path.parent.mkdir()
    test_path.write_text("def test_candidate():\n    assert True\n")
    monkeypatch.setattr(
        loader,
        "_freecad_verifier_command",
        lambda _path, _tool_id: None,
    )
    with pytest.raises(WalterRpcError) as exc_info:
        loader.promote_candidate("missing_verifier")
    assert exc_info.value.error_code == "VERIFIER_UNAVAILABLE"
    assert loader._load_registry()["tools"][-1]["test_status"] == "untested"
