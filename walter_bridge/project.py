"""Shared path and document-reference rules for project-local memory."""

from __future__ import annotations

from pathlib import Path, PurePosixPath

KNOWN_CAD_SUBFOLDERS = frozenset(
    {
        "00_master",
        "01_parts",
        "02_subassemblies",
        "03_assemblies",
        "04_drawings",
        "05_fem",
        "90_library_cots",
    }
)


class ProjectPathError(ValueError):
    """A project-local path violates the containment contract."""


def resolve_project_root(
    doc_path: str | Path,
    *,
    project_rooted: bool = False,
) -> Path:
    """Resolve the canonical project root containing `walter_docs/` (ADR-0038)."""
    path = Path(doc_path).expanduser()
    path = path.resolve() if path.is_absolute() else (Path.cwd() / path).resolve()
    start = path.parent if path.is_file() or path.suffix.casefold() == ".fcstd" else path
    home = Path.home().resolve()
    candidate = start
    while True:
        if candidate.name in KNOWN_CAD_SUBFOLDERS:
            return candidate.parent
        if (candidate / "walter_docs").is_dir() or any(
            (candidate / sub).is_dir() for sub in KNOWN_CAD_SUBFOLDERS
        ):
            return candidate
        if project_rooted and (candidate / ".git").exists():
            return candidate
        if candidate == home or candidate.parent == candidate:
            break
        candidate = candidate.parent
    return start


def normalize_document_ref(
    project_root: str | Path,
    document_path: str | Path | None = None,
    document_ref: str | None = None,
) -> str:
    """Return a validated POSIX project-relative document reference."""
    root = Path(project_root).expanduser().resolve()
    if document_ref is not None:
        if not isinstance(document_ref, str) or not document_ref:
            raise ProjectPathError("document_ref must be a non-empty string")
        if document_ref == "*":
            return "*"
        if "\\" in document_ref:
            raise ProjectPathError("document_ref must use POSIX separators")
        relative = PurePosixPath(document_ref)
        if relative.is_absolute() or any(
            part in {"", ".", ".."} for part in relative.parts
        ):
            raise ProjectPathError("document_ref must stay within the project root")
        return relative.as_posix()
    if document_path is None:
        return "*"
    if not isinstance(document_path, (str, Path)):
        raise ProjectPathError("document_path must identify a saved project document")
    if isinstance(document_path, str) and not document_path.strip():
        raise ProjectPathError("document_path must identify a saved project document")
    path = Path(document_path).expanduser()
    path = path.resolve() if path.is_absolute() else (Path.cwd() / path).resolve()
    try:
        relative_path = path.relative_to(root)
    except ValueError as exc:
        raise ProjectPathError(
            "document_path must identify a file inside the resolved project root"
        ) from exc
    if relative_path == Path(".") or ".." in relative_path.parts:
        raise ProjectPathError("document_path must identify a project document")
    return relative_path.as_posix()
