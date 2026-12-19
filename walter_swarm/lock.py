"""Cross-platform, process-safe single worker lease."""

from __future__ import annotations

import json
import os
import stat
import time
import uuid
from pathlib import Path
from typing import Any, BinaryIO

from .errors import LeaseError
from .permissions import restrict_private

DEFAULT_LEASE_TTL_SECONDS = 600.0


def process_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            process = kernel32.OpenProcess(0x00100000, False, pid)
            if not process:
                return False
            kernel32.CloseHandle(process)
            return True
        except (AttributeError, OSError):
            return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


class WorkerLease:
    """Exclusive create-on-disk lease with dead-PID and TTL recovery."""

    def __init__(
        self,
        path: str | Path,
        role: str,
        *,
        ttl_seconds: float = DEFAULT_LEASE_TTL_SECONDS,
        pid: int | None = None,
    ) -> None:
        self.path = Path(path)
        self.role = role
        self.ttl_seconds = ttl_seconds
        self.pid = pid if pid is not None else os.getpid()
        self.lease_id = uuid.uuid4().hex
        self.owned = False
        self._guard: BinaryIO | None = None
        self._guard_path = self.path.with_name(f".{self.path.name}.guard")

    def _try_lock_guard(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        restrict_private(self.path.parent, directory=True)
        descriptor = self._open_regular(
            self._guard_path,
            os.O_RDWR | os.O_CREAT,
        )
        if os.name != "nt":
            os.fchmod(descriptor, 0o600)
        guard = os.fdopen(descriptor, "a+b", buffering=0)
        try:
            if os.name == "nt":
                import msvcrt

                guard.seek(0)
                if guard.read(1) == b"":
                    guard.write(b"\0")
                    guard.flush()
                guard.seek(0)
                msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(guard.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, OSError):
            guard.close()
            return False
        self._guard = guard
        return True

    @staticmethod
    def _open_regular(path: Path, flags: int) -> int:
        if path.is_symlink():
            raise LeaseError(
                "Swarm lease entries must not be symbolic links",
                details={"path": str(path)},
            )
        nofollow = getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(path, flags | nofollow, 0o600)
            descriptor_stat = os.fstat(descriptor)
            path_stat = path.lstat()
        except OSError as exc:
            raise LeaseError(
                "Swarm lease entry could not be opened safely",
                details={"path": str(path)},
            ) from exc
        if (
            not stat.S_ISREG(descriptor_stat.st_mode)
            or (descriptor_stat.st_dev, descriptor_stat.st_ino)
            != (path_stat.st_dev, path_stat.st_ino)
        ):
            os.close(descriptor)
            raise LeaseError(
                "Swarm lease entry changed during secure open",
                details={"path": str(path)},
            )
        return descriptor

    def acquire(self) -> WorkerLease:
        if not self._try_lock_guard():
            current = self._load()
            raise LeaseError(
                "Another FreeCAD swarm worker owns the active lease",
                details=current,
            )
        now = time.time()
        payload = {
            "lease_id": self.lease_id,
            "role": self.role,
            "pid": self.pid,
            "created_at": now,
            "expires_at": now + self.ttl_seconds,
        }
        current = self._load()
        if current and not self._is_stale(current):
            self._unlock_guard()
            raise LeaseError(
                "Another legacy worker owns the active lease",
                details=current,
            )
        opened_regular = False
        descriptor: int | None = None
        try:
            descriptor = self._open_regular(
                self.path,
                os.O_WRONLY | os.O_CREAT,
            )
            opened_regular = True
            os.ftruncate(descriptor, 0)
            stream = os.fdopen(descriptor, "w", encoding="utf-8")
            descriptor = None
            with stream:
                json.dump(payload, stream, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            restrict_private(self.path)
            self.owned = True
            return self
        except BaseException:
            if descriptor is not None:
                os.close(descriptor)
            if opened_regular:
                self.path.unlink(missing_ok=True)
            self._unlock_guard()
            raise

    def _unlock_guard(self) -> None:
        if self._guard is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                self._guard.seek(0)
                msvcrt.locking(self._guard.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._guard.fileno(), fcntl.LOCK_UN)
        finally:
            self._guard.close()
            self._guard = None

    def _load(self) -> dict[str, Any] | None:
        if not os.path.lexists(self.path):
            return None
        descriptor = self._open_regular(self.path, os.O_RDONLY)
        try:
            with os.fdopen(descriptor, encoding="utf-8") as stream:
                value = json.load(stream)
        except (OSError, UnicodeError, json.JSONDecodeError):
            return None
        return value if isinstance(value, dict) else None

    def _is_stale(self, value: dict[str, Any]) -> bool:
        pid = value.get("pid")
        expires_at = value.get("expires_at")
        if isinstance(pid, int) and not process_alive(pid):
            return True
        return not isinstance(expires_at, (int, float)) or float(expires_at) <= time.time()

    def release(self) -> bool:
        if not self.owned:
            self._unlock_guard()
            return False
        try:
            current = self._load()
            if current and current.get("lease_id") != self.lease_id:
                raise LeaseError(
                    "Refusing to release a lease owned by another worker",
                    details=current,
                )
            self.path.unlink(missing_ok=True)
            return True
        finally:
            self.owned = False
            self._unlock_guard()

    def __enter__(self) -> WorkerLease:
        return self.acquire()

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.release()


def release_lease(path: str | Path, *, force: bool = False) -> bool:
    lease_path = Path(path)
    del force
    if lease_path.is_symlink():
        raise LeaseError("Swarm lease entries must not be symbolic links")
    probe = WorkerLease(lease_path, "lease-release")
    if not probe._try_lock_guard():
        raise LeaseError("Active worker lease cannot be released")
    try:
        if not lease_path.exists():
            return False
        lease_path.unlink()
        return True
    finally:
        probe._unlock_guard()
