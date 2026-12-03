"""FreeCAD observers for document revisions and structured console diagnostics."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from walter_bridge.protocol import WalterRpcError


class RevisionObserver:
    """Track one monotonic revision per document, including human edits."""

    def __init__(self) -> None:
        self._revisions: dict[str, int] = defaultdict(int)
        self._ignored_documents: set[str] = set()
        self._attached = False

    def attach(self, app: Any) -> None:
        if self._attached:
            return
        for document in app.listDocuments().values():
            self._revisions[document.Name] = self._revisions[document.Name]
        app.addDocumentObserver(self)
        self._attached = True

    def detach(self, app: Any) -> None:
        if not self._attached:
            return
        app.removeDocumentObserver(self)
        self._attached = False

    def revision(self, document: Any) -> int:
        return self._revisions[document.Name]

    def check(self, document: Any, expected_revision: Any) -> None:
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int):
            raise WalterRpcError(
                "INVALID_REQUEST",
                "Write calls require an integer expected_revision",
                data={"state_revision": self.revision(document)},
            )
        actual = self.revision(document)
        if expected_revision != actual:
            raise WalterRpcError(
                "REVISION_MISMATCH",
                "Document changed since it was last inspected",
                data={
                    "expected_revision": expected_revision,
                    "state_revision": actual,
                },
            )

    @contextmanager
    def managed_write(self, document: Any) -> Iterator[int]:
        """Suppress noisy object slots and publish one revision only on success."""
        if document.Name in self._ignored_documents:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "Nested managed transactions are unsupported",
            )
        self._ignored_documents.add(document.Name)
        committed = False
        try:
            yield self.revision(document)
            committed = True
        finally:
            self._ignored_documents.remove(document.Name)
            if committed:
                self._revisions[document.Name] += 1

    def _changed(self, obj: Any) -> None:
        document = getattr(obj, "Document", None)
        if document is not None and document.Name not in self._ignored_documents:
            self._revisions[document.Name] += 1

    def slotCreatedObject(self, obj: Any) -> None:
        self._changed(obj)

    def slotDeletedObject(self, obj: Any) -> None:
        self._changed(obj)

    def slotChangedObject(self, obj: Any, _property: str) -> None:
        self._changed(obj)

    def slotRecomputedObject(self, obj: Any) -> None:
        self._changed(obj)


class ConsoleObserver:
    """Collect FreeCAD console output without swallowing it."""

    def __init__(self) -> None:
        self.entries: list[dict[str, str]] = []

    def _record(self, level: str, message: str) -> None:
        self.entries.append({"level": level, "message": str(message)})

    def sendLog(self, message: str) -> None:
        self._record("log", message)

    def sendMessage(self, message: str) -> None:
        self._record("message", message)

    def sendWarning(self, message: str) -> None:
        self._record("warning", message)

    def sendError(self, message: str) -> None:
        self._record("error", message)


@contextmanager
def capture_console(app: Any) -> Iterator[ConsoleObserver]:
    """Attach and always detach a console observer."""
    observer = ConsoleObserver()
    add_observer = getattr(app.Console, "addObserver", None)
    remove_observer = getattr(app.Console, "removeObserver", None)
    if add_observer is None or remove_observer is None:
        observer.entries.append(
            {
                "level": "warning",
                "message": (
                    "FreeCAD's Python console does not expose observer registration; "
                    "kernel console capture is unavailable for this operation."
                ),
            }
        )
        yield observer
        return
    add_observer(observer)
    try:
        yield observer
    finally:
        remove_observer(observer)
