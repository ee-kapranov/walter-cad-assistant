from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from walter_bridge.dispatcher import BridgeDispatcher
from walter_bridge.fem import child_main
from walter_bridge.status import AgentStatus
from walter_bridge.worker import BackgroundJob, sanitized_worker_environment


class ManualClock:
    def __init__(self) -> None:
        self.value = 100.0

    def __call__(self) -> float:
        return self.value


def test_status_transitions_and_ttl_expiry() -> None:
    clock = ManualClock()
    status = AgentStatus(clock=clock)

    thinking = status.set("thinking", "Reviewing design constraints", ttl_seconds=10)
    clock.value += 2.5
    thinking_snapshot = status.snapshot()
    status.set("proposing", "Waiting for Go", ttl_seconds=10)
    clock.value += 11.0

    assert thinking["state"] == "thinking"
    assert thinking_snapshot["elapsed_seconds"] == 2.5
    assert status.snapshot() == {
        "state": "idle",
        "stage_label": "",
        "started_at": 113.5,
        "elapsed_seconds": 0.0,
        "active_job_id": None,
        "agent_name": None,
        "agent_role": None,
        "last_agent_name": None,
        "last_agent_role": None,
    }


def test_status_preserves_last_agent_across_idle_and_ttl_expiry() -> None:
    clock = ManualClock()
    status = AgentStatus(clock=clock)

    active = status.set(
        "modeling",
        "add_pad",
        ttl_seconds=10,
        agent_name="walter-builder",
        agent_role="builder",
    )
    assert active["agent_name"] == "walter-builder"
    assert active["agent_role"] == "builder"
    assert active["last_agent_name"] == "walter-builder"
    assert active["last_agent_role"] == "builder"

    idle = status.idle()
    assert idle["state"] == "idle"
    assert idle["agent_name"] is None
    assert idle["agent_role"] is None
    assert idle["last_agent_name"] == "walter-builder"
    assert idle["last_agent_role"] == "builder"

    status.set(
        "auditing",
        "audit_geometry",
        ttl_seconds=5,
        agent_name="walter-qa",
        agent_role="qa_readonly",
    )
    clock.value += 6.0
    expired = status.snapshot()
    assert expired["state"] == "idle"
    assert expired["agent_name"] is None
    assert expired["agent_role"] is None
    assert expired["last_agent_name"] == "walter-qa"
    assert expired["last_agent_role"] == "qa_readonly"


def test_status_bounds_stage_label_and_tracks_job() -> None:
    status = AgentStatus()
    current = status.set(
        "solving",
        "  Running FEM   ",
        ttl_seconds=30,
        active_job_id="job-1",
    )

    assert current["stage_label"] == "Running FEM"
    assert current["active_job_id"] == "job-1"
    assert status.snapshot()["state"] == "solving"


def test_status_refreshes_ttl_without_resetting_elapsed_time() -> None:
    clock = ManualClock()
    status = AgentStatus(clock=clock)
    status.set("thinking", ttl_seconds=5)
    clock.value += 4
    refreshed = status.set("thinking", "Still thinking", ttl_seconds=10)
    clock.value += 6

    assert refreshed["elapsed_seconds"] == 4.0
    assert status.snapshot()["state"] == "thinking"
    clock.value += 5
    assert status.snapshot()["state"] == "idle"


def test_status_rejects_invalid_job_association() -> None:
    with pytest.raises(TypeError, match="active_job_id"):
        AgentStatus().set("solving", active_job_id=42)  # type: ignore[arg-type]


def test_background_job_times_out_and_cleans_workspace(tmp_path: Path) -> None:
    workspace = tmp_path / "job"
    workspace.mkdir()
    job = BackgroundJob(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        job_id="timeout-job",
        workspace=workspace,
        result_path=workspace / "result.json",
        timeout_seconds=0.1,
        environment=os.environ.copy(),
        poll_interval=0.01,
    )

    job.start()
    status = job.wait(3)

    assert status["status"] == "timed_out"
    assert not workspace.exists()


