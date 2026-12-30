"""Controlled FreeCAD document lifecycle operations."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from knowledge.index import ensure_project_memory_scaffold
from walter_bridge.protocol import WalterRpcError

FCSTD_SUFFIX = ".fcstd"


def _fcstd_create_path(value: Any) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "file_path must be a non-empty string",
        )
    candidate = Path(value.strip()).expanduser()
    if candidate.suffix.casefold() != FCSTD_SUFFIX:
        candidate = Path(f"{candidate}.FCStd")
    file_path = candidate.resolve()
    if not file_path.parent.is_dir():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "file_path parent directory does not exist",
            data={"file_path": str(file_path)},
        )
    return file_path


def _document_name(params: dict[str, Any], file_path: Path) -> str:
    value = params.get("name")
    if value is None:
        return file_path.stem
    if not isinstance(value, str) or not value.strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "name must be a non-empty string when provided",
        )
    return value.strip()


def _fcstd_output_path(params: dict[str, Any]) -> tuple[Path, bool]:
    value = params.get("output_path")
    if not isinstance(value, str) or not value.strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "output_path must be a non-empty string",
        )
    output_path = Path(value).expanduser().resolve()
    if output_path.suffix.casefold() != FCSTD_SUFFIX:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "output_path must use the .FCStd suffix",
            data={"output_path": str(output_path)},
        )
    if not output_path.parent.is_dir():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "output_path parent directory does not exist",
            data={"output_path": str(output_path)},
        )
    overwrite = params.get("overwrite", False)
    if not isinstance(overwrite, bool):
        raise WalterRpcError("INVALID_REQUEST", "overwrite must be a boolean")
    if output_path.exists() and not overwrite:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "output_path already exists; set overwrite=true to replace it",
            data={"output_path": str(output_path)},
        )
    return output_path, overwrite


def _fcstd_input_path(app: Any, value: Any) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "file_path must be a non-empty string",
        )
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        active_document = app.ActiveDocument
        active_path = (
            Path(str(active_document.FileName)).expanduser()
            if active_document is not None and getattr(active_document, "FileName", "")
            else None
        )
        if active_path is not None:
            candidate = active_path.resolve().parent / candidate
    file_path = candidate.resolve()
    if file_path.suffix.casefold() != FCSTD_SUFFIX:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "file_path must use the .FCStd suffix",
            data={"file_path": str(file_path)},
        )
    if not file_path.is_file():
        raise WalterRpcError(
            "DOCUMENT_IO_FAILED",
            "FreeCAD document file does not exist or is not a regular file",
            data={"file_path": str(file_path)},
        )
    return file_path


def save_document_as(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    """Save the live FreeCAD document under a new path."""
    output_path, overwrite = _fcstd_output_path(params)
    previous_path = str(getattr(document, "FileName", "") or "")
    try:
        document.saveAs(str(output_path))
    except Exception as exc:
        raise WalterRpcError(
            "DOCUMENT_IO_FAILED",
            f"FreeCAD Save As failed: {exc}",
            data={
                "output_path": str(output_path),
                "previous_file_path": previous_path,
            },
        ) from exc
    saved_path = Path(str(getattr(document, "FileName", "") or "")).resolve()
    if saved_path != output_path or not output_path.is_file():
        raise WalterRpcError(
            "DOCUMENT_IO_FAILED",
            "FreeCAD did not persist the requested Save As path",
            data={
                "output_path": str(output_path),
                "reported_file_path": str(saved_path),
                "previous_file_path": previous_path,
            },
        )
    ensure_project_memory_scaffold(document.FileName)
    return {
        "file_path": str(output_path),
        "previous_file_path": previous_path,
        "overwrite": overwrite,
    }


def create_document(
    app: Any,
    params: dict[str, Any],
    state_revision: Any,
) -> dict[str, Any]:
    """Create, activate, and save a new native FreeCAD document."""
    use_file_dialog = params.get("use_file_dialog", False)
    if not isinstance(use_file_dialog, bool):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "use_file_dialog must be a boolean",
        )
    if use_file_dialog:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "The file dialog must be opened by the Qt dispatcher",
        )
    file_path = _fcstd_create_path(params.get("file_path"))
    document_name = _document_name(params, file_path)
    if document_name in app.listDocuments():
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Document {document_name!r} is already open",
            data={"document_name": document_name},
        )

    previous_document = app.ActiveDocument
    previous_name = previous_document.Name if previous_document is not None else None
    document = None
    transaction_open = False
    cleanup_error: Exception | None = None
    try:
        document = app.newDocument(document_name)
        if document is None:
            raise RuntimeError("newDocument returned no document")
        app.setActiveDocument(document.Name)
        document.openTransaction("WALTER: Create and save document")
        transaction_open = True
        document.recompute()
        document.saveAs(str(file_path))
        ensure_project_memory_scaffold(document.FileName)
        saved_path = Path(str(getattr(document, "FileName", "") or "")).resolve()
        if saved_path != file_path or not file_path.is_file():
            raise WalterRpcError(
                "DOCUMENT_IO_FAILED",
                "FreeCAD did not persist the requested document path",
                data={
                    "document_name": document.Name,
                    "file_path": str(file_path),
                    "reported_file_path": str(saved_path),
                },
            )
        document.commitTransaction()
        transaction_open = False
    except BaseException as exc:
        if document is not None and transaction_open:
            document.abortTransaction()
        if document is not None and hasattr(app, "closeDocument"):
            try:
                app.closeDocument(document.Name)
            except Exception as error:
                cleanup_error = error
        if previous_name is not None and previous_name in app.listDocuments():
            app.setActiveDocument(previous_name)
        if isinstance(exc, WalterRpcError):
            if cleanup_error is not None:
                exc.data["cleanup_error"] = str(cleanup_error)
            raise
        raise WalterRpcError(
            "DOCUMENT_IO_FAILED",
            f"FreeCAD could not create and save the document: {exc}",
            data={
                "document_name": document_name,
                "file_path": str(file_path),
                **(
                    {"cleanup_error": str(cleanup_error)}
                    if cleanup_error is not None
                    else {}
                ),
            },
        ) from exc

    return {
        "status": "created",
        "created": True,
        "document_name": document.Name,
        "doc_name": document.Name,
        "file_path": str(file_path),
        "active_document": document.Name,
        "state_revision": state_revision(document),
    }


def is_partial_document(document: Any) -> bool:
    """Return whether a FreeCAD document is partially loaded (PartialDoc)."""
    return bool(getattr(document, "Partial", False))


def _promote_partial_document(
    app: Any,
    document: Any,
    *,
    file_path: Path | None = None,
    revisions: Any = None,
) -> Any:
    """Promote an already-open FreeCAD PartialDoc to a full editable document in place."""
    target_path = file_path
    if target_path is None:
        raw_filename = getattr(document, "FileName", "")
        if raw_filename:
            target_path = Path(str(raw_filename)).expanduser().resolve()
    promoted: Any = None
    try:
        if target_path is not None:
            promoted = app.openDocument(str(target_path))
            if promoted is None:
                promoted = app.listDocuments().get(document.Name)
        if promoted is None or is_partial_document(promoted):
            candidate = promoted if promoted is not None else document
            restore = getattr(candidate, "restore", None)
            if callable(restore):
                restore()
                promoted = app.listDocuments().get(document.Name, candidate)
    except Exception as exc:
        raise WalterRpcError(
            "DOCUMENT_IO_FAILED",
            f"FreeCAD could not load partial document {document.Name!r}: {exc}",
            data={
                "doc_name": document.Name,
                "file_path": str(target_path) if target_path else "",
            },
        ) from exc
    if promoted is None or is_partial_document(promoted):
        raise WalterRpcError(
            "DOCUMENT_IO_FAILED",
            f"FreeCAD left document {document.Name!r} partially loaded",
            data={
                "doc_name": document.Name,
                "file_path": str(target_path) if target_path else "",
            },
        )
    app.setActiveDocument(promoted.Name)
    if revisions is not None and hasattr(revisions, "note_document_reloaded"):
        revisions.note_document_reloaded(promoted)
    return promoted


def open_document(
    app: Any,
    params: dict[str, Any],
    state_revision: Any,
    *,
    revisions: Any = None,
) -> dict[str, Any]:
    """Open an FCStd file and make it the active live document."""
    file_path = _fcstd_input_path(app, params.get("file_path"))
    existing = next(
        (
            document
            for document in app.listDocuments().values()
            if getattr(document, "FileName", "")
            and Path(str(document.FileName)).expanduser().resolve() == file_path
        ),
        None,
    )
    if existing is not None:
        if is_partial_document(existing):
            promoted = _promote_partial_document(
                app,
                existing,
                file_path=file_path,
                revisions=revisions,
            )
            return {
                "doc_name": promoted.Name,
                "file_path": str(file_path),
                "already_open": True,
                "promoted_from_partial": True,
                "is_partial": False,
                "active_document": promoted.Name,
                "state_revision": state_revision(promoted),
            }
        app.setActiveDocument(existing.Name)
        return {
            "doc_name": existing.Name,
            "file_path": str(file_path),
            "already_open": True,
            "promoted_from_partial": False,
            "is_partial": False,
            "active_document": existing.Name,
            "state_revision": state_revision(existing),
        }
    try:
        document = app.openDocument(str(file_path))
        if document is None:
            raise RuntimeError("openDocument returned no document")
        app.setActiveDocument(document.Name)
    except Exception as exc:
        raise WalterRpcError(
            "DOCUMENT_IO_FAILED",
            f"FreeCAD could not open the document: {exc}",
            data={"file_path": str(file_path)},
        ) from exc
    return {
        "doc_name": document.Name,
        "file_path": str(file_path),
        "already_open": False,
        "promoted_from_partial": False,
        "is_partial": is_partial_document(document),
        "active_document": document.Name,
        "state_revision": state_revision(document),
    }


def activate_document(
    app: Any,
    params: dict[str, Any],
    state_revision: Any,
    *,
    revisions: Any = None,
) -> dict[str, Any]:
    """Make an open document active; promote PartialDocs in place when load_partial is true."""
    doc_name = params.get("doc_name")
    if not isinstance(doc_name, str) or not doc_name.strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "doc_name must be a non-empty string",
        )
    load_partial = params.get("load_partial", True)
    if not isinstance(load_partial, bool):
        raise WalterRpcError(
            "INVALID_REQUEST",
            "load_partial must be a boolean",
        )
    documents = app.listDocuments()
    if doc_name not in documents:
        raise WalterRpcError(
            "NO_ACTIVE_DOCUMENT",
            f"Document {doc_name!r} is not open",
            data={"doc_name": doc_name, "active_documents": sorted(documents)},
        )
    document = documents[doc_name]
    promoted_from_partial = False
    if load_partial and is_partial_document(document):
        document = _promote_partial_document(app, document, revisions=revisions)
        promoted_from_partial = True
    else:
        app.setActiveDocument(document.Name)
    return {
        "doc_name": document.Name,
        "file_path": str(getattr(document, "FileName", "") or ""),
        "active_document": document.Name,
        "is_partial": is_partial_document(document),
        "promoted_from_partial": promoted_from_partial,
        "state_revision": state_revision(document),
    }
