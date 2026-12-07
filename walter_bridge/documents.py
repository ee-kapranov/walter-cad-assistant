"""Controlled FreeCAD document lifecycle operations."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from walter_bridge.protocol import WalterRpcError

FCSTD_SUFFIX = ".fcstd"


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
    return {
        "file_path": str(output_path),
        "previous_file_path": previous_path,
        "overwrite": overwrite,
    }


def open_document(
    app: Any,
    params: dict[str, Any],
    state_revision: Any,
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
        app.setActiveDocument(existing.Name)
        return {
            "doc_name": existing.Name,
            "file_path": str(file_path),
            "already_open": True,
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
        "active_document": document.Name,
        "state_revision": state_revision(document),
    }


def activate_document(
    app: Any,
    params: dict[str, Any],
    state_revision: Any,
) -> dict[str, Any]:
    """Make an already open document active without reloading it."""
    doc_name = params.get("doc_name")
    if not isinstance(doc_name, str) or not doc_name.strip():
        raise WalterRpcError(
            "INVALID_REQUEST",
            "doc_name must be a non-empty string",
        )
    documents = app.listDocuments()
    if doc_name not in documents:
        raise WalterRpcError(
            "NO_ACTIVE_DOCUMENT",
            f"Document {doc_name!r} is not open",
            data={"doc_name": doc_name, "active_documents": sorted(documents)},
        )
    document = documents[doc_name]
    app.setActiveDocument(doc_name)
    return {
        "doc_name": document.Name,
        "file_path": str(getattr(document, "FileName", "") or ""),
        "active_document": document.Name,
        "state_revision": state_revision(document),
    }