def test_background_job_cancels_and_cleans_workspace(tmp_path: Path) -> None:
    workspace = tmp_path / "job"
    workspace.mkdir()
    job = BackgroundJob(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        job_id="cancel-job",
        workspace=workspace,
        result_path=workspace / "result.json",
        timeout_seconds=10,
        environment=os.environ.copy(),
        poll_interval=0.01,
    )

    job.start()
    deadline = time.monotonic() + 2
    while job.process is None and time.monotonic() < deadline:
        time.sleep(0.01)
    assert job.cancel() is True
    status = job.wait(3)

    assert status["status"] == "cancelled"
    assert not workspace.exists()


def test_background_job_terminal_state_cannot_be_overwritten(tmp_path: Path) -> None:
    workspace = tmp_path / "job"
    workspace.mkdir()
    job = BackgroundJob(
        [sys.executable, "-c", "print('done')"],
        job_id="terminal-job",
        workspace=workspace,
        result_path=workspace / "result.json",
        timeout_seconds=10,
        environment=os.environ.copy(),
    )
    job.result_path.write_text("{}", encoding="utf-8")
    job.start()
    job.wait(3)
    terminal = job.snapshot()

    assert job.cancel() is False
    assert job.snapshot() == terminal


def test_background_job_retains_success_artifact_for_main_thread_import(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "job"
    workspace.mkdir()
    result_path = workspace / "result.json"
    job = BackgroundJob(
        [
            sys.executable,
            "-c",
            (
                "from pathlib import Path; "
                f"Path({str(result_path)!r}).write_text("
                "'{\"solved\": true}', encoding='utf-8')"
            ),
        ],
        job_id="retained-job",
        workspace=workspace,
        result_path=result_path,
        timeout_seconds=10,
        environment=os.environ.copy(),
        retain_workspace_on_success=True,
    )

    job.start()
    status = job.wait(3)

    assert status["status"] == "completed"
    assert result_path.is_file()
    job._remove_workspace()
    assert not workspace.exists()


def test_worker_environment_excludes_bridge_credentials() -> None:
    environment = sanitized_worker_environment(
        {
            "PATH": "/usr/bin",
            "WALTER_BRIDGE_TOKEN": "secret-token",
            "WALTER_BRIDGE_TOKEN_FILE": "/tmp/bridge.token",
            "PYTHONPATH": "/unsafe",
        }
    )

    assert environment == {
        "PATH": "/usr/bin",
        "PYTHONUNBUFFERED": "1",
    }


def test_background_job_preserves_structured_child_error(tmp_path: Path) -> None:
    workspace = tmp_path / "job"
    workspace.mkdir()
    result_path = workspace / "result.json"
    error = {
        "worker_error": {
            "error_code": "MESH_FAILED",
            "message": "Gmsh child failed",
            "data": {"stage": "meshing"},
        }
    }
    job = BackgroundJob(
        [
            sys.executable,
            "-c",
            (
                "import json, pathlib; "
                f"pathlib.Path({str(result_path)!r}).write_text("
                f"json.dumps({error!r}))"
            ),
        ],
        job_id="child-error-job",
        workspace=workspace,
        result_path=result_path,
        timeout_seconds=10,
        environment=os.environ.copy(),
    )

    job.start()
    status = job.wait(3)

    assert status["status"] == "failed"
    assert status["error"] == "Gmsh child failed"
    assert status["result"] == {
        "error_code": "MESH_FAILED",
        "data": {"stage": "meshing"},
    }
    assert not workspace.exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX process-group assertion")
def test_background_job_cancel_terminates_child_process_tree(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "job"
    workspace.mkdir()
    child_pid_path = tmp_path / "child.pid"
    child_code = (
        "import signal,time; "
        "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "time.sleep(30)"
    )
    parent_code = (
        "import pathlib,subprocess,sys,time; "
        f"child=subprocess.Popen([{sys.executable!r},'-c',{child_code!r}]); "
        f"pathlib.Path({str(child_pid_path)!r}).write_text(str(child.pid)); "
        "time.sleep(30)"
    )
    job = BackgroundJob(
        [sys.executable, "-c", parent_code],
        job_id="tree-job",
        workspace=workspace,
        result_path=workspace / "result.json",
        timeout_seconds=10,
        environment=os.environ.copy(),
    )

    job.start()
    deadline = time.monotonic() + 3
    while not child_pid_path.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert child_pid_path.is_file()
    child_pid = int(child_pid_path.read_text(encoding="utf-8"))

    assert job.cancel() is True
    assert job.wait(3)["status"] == "cancelled"
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        try:
            with Path(f"/proc/{child_pid}/stat").open(encoding="utf-8") as stream:
                process_state = stream.read().split()[2]
        except FileNotFoundError:
            break
        if process_state == "Z":
            break
        time.sleep(0.01)
    else:
        pytest.fail("child process remained alive after group cancellation")

    assert not workspace.exists()


class FakeDocument:
    Name = "Document"

    def saveCopy(self, path: str) -> None:
        Path(path).write_bytes(b"snapshot")


class FakeApp:
    ActiveDocument = FakeDocument()

    @classmethod
    def listDocuments(cls) -> dict[str, FakeDocument]:
        return {cls.ActiveDocument.Name: cls.ActiveDocument}

    @classmethod
    def getDocument(cls, _name: str) -> FakeDocument:
        return cls.ActiveDocument


class FakeWorker:
    def __init__(self) -> None:
        self.request: dict[str, Any] | None = None
        self.state = "running"

    def start_python_job(self, **kwargs: Any) -> SimpleNamespace:
        self.request = kwargs["request"]
        return SimpleNamespace(job_id="job-1")

    def status(self, _job_id: str) -> dict[str, Any]:
        return {
            "job_id": "job-1",
            "status": self.state,
            **(
                {"result": {"state_revision": 0, "solved": True}}
                if self.state == "completed"
                else {}
            ),
        }

    def cancel(self, _job_id: str) -> dict[str, Any]:
        self.state = "cancelled"
        return self.status(_job_id)

    def cancel_all(self) -> None:
        return None


def test_dispatcher_releases_qtimer_while_fem_job_runs(
    monkeypatch: Any,
) -> None:
    worker = FakeWorker()
    bridge = BridgeDispatcher(FakeApp(), worker=worker)
    bridge._timer = object()
    monkeypatch.setattr(
        "walter_bridge.dispatcher.resolve_freecadcmd",
        lambda _app: "/usr/bin/freecadcmd",
    )
    future = bridge.submit(
        "run_fem_analysis",
        {
            "request_id": "request-1",
            "deadline_ms": int((time.time() + 10) * 1000),
            "expected_revision": 0,
            "object_name": "Beam",
            "timeout_seconds": 1,
        },
    )

    assert bridge.drain() == 1
    assert not future.done()
    assert bridge.agent_status.snapshot()["state"] == "solving"
    worker.state = "completed"
    assert bridge.drain() == 1
    assert future.result()["job_status"] == "completed"
    assert bridge.agent_status.snapshot()["state"] == "idle"


def test_status_reads_preserve_active_background_job(monkeypatch: Any) -> None:
    worker = FakeWorker()
    bridge = BridgeDispatcher(FakeApp(), worker=worker)
    bridge._timer = object()
    monkeypatch.setattr(
        "walter_bridge.dispatcher.resolve_freecadcmd",
        lambda _app: "/usr/bin/freecadcmd",
    )
    future = bridge.submit(
        "run_fem_analysis",
        {
            "request_id": "request-active",
            "deadline_ms": int((time.time() + 10) * 1000),
            "expected_revision": 0,
            "object_name": "Beam",
        },
    )
    assert bridge.drain() == 1

    bridge.execute("get_agent_status", {})
    status = bridge.agent_status.snapshot()
    assert status["state"] == "solving"
    assert status["active_job_id"] == "job-1"

    worker.state = "completed"
    assert bridge.drain() == 1
    assert future.result()["job_status"] == "completed"


def test_dispatcher_maps_cancelled_and_failed_fem_jobs(monkeypatch: Any) -> None:
    for worker_state, error_code in (
        ("cancelled", "CANCELLED"),
        ("failed", "SOLVER_FAILED"),
    ):
        worker = FakeWorker()
        bridge = BridgeDispatcher(FakeApp(), worker=worker)
        bridge._timer = object()
        monkeypatch.setattr(
            "walter_bridge.dispatcher.resolve_freecadcmd",
            lambda _app: "/usr/bin/freecadcmd",
        )
        future = bridge.submit(
            "run_fem_analysis",
            {
                "request_id": f"request-{worker_state}",
                "deadline_ms": int((time.time() + 10) * 1000),
                "expected_revision": 0,
                "object_name": "Beam",
            },
        )
        assert bridge.drain() == 1
        worker.state = worker_state

        assert bridge.drain() == 1
        with pytest.raises(Exception) as exc_info:
            future.result()
        assert exc_info.value.error_code == error_code


def test_fem_child_writes_structured_snapshot_result(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    snapshot = tmp_path / "Document.FCStd"
    snapshot.write_bytes(b"snapshot")
    request_path = tmp_path / "request.json"
    result_path = tmp_path / "result.json"
    request_path.write_text(
        json.dumps(
            {
                "document_path": str(snapshot),
                "state_revision": 7,
                "params": {"object_name": "Beam"},
            }
        ),
        encoding="utf-8",
    )
    closed: list[str] = []
    original = SimpleNamespace(Name="Beam")
    child_document = SimpleNamespace(
        Name="SnapshotDocument",
        Objects=[original],
        recompute=lambda: True,
        saveCopy=lambda path: Path(path).write_bytes(b"solved"),
    )
    child_app = SimpleNamespace(
        openDocument=lambda path: (
            child_document if Path(path) == snapshot else pytest.fail(path)
        ),
        closeDocument=closed.append,
    )
    monkeypatch.setitem(sys.modules, "FreeCAD", child_app)
    monkeypatch.setattr(
        "walter_bridge.fem.run_fem_analysis",
        lambda _app, document, revision, _params: (
            document.Objects.append(
                SimpleNamespace(Name="FEMResult", TypeId="Fem::FemResultObject")
            ),
            {
                "state_revision": revision,
                "solved": True,
            },
        )[1],
    )

    child_main(str(request_path), str(result_path))

    child_result = json.loads(result_path.read_text(encoding="utf-8"))
    assert child_result["state_revision"] == 7
    assert child_result["solved"] is True
    assert child_result["fem_object_names"] == ["FEMResult"]
    assert Path(child_result["solved_document_path"]).read_bytes() == b"solved"
    assert closed == ["SnapshotDocument"]


def test_fem_child_rejects_new_protected_source_objects(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    snapshot = workspace / "snapshot.FCStd"
    snapshot.write_bytes(b"snapshot")
    request_path = workspace / "request.json"
    result_path = workspace / "result.json"
    request_path.write_text(
        json.dumps(
            {
                "document_path": str(snapshot),
                "state_revision": 1,
                "params": {},
            }
        ),
        encoding="utf-8",
    )
    child_document = SimpleNamespace(
        Name="SnapshotDocument",
        Objects=[SimpleNamespace(Name="Beam", TypeId="PartDesign::Feature")],
        recompute=lambda: True,
        saveCopy=lambda _path: pytest.fail("protected artifact must not be saved"),
    )
    monkeypatch.setitem(
        sys.modules,
        "FreeCAD",
        SimpleNamespace(
            openDocument=lambda _path: child_document,
            closeDocument=lambda _name: None,
        ),
    )
    monkeypatch.setattr(
        "walter_bridge.fem.run_fem_analysis",
        lambda _app, document, _revision, _params: (
            document.Objects.append(
                SimpleNamespace(
                    Name="ImportedGeometry",
                    TypeId="PartDesign::Body",
                )
            ),
            {"solved": True},
        )[1],
    )

    child_main(str(request_path), str(result_path))

    error = json.loads(result_path.read_text(encoding="utf-8"))["worker_error"]
    assert error["error_code"] == "SOLVER_FAILED"
    assert error["data"]["object_names"] == ["ImportedGeometry"]


def test_fem_child_excludes_non_fem_diagnostics_from_manifest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    snapshot = workspace / "snapshot.FCStd"
    snapshot.write_bytes(b"snapshot")
    request_path = workspace / "request.json"
    result_path = workspace / "result.json"
    request_path.write_text(
        json.dumps(
            {
                "document_path": str(snapshot),
                "state_revision": 1,
                "params": {},
            }
        ),
        encoding="utf-8",
    )
    child_document = SimpleNamespace(
        Name="SnapshotDocument",
        Objects=[SimpleNamespace(Name="Beam", TypeId="PartDesign::Feature")],
        recompute=lambda: True,
        saveCopy=lambda path: Path(path).write_bytes(b"solved"),
    )
    monkeypatch.setitem(
        sys.modules,
        "FreeCAD",
        SimpleNamespace(
            openDocument=lambda _path: child_document,
            closeDocument=lambda _name: None,
        ),
    )
    monkeypatch.setattr(
        "walter_bridge.fem.run_fem_analysis",
        lambda _app, document, _revision, _params: (
            document.Objects.extend(
                [
                    SimpleNamespace(
                        Name="FEMResult",
                        TypeId="Fem::FemResultObject",
                    ),
                    SimpleNamespace(
                        Name="ccx_dat_file",
                        TypeId="App::TextDocument",
                    ),
                ]
            ),
            {"solved": True},
        )[1],
    )

    child_main(str(request_path), str(result_path))

    result = json.loads(result_path.read_text(encoding="utf-8"))
    assert result["fem_object_names"] == ["FEMResult"]


def test_repeated_fem_result_imports_do_not_duplicate_source_dag_objects(
    tmp_path: Path,
) -> None:
    class ImportedObject:
        def __init__(
            self,
            name: str,
            type_id: str,
            *,
            label: str | None = None,
        ) -> None:
            self.Name = name
            self.Label = label or name
            self.TypeId = type_id
            self.PropertiesList: list[str] = []

        def isDerivedFrom(self, type_id: str) -> bool:
            return self.TypeId == type_id

    class FemResult(ImportedObject):
        def __init__(self, source: ImportedObject) -> None:
            super().__init__("FEMResult", "Fem::FemResultObject")
            self.Source = source
            self.PropertiesList = ["Source"]

        def getTypeIdOfProperty(self, name: str) -> str:
            assert name == "Source"
            return "App::PropertyLink"

    class Document:
        def __init__(self) -> None:
            self.Objects = [
                ImportedObject("Body", "PartDesign::Body"),
                ImportedObject("Sketch", "Sketcher::SketchObject"),
                ImportedObject("Parameters", "App::VarSet"),
            ]

        def getObject(self, name: str) -> ImportedObject | None:
            return next((obj for obj in self.Objects if obj.Name == name), None)

        def removeObject(self, name: str) -> None:
            self.Objects = [obj for obj in self.Objects if obj.Name != name]

        def mergeProject(self, _path: str) -> None:
            body_copy = ImportedObject(
                "Body001",
                "PartDesign::Body",
                label="Body",
            )
            sketch_copy = ImportedObject(
                "Sketch001",
                "Sketcher::SketchObject",
                label="Sketch",
            )
            varset_copy = ImportedObject(
                "Parameters001",
                "App::VarSet",
                label="Parameters",
            )
            self.Objects.extend(
                [
                    body_copy,
                    sketch_copy,
                    varset_copy,
                    ImportedObject(
                        "FEMAnalysisMaterial",
                        "App::MaterialObjectPython",
                    ),
                    FemResult(body_copy),
                ]
            )

    artifact = tmp_path / "solved.FCStd"
    artifact.write_bytes(b"artifact")
    document = Document()

    for _ in range(2):
        BridgeDispatcher._merge_fem_artifact(
            document,
            artifact,
            fem_object_names=["FEMAnalysisMaterial", "FEMResult"],
        )
        assert [
            obj.Name
            for obj in document.Objects
            if obj.TypeId == "PartDesign::Body"
        ] == ["Body"]
        assert [
            obj.Name
            for obj in document.Objects
            if obj.TypeId == "Sketcher::SketchObject"
        ] == ["Sketch"]
        assert [
            obj.Name
            for obj in document.Objects
            if obj.TypeId == "App::VarSet"
        ] == ["Parameters"]
        result = document.getObject("FEMResult")
        assert isinstance(result, FemResult)
        assert result.Source is document.getObject("Body")
        assert (
            document.getObject("FEMAnalysisMaterial").TypeId
            == "App::MaterialObjectPython"
        )


def test_fem_child_rejects_document_outside_snapshot_workspace(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    external = tmp_path / "live.FCStd"
    external.write_bytes(b"live")
    request_path = workspace / "request.json"
    result_path = workspace / "result.json"
    request_path.write_text(
        json.dumps(
            {
                "document_path": str(external),
                "state_revision": 3,
                "params": {},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setitem(sys.modules, "FreeCAD", SimpleNamespace())

    child_main(str(request_path), str(result_path))

    error = json.loads(result_path.read_text(encoding="utf-8"))["worker_error"]
    assert error["error_code"] == "SOLVER_FAILED"
    assert "snapshot in its workspace" in error["message"]
