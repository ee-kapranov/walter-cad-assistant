"""Cancelable subprocess jobs used for long W.A.L.T.E.R. operations."""

from __future__ import annotations

import json
import os
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
import time
from contextlib import suppress
from pathlib import Path
from typing import Any
from uuid import uuid4

JOB_STATES = frozenset(
    {"running", "completed", "cancelled", "timed_out", "failed"}
)


def resolve_freecadcmd(app: Any = None) -> str:
    configured = os.environ.get("FREECADCMD", "").strip()
    if configured:
        return configured
    for name in ("freecadcmd", "FreeCADCmd"):
        resolved = shutil.which(name)
        if resolved:
            return resolved
    executable = os.environ.get("APPIMAGE")
    if executable:
        return executable
    app_executable = getattr(app, "getApplicationPath", lambda: "")()
    if app_executable:
        candidate = Path(str(app_executable)) / "bin" / "freecadcmd"
        if candidate.is_file():
            return str(candidate)
    raise RuntimeError(
        "Cannot locate freecadcmd. Set FREECADCMD or run W.A.L.T.E.R. from a "
        "FreeCAD installation with a headless executable."
    )


def sanitized_worker_environment(environment: dict[str, str]) -> dict[str, str]:
    result = dict(environment)
    for key in (
        "LD_LIBRARY_PATH",
        "PYTHONHOME",
        "PYTHONPATH",
        "PYTHONINSPECT",
        "WALTER_BRIDGE_TOKEN",
        "WALTER_BRIDGE_TOKEN_FILE",
    ):
        result.pop(key, None)
    for key in list(result):
        if key.startswith("FLATPAK_") or key.startswith("APPIMAGE_"):
            result.pop(key, None)
    result["PYTHONUNBUFFERED"] = "1"
    return result


