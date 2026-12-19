"""Cross-platform private file and directory permissions."""

from __future__ import annotations

import ctypes
import os
from pathlib import Path

from .errors import SwarmError

_WINDOWS_ERROR = getattr(ctypes, "WinError", OSError)


class PermissionError(SwarmError):
    code = "SWARM_PERMISSION_DENIED"


def _replace_windows_acl(path: Path, *, directory: bool) -> None:
    from ctypes import wintypes

    class SidAndAttributes(ctypes.Structure):
        _fields_ = [
            ("Sid", ctypes.c_void_p),
            ("Attributes", wintypes.DWORD),
        ]

    class TokenUser(ctypes.Structure):
        _fields_ = [("User", SidAndAttributes)]

    class Trustee(ctypes.Structure):
        _fields_ = [
            ("pMultipleTrustee", ctypes.c_void_p),
            ("MultipleTrusteeOperation", wintypes.LONG),
            ("TrusteeForm", wintypes.LONG),
            ("TrusteeType", wintypes.LONG),
            ("ptstrName", ctypes.c_void_p),
        ]

    class ExplicitAccess(ctypes.Structure):
        _fields_ = [
            ("grfAccessPermissions", wintypes.DWORD),
            ("grfAccessMode", wintypes.LONG),
            ("grfInheritance", wintypes.DWORD),
            ("Trustee", Trustee),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.SetEntriesInAclW.argtypes = [
        wintypes.ULONG,
        ctypes.POINTER(ExplicitAccess),
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.SetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    token = wintypes.HANDLE()
    process = kernel32.GetCurrentProcess()
    if not advapi32.OpenProcessToken(
        process,
        0x0008,
        ctypes.byref(token),
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    token_user_buffer = None
    new_acl = ctypes.c_void_p()
    try:
        size = wintypes.DWORD()
        advapi32.GetTokenInformation(
            token,
            1,
            None,
            0,
            ctypes.byref(size),
        )
        token_user_buffer = ctypes.create_string_buffer(size.value)
        returned = wintypes.DWORD()
        if not advapi32.GetTokenInformation(
            token,
            1,
            token_user_buffer,
            size,
            ctypes.byref(returned),
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        token_user = ctypes.cast(
            token_user_buffer,
            ctypes.POINTER(TokenUser),
        ).contents
        explicit = ExplicitAccess()
        explicit.grfAccessPermissions = 0x001F01FF
        explicit.grfAccessMode = 2
        explicit.grfInheritance = 0x00000003 if directory else 0
        explicit.Trustee.MultipleTrusteeOperation = 0
        explicit.Trustee.TrusteeForm = 0
        explicit.Trustee.TrusteeType = 1
        explicit.Trustee.ptstrName = token_user.User.Sid

        acl_error = advapi32.SetEntriesInAclW(
            1,
            ctypes.byref(explicit),
            None,
            ctypes.byref(new_acl),
        )
        if acl_error != 0:
            raise ctypes.WinError(acl_error)
        security_info = 0x00000004 | 0x80000000
        result = advapi32.SetNamedSecurityInfoW(
            str(path),
            1,
            security_info,
            None,
            None,
            new_acl,
            None,
        )
        if result != 0:
            raise ctypes.WinError(result)
    finally:
        if new_acl:
            kernel32.LocalFree(new_acl)
        kernel32.CloseHandle(token)


def restrict_private(
    path: str | Path,
    *,
    directory: bool = False,
    platform_name: str | None = None,
) -> None:
    """Apply owner-only POSIX mode or an owner-only Windows inheritance ACL."""
    target = Path(path)
    platform = platform_name or os.name
    if platform != "nt":
        target.chmod(0o700 if directory else 0o600)
        return
    try:
        _replace_windows_acl(target, directory=directory)
    except (AttributeError, OSError, _WINDOWS_ERROR) as exc:
        raise PermissionError(
            "Cannot apply a private Windows ACL",
            details={
                "path": str(target),
                "exception": str(exc),
            },
        ) from exc
