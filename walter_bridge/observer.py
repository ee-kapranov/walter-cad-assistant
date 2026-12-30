"""FreeCAD observers for document revisions and structured console diagnostics."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from walter_bridge.protocol import WalterRpcError


class RevisionObserver:
    """Track one monotonic revision per document, including human edits."""

    _MAX_HISTORY = 32

    def __init__(self) -> None:
        self._revisions: dict[str, int] = defaultdict(int)
        self._ignored_documents: set[str] = set()
        self._snapshots: dict[str, dict[int, dict[str, dict[str, Any]]]] = defaultdict(dict)
        self._dirty_by_revision: dict[str, dict[int, set[str]]] = defaultdict(dict)
        self._pending_dirty: dict[str, set[str]] = defaultdict(set)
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

    def note_document_reloaded(self, document: Any) -> int:
        """Advance revision and drop stale snapshots after promoting a PartialDoc."""
        doc_name = document.Name
        new_rev = self._revisions[doc_name] + 1
        self._revisions[doc_name] = new_rev
        self._snapshots.pop(doc_name, None)
        self._dirty_by_revision.pop(doc_name, None)
        return new_rev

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

    def record_snapshot(
        self,
        doc_name: str,
        revision: int,
        snapshot: dict[str, dict[str, Any]],
    ) -> None:
        """Store a bounded per-revision object snapshot for delta inspection."""
        history = self._snapshots[doc_name]
        history[revision] = snapshot
        while len(history) > self._MAX_HISTORY:
            oldest = min(history)
            if oldest == revision:
                break
            del history[oldest]
        dirty_history = self._dirty_by_revision.get(doc_name)
        if dirty_history:
            min_keep = min(history)
            for rev in [r for r in dirty_history if r < min_keep]:
                del dirty_history[rev]

    def get_snapshot(
        self,
        doc_name: str,
        revision: int,
    ) -> dict[str, dict[str, Any]] | None:
        """Return the stored snapshot for a document revision, if retained."""
        history = self._snapshots.get(doc_name)
        if history is None:
            return None
        return history.get(revision)

    def dirty_objects_since(
        self,
        doc_name: str,
        since_revision: int,
        current_revision: int,
    ) -> set[str]:
        """Return object names touched in revisions (since_revision, current_revision]."""
        dirty_history = self._dirty_by_revision.get(doc_name)
        if not dirty_history or current_revision <= since_revision:
            return set()
        names: set[str] = set()
        for rev in range(since_revision + 1, current_revision + 1):
            names.update(dirty_history.get(rev, ()))
        return names

    @contextmanager
    def managed_write(self, document: Any) -> Iterator[int]:
        """Suppress noisy object slots and publish one revision only on success."""
        if document.Name in self._ignored_documents:
            raise WalterRpcError(
                "INVALID_REQUEST",
                "Nested managed transactions are unsupported",
            )
        self._ignored_documents.add(document.Name)
        self._pending_dirty[document.Name] = set()
        committed = False
        try:
            yield self.revision(document)
            committed = True
        finally:
            self._ignored_documents.remove(document.Name)
            pending = self._pending_dirty.pop(document.Name, set())
            if committed:
                new_rev = self._revisions[document.Name] + 1
                self._revisions[document.Name] = new_rev
                if pending:
                    dirty_history = self._dirty_by_revision[document.Name]
                    dirty_history.setdefault(new_rev, set()).update(pending)
                    while len(dirty_history) > self._MAX_HISTORY:
                        oldest = min(dirty_history)
                        if oldest == new_rev:
                            break
                        del dirty_history[oldest]

    def _changed(self, obj: Any) -> None:
        document = getattr(obj, "Document", None)
        if document is None:
            return
        name = getattr(obj, "Name", None)
        if document.Name in self._ignored_documents:
            if isinstance(name, str) and name:
                self._pending_dirty[document.Name].add(name)
            return
        new_rev = self._revisions[document.Name] + 1
        self._revisions[document.Name] = new_rev
        if isinstance(name, str) and name:
            dirty_history = self._dirty_by_revision[document.Name]
            dirty_history.setdefault(new_rev, set()).add(name)
            while len(dirty_history) > self._MAX_HISTORY:
                oldest = min(dirty_history)
                if oldest == new_rev:
                    break
                del dirty_history[oldest]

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