class BackgroundJob:
    """One process and its bounded filesystem workspace."""

    def __init__(
        self,
        command: list[str],
        *,
        job_id: str,
        workspace: Path,
        result_path: Path,
        timeout_seconds: float,
        environment: dict[str, str],
        poll_interval: float = 0.05,
        retain_workspace_on_success: bool = False,
    ) -> None:
        self.job_id = job_id
        self.workspace = workspace
        self.result_path = result_path
        self.timeout_seconds = timeout_seconds
        self.command = list(command)
        self.environment = dict(environment)
        self.poll_interval = poll_interval
        self.retain_workspace_on_success = retain_workspace_on_success
        self.process: subprocess.Popen[bytes] | None = None
        self.state = "running"
        self.error: str | None = None
        self.result: dict[str, Any] | None = None
        self.started_at = time.monotonic()
        self.finished_at: float | None = None
        self.stdout = b""
        self.stderr = b""
        self.cleanup_error: str | None = None
        self._cancel_requested = threading.Event()
        self._started = threading.Event()
        self._cleanup_complete = threading.Event()
        self._thread = threading.Thread(
            target=self._monitor,
            name=f"walter-job-{job_id}",
            daemon=True,
        )
        self._lock = threading.Lock()

    def start(self) -> None:
        if self._started.is_set():
            raise RuntimeError(f"Background job {self.job_id} was already started")
        self._started.set()
        started_at = time.monotonic()
        popen_kwargs: dict[str, Any] = {
            "env": self.environment,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "cwd": self.workspace,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            popen_kwargs["start_new_session"] = True
        try:
            process = subprocess.Popen(self.command, **popen_kwargs)
            with self._lock:
                self.process = process
                self.started_at = started_at
            try:
                self._thread.start()
            except Exception:
                self._terminate(process)
                raise
        except Exception:
            self._finish("failed", error="Background process could not be started")
            raise

    def cancel(self) -> bool:
        with self._lock:
            if self.state != "running":
                return False
            self._cancel_requested.set()
            process = self.process
        if process is not None:
            self._terminate(process)
            self._finish("cancelled")
        return True

    def wait(self, timeout: float | None = None) -> dict[str, Any]:
        self._thread.join(timeout)
        return self.snapshot()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            state = (
                self.state
                if self.state == "running" or self._cleanup_complete.is_set()
                else "running"
            )
            state = "failed" if state != "running" and self.cleanup_error else state
            elapsed = (self.finished_at or time.monotonic()) - self.started_at
            result: dict[str, Any] = {
                "job_id": self.job_id,
                "status": state,
                "elapsed_seconds": round(max(0.0, elapsed), 3),
            }
            if self.result is not None:
                result["result"] = self.result
            if self.error:
                result["error"] = self.error
            if self.cleanup_error:
                result["cleanup_error"] = self.cleanup_error
            if state == "failed":
                result["stderr"] = self.stderr.decode("utf-8", errors="replace")[-4000:]
            return result

    def _monitor(self) -> None:
        process = self.process
        if process is None:
            self._finish("failed", error="Background process was not started")
            return
        deadline = self.started_at + self.timeout_seconds
        try:
            while True:
                return_code = process.poll()
                if return_code is not None:
                    self.stdout, self.stderr = process.communicate()
                    if self._cancel_requested.is_set():
                        self._finish("cancelled")
                    elif return_code != 0:
                        diagnostics = self.stderr.decode("utf-8", errors="replace").strip()
                        self._finish(
                            "failed",
                            error=f"Background job exited with status {return_code}: "
                            f"{diagnostics[-2000:]}",
                        )
                    elif not self.result_path.is_file():
                        self._finish("failed", error="Background job produced no result")
                    else:
                        try:
                            payload = json.loads(
                                self.result_path.read_text(encoding="utf-8")
                            )
                            if not isinstance(payload, dict):
                                raise ValueError("job result must be a JSON object")
                            worker_error = payload.get("worker_error")
                            if worker_error is not None:
                                if not isinstance(worker_error, dict):
                                    raise ValueError("worker_error must be a JSON object")
                                error_code = str(worker_error.get("error_code") or "SOLVER_FAILED")
                                message = str(
                                    worker_error.get("message")
                                    or "Background job failed"
                                )
                                data = worker_error.get("data")
                                self._finish(
                                    "failed",
                                    error=message,
                                    result=(
                                        {
                                            "error_code": error_code,
                                            "data": (
                                                data if isinstance(data, dict) else {}
                                            ),
                                        }
                                    ),
                                )
                                return
                        except (OSError, ValueError, json.JSONDecodeError) as exc:
                            self._finish("failed", error=f"Invalid job result: {exc}")
                        else:
                            self._finish("completed", result=payload)
                    return
                if self._cancel_requested.is_set():
                    self._terminate(process)
                    self.stdout, self.stderr = process.communicate()
                    self._finish("cancelled")
                    return
                if time.monotonic() >= deadline:
                    self._terminate(process)
                    self.stdout, self.stderr = process.communicate()
                    self._finish("timed_out")
                    return
                time.sleep(self.poll_interval)
        except Exception as exc:
            self._terminate(process)
            self._finish("failed", error=f"Background job monitor failed: {exc}")
        finally:
            try:
                if not (
                    self.retain_workspace_on_success and self.state == "completed"
                ):
                    self._remove_workspace()
            except OSError as exc:
                with self._lock:
                    self.cleanup_error = str(exc)
            finally:
                self._cleanup_complete.set()

    @staticmethod
    def _terminate(process: subprocess.Popen[bytes]) -> None:
        if process.poll() is not None:
            return
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError):
                process.terminate()
            try:
                process.wait(timeout=2.0)
                return
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2.0)
                return
        try:
            os.killpg(process.pid, signal.SIGTERM)
            with suppress(subprocess.TimeoutExpired):
                process.wait(timeout=2.0)
        except ProcessLookupError:
            return
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        try:
            process.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    def _remove_workspace(self) -> None:
        if not self.workspace.exists():
            return
        workspace_stat = self.workspace.lstat()
        if not stat.S_ISDIR(workspace_stat.st_mode):
            raise OSError(f"Background job workspace is not a directory: {self.workspace}")
        shutil.rmtree(self.workspace)

    def _finish(
        self,
        state: str,
        *,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        if state not in JOB_STATES:
            raise ValueError(f"Unsupported background job state: {state}")
        with self._lock:
            if self.state != "running":
                return
            self.state = state
            self.result = result
            self.error = error
            self.finished_at = time.monotonic()


class BackgroundWorker:
    """Own cancellable subprocess jobs without touching Qt or FreeCAD."""

    def __init__(self, *, clock: Any = time.monotonic) -> None:
        self._clock = clock
        self._jobs: dict[str, BackgroundJob] = {}
        self._lock = threading.Lock()

    def start_python_job(
        self,
        *,
        executable: str,
        module: str,
        request: dict[str, Any],
        timeout_seconds: float,
        workspace: Path | None = None,
        environment: dict[str, str] | None = None,
        app: Any = None,
        retain_workspace_on_success: bool = False,
    ) -> BackgroundJob:
        del app
        job_id = uuid4().hex
        owned_workspace = workspace or Path(
            tempfile.mkdtemp(prefix=f"walter-job-{job_id}-")
        )
        owned_workspace.mkdir(parents=True, exist_ok=True)
        request_path = owned_workspace / "request.json"
        result_path = owned_workspace / "result.json"
        request_path.write_text(
            json.dumps(request, ensure_ascii=False),
            encoding="utf-8",
        )
        command = [
            executable,
            "-c",
            (
                "import sys; "
                f"sys.path.insert(0, {str(Path(__file__).resolve().parent.parent)!r}); "
                f"from {module} import child_main; "
                f"child_main({str(request_path)!r}, {str(result_path)!r})"
            ),
        ]
        job = BackgroundJob(
            command,
            job_id=job_id,
            workspace=owned_workspace,
            result_path=result_path,
            timeout_seconds=timeout_seconds,
            environment=sanitized_worker_environment(
                dict(environment or os.environ)
            ),
            retain_workspace_on_success=retain_workspace_on_success,
        )
        with self._lock:
            self._jobs[job_id] = job
        try:
            job.start()
        except Exception:
            shutil.rmtree(owned_workspace, ignore_errors=True)
            with self._lock:
                self._jobs.pop(job_id, None)
            raise
        return job

    def status(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
        return job.snapshot() if job is not None else None

    def cancel(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise KeyError(job_id)
        job.cancel()
        return job.snapshot()

    def cleanup_finished(self) -> None:
        with self._lock:
            for job_id, job in list(self._jobs.items()):
                if job._cleanup_complete.is_set():
                    self._jobs.pop(job_id)

    def release(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.pop(job_id, None)
        if job is None:
            return
        if job.state == "running":
            raise RuntimeError(f"Background job {job_id} is still running")
        job._remove_workspace()

    def cancel_all(self) -> None:
        with self._lock:
            jobs = list(self._jobs.values())
        for job in jobs:
            if not job.cancel():
                self.release(job.job_id)
