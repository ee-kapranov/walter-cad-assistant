"""Offline engineering knowledge indexing with SQLite FTS5."""

from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import stat
import tempfile
import threading
import time
from contextlib import suppress
from pathlib import Path
from typing import Any
from uuid import uuid4

from knowledge.anti_patterns import load_antipattern_catalog

MANUFACTURING_PROFILES_PATH = Path(__file__).with_name("manufacturing_profiles.json")
GOLDEN_RECIPES_PATH = Path(__file__).with_name("golden_recipes.json")
FDM_STL_SLICE_QA_PATH = Path(__file__).with_name("fdm_stl_slice_qa.md")
ANTI_PATTERN_PATH = Path(__file__).with_name("anti_patterns.json")
LESSONS_FILENAME = "lessons_learned.json"
PROCESSES = frozenset(
    {
        "fdm",
        "cnc",
        "sheetmetal",
        "sla",
        "mjf",
        "injection_molding",
        "finishing",
        "general",
    }
)
CATEGORIES = frozenset(
    {
        "clearance",
        "fasteners",
        "wall_thickness",
        "bend_rules",
        "surface",
        "materials",
        "tolerances_fits",
        "overhangs_bridging",
        "draft_molding",
        "coating_finishing",
    }
)
KNOWLEDGE_KINDS = frozenset(
    {
        "anti_pattern",
        "manufacturing_profile",
        "golden_recipe",
        "knowledge_card",
        "lesson",
        "reference_doc",
        "domain_profile",
        "project_memory",
        "verification_result",
        "project_handoff",
        "project_doc",
    }
)
BUNDLED_KNOWLEDGE_CARDS: tuple[tuple[str, str, str, Path], ...] = (
    ("fdm-stl-slice-qa", "fdm", "", FDM_STL_SLICE_QA_PATH),
)
PROFILE_FIELDS = frozenset(
    {
        "id",
        "process",
        "vendor_or_printer",
        "category",
        "title",
        "values",
        "notes",
        "version",
    }
)
GOLDEN_RECIPE_FIELDS = frozenset(
    {
        "id",
        "process",
        "category",
        "title",
        "when_to_use",
        "parameters",
        "workflow",
        "tools",
        "verification",
        "tags",
        "version",
    }
)
LESSON_FIELDS = frozenset(
    {"id", "title", "process", "material", "lesson", "tags", "version", "created_at"}
)
ANTI_PATTERN_VERSION = 1
LESSON_VERSION = 1
_MAX_TEXT_LENGTH = 8_000
_MAX_LESSONS_BYTES = 2 * 1024 * 1024
_MAX_SEARCH_RESULTS = 50
_TOKEN_PATTERN = re.compile(r"[^\W_]+(?:-[^\W_]+)*", flags=re.UNICODE)
_IDENTIFIER_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_LESSON_LOCK = threading.Lock()


class EngineeringKnowledgeError(ValueError):
    """Raised when local engineering knowledge is invalid or unavailable."""


def ensure_project_memory_scaffold(doc_path: str | Path) -> Path | None:
    """Ensure saved CAD projects have canonical decision and verification logs."""
    if isinstance(doc_path, str) and not doc_path.strip():
        return None
    if not isinstance(doc_path, (str, Path)):
        return None
    path = Path(doc_path).expanduser()
    if not str(path):
        return None
    from walter_bridge.project import resolve_project_root
    from walter_mcp.project_handoff import ProjectHandoffStore
    from walter_mcp.project_memory import ProjectMemoryStore
    from walter_mcp.verification_log import VerificationLogStore

    root = resolve_project_root(path)
    docs_dir = ProjectMemoryStore(root).ensure_scaffold()
    VerificationLogStore(root).ensure_scaffold()
    ProjectHandoffStore(root).ensure_scaffold()
    return docs_dir


def _require_string(
    entry: dict[str, Any],
    field: str,
    identifier: str,
    *,
    max_length: int = _MAX_TEXT_LENGTH,
) -> str:
    value = entry[field]
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value.strip()) > max_length
    ):
        raise EngineeringKnowledgeError(
            f"Knowledge entry {identifier!r} field {field!r} must be a "
            f"non-empty string of at most {max_length} characters"
        )
    return value.strip()


def _validate_numeric_values(value: Any, identifier: str, path: str = "values") -> None:
    if isinstance(value, bool):
        raise EngineeringKnowledgeError(
            f"Manufacturing profile {identifier!r} field {path!r} must be numeric"
        )
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            raise EngineeringKnowledgeError(
                f"Manufacturing profile {identifier!r} contains a non-finite value"
            )
        return
    if isinstance(value, dict) and value:
        for key, nested in value.items():
            if not isinstance(key, str) or not key:
                raise EngineeringKnowledgeError(
                    f"Manufacturing profile {identifier!r} has an invalid values key"
                )
            _validate_numeric_values(nested, identifier, f"{path}.{key}")
        return
    raise EngineeringKnowledgeError(
        f"Manufacturing profile {identifier!r} field {path!r} "
        "must contain only nested numeric values"
    )


def load_manufacturing_profiles(
    path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Load and strictly validate the deterministic manufacturing catalog."""
    catalog_path = Path(path) if path is not None else MANUFACTURING_PROFILES_PATH
    try:
        raw = json.loads(catalog_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise EngineeringKnowledgeError(
            f"Manufacturing profile catalog not found: {catalog_path}"
        ) from exc
    except json.JSONDecodeError as exc:
        raise EngineeringKnowledgeError(
            f"Invalid manufacturing profile JSON: {catalog_path}: {exc}"
        ) from exc
    if not isinstance(raw, list) or not raw:
        raise EngineeringKnowledgeError(
            "Manufacturing profile catalog must be a non-empty JSON array"
        )

    identifiers: set[str] = set()
    profiles: list[dict[str, Any]] = []
    for index, raw_entry in enumerate(raw):
        if not isinstance(raw_entry, dict):
            raise EngineeringKnowledgeError(
                f"Manufacturing profile entry {index} must be a JSON object"
            )
        fields = set(raw_entry)
        if fields != PROFILE_FIELDS:
            raise EngineeringKnowledgeError(
                f"Manufacturing profile entry {index} fields differ from schema; "
                f"missing={sorted(PROFILE_FIELDS - fields)}, "
                f"unexpected={sorted(fields - PROFILE_FIELDS)}"
            )
        identifier = raw_entry["id"]
        if not isinstance(identifier, str) or not _IDENTIFIER_PATTERN.fullmatch(identifier):
            raise EngineeringKnowledgeError(
                f"Manufacturing profile entry {index} has an invalid id"
            )
        if identifier in identifiers:
            raise EngineeringKnowledgeError(
                f"Duplicate manufacturing profile id: {identifier}"
            )
        identifiers.add(identifier)
        if raw_entry["process"] not in PROCESSES:
            raise EngineeringKnowledgeError(
                f"Manufacturing profile {identifier!r} has invalid process"
            )
        if raw_entry["category"] not in CATEGORIES:
            raise EngineeringKnowledgeError(
                f"Manufacturing profile {identifier!r} has invalid category"
            )
        if (
            isinstance(raw_entry["version"], bool)
            or not isinstance(raw_entry["version"], int)
            or raw_entry["version"] < 1
        ):
            raise EngineeringKnowledgeError(
                f"Manufacturing profile {identifier!r} version must be a positive integer"
            )
        for field in ("vendor_or_printer", "title", "notes"):
            _require_string(raw_entry, field, identifier)
        _validate_numeric_values(raw_entry["values"], identifier)
        profiles.append(raw_entry)
    return profiles


def _require_string_list(
    entry: dict[str, Any],
    field: str,
    identifier: str,
    *,
    max_items: int,
    max_length: int = _MAX_TEXT_LENGTH,
) -> list[str]:
    value = entry[field]
    if not isinstance(value, list) or not 1 <= len(value) <= max_items:
        raise EngineeringKnowledgeError(
            f"Golden recipe {identifier!r} field {field!r} must be a list "
            f"of 1 to {max_items} non-empty strings"
        )
    cleaned: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip() or len(item.strip()) > max_length:
            raise EngineeringKnowledgeError(
                f"Golden recipe {identifier!r} field {field!r} entries must be "
                f"non-empty strings of at most {max_length} characters"
            )
        cleaned.append(item.strip())
    return cleaned


def _validate_recipe_parameters(
    value: Any,
    identifier: str,
) -> dict[str, str | int | float | bool]:
    if not isinstance(value, dict) or not value:
        raise EngineeringKnowledgeError(
            f"Golden recipe {identifier!r} field 'parameters' must be a non-empty object"
        )
    validated: dict[str, str | int | float | bool] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not key.strip():
            raise EngineeringKnowledgeError(
                f"Golden recipe {identifier!r} has an invalid parameter key"
            )
        if isinstance(item, bool):
            validated[key] = item
        elif isinstance(item, (int, float)):
            if not math.isfinite(item):
                raise EngineeringKnowledgeError(
                    f"Golden recipe {identifier!r} parameter {key!r} must be finite"
                )
            validated[key] = item
        elif isinstance(item, str) and item.strip() and len(item.strip()) <= _MAX_TEXT_LENGTH:
            validated[key] = item.strip()
        else:
            raise EngineeringKnowledgeError(
                f"Golden recipe {identifier!r} parameter {key!r} must be a finite "
                "number, boolean, or non-empty string"
            )
    return validated


def load_golden_recipes(
    path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Load and strictly validate the deterministic golden recipes catalog."""
    catalog_path = Path(path) if path is not None else GOLDEN_RECIPES_PATH
    try:
        raw = json.loads(catalog_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise EngineeringKnowledgeError(
            f"Golden recipes catalog not found: {catalog_path}"
        ) from exc
    except json.JSONDecodeError as exc:
        raise EngineeringKnowledgeError(
            f"Invalid golden recipes JSON: {catalog_path}: {exc}"
        ) from exc
    if not isinstance(raw, list) or not raw:
        raise EngineeringKnowledgeError(
            "Golden recipes catalog must be a non-empty JSON array"
        )

    identifiers: set[str] = set()
    recipes: list[dict[str, Any]] = []
    for index, raw_entry in enumerate(raw):
        if not isinstance(raw_entry, dict):
            raise EngineeringKnowledgeError(
                f"Golden recipe entry {index} must be a JSON object"
            )
        fields = set(raw_entry)
        if fields != GOLDEN_RECIPE_FIELDS:
            raise EngineeringKnowledgeError(
                f"Golden recipe entry {index} fields differ from schema; "
                f"missing={sorted(GOLDEN_RECIPE_FIELDS - fields)}, "
                f"unexpected={sorted(fields - GOLDEN_RECIPE_FIELDS)}"
            )
        identifier = raw_entry["id"]
        if not isinstance(identifier, str) or not _IDENTIFIER_PATTERN.fullmatch(identifier):
            raise EngineeringKnowledgeError(
                f"Golden recipe entry {index} has an invalid id"
            )
        if identifier in identifiers:
            raise EngineeringKnowledgeError(
                f"Duplicate golden recipe id: {identifier}"
            )
        identifiers.add(identifier)
        if raw_entry["process"] not in PROCESSES:
            raise EngineeringKnowledgeError(
                f"Golden recipe {identifier!r} has invalid process"
            )
        if raw_entry["category"] not in CATEGORIES:
            raise EngineeringKnowledgeError(
                f"Golden recipe {identifier!r} has invalid category"
            )
        if (
            isinstance(raw_entry["version"], bool)
            or not isinstance(raw_entry["version"], int)
            or raw_entry["version"] < 1
        ):
            raise EngineeringKnowledgeError(
                f"Golden recipe {identifier!r} version must be a positive integer"
            )
        recipes.append(
            {
                "id": identifier,
                "process": raw_entry["process"],
                "category": raw_entry["category"],
                "title": _require_string(raw_entry, "title", identifier),
                "when_to_use": _require_string(raw_entry, "when_to_use", identifier),
                "parameters": _validate_recipe_parameters(
                    raw_entry["parameters"], identifier
                ),
                "workflow": _require_string_list(
                    raw_entry, "workflow", identifier, max_items=8
                ),
                "tools": _require_string_list(
                    raw_entry, "tools", identifier, max_items=8, max_length=120
                ),
                "verification": _require_string(raw_entry, "verification", identifier),
                "tags": _require_string_list(
                    raw_entry, "tags", identifier, max_items=16, max_length=80
                ),
                "version": raw_entry["version"],
            }
        )
    return recipes


def default_lessons_path() -> Path:
    """Return the path for the user-local lessons store."""
    configured_root = os.environ.get("XDG_CONFIG_HOME")
    config_root = (
        Path(configured_root).expanduser()
        if configured_root
        else Path("~/.config").expanduser()
    )
    return (config_root.resolve() / "walter-cad" / LESSONS_FILENAME).resolve()


def _validate_lesson(raw: Any, index: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise EngineeringKnowledgeError(f"Lesson entry {index} must be a JSON object")
    if set(raw) != LESSON_FIELDS:
        raise EngineeringKnowledgeError(
            f"Lesson entry {index} fields differ from schema; "
            f"missing={sorted(LESSON_FIELDS - set(raw))}, "
            f"unexpected={sorted(set(raw) - LESSON_FIELDS)}"
        )
    identifier = raw["id"]
    if not isinstance(identifier, str) or not identifier:
        raise EngineeringKnowledgeError(f"Lesson entry {index} has an invalid id")
    if raw["process"] not in PROCESSES:
        raise EngineeringKnowledgeError(f"Lesson {identifier!r} has invalid process")
    for field in ("id", "title", "material", "lesson", "created_at"):
        _require_string(raw, field, identifier)
    tags = raw["tags"]
    if (
        not isinstance(tags, list)
        or len(tags) > 16
        or any(not isinstance(tag, str) or not tag.strip() or len(tag) > 80 for tag in tags)
    ):
        raise EngineeringKnowledgeError(
            f"Lesson {identifier!r} tags must contain at most 16 non-empty strings"
        )
    if raw["version"] != LESSON_VERSION:
        raise EngineeringKnowledgeError(
            f"Lesson {identifier!r} has unsupported version {raw['version']!r}"
        )
    return {
        **raw,
        "title": raw["title"].strip(),
        "material": raw["material"].strip(),
        "lesson": raw["lesson"].strip(),
        "tags": [tag.strip() for tag in tags],
    }


class EngineeringKnowledgeIndex:
    """Validated in-memory SQLite FTS5 index over local engineering knowledge."""

    def __init__(
        self,
        *,
        anti_patterns_path: str | Path | None = None,
        manufacturing_profiles_path: str | Path | None = None,
        golden_recipes_path: str | Path | None = None,
        knowledge_cards: tuple[tuple[str, str, str, str | Path], ...] | None = None,
        lessons_path: str | Path | None = None,
        knowledge_docs_dir: str | Path | None = None,
        project_dir: str | Path | None = None,
        document_path: str | Path | None = None,
        scope: str = "global",
    ) -> None:
        if scope not in {"global", "project"}:
            raise EngineeringKnowledgeError("scope must be global or project")
        self.anti_patterns_path = (
            Path(anti_patterns_path) if anti_patterns_path else ANTI_PATTERN_PATH
        ).resolve()
        self.manufacturing_profiles_path = (
            Path(manufacturing_profiles_path)
            if manufacturing_profiles_path
            else MANUFACTURING_PROFILES_PATH
        ).resolve()
        self.golden_recipes_path = (
            Path(golden_recipes_path) if golden_recipes_path else GOLDEN_RECIPES_PATH
        ).resolve()
        self.knowledge_cards: tuple[tuple[str, str, str, Path], ...] = (
            tuple(
                (entry_id, process, category, Path(raw_path).resolve())
                for entry_id, process, category, raw_path in knowledge_cards
            )
            if knowledge_cards is not None
            else BUNDLED_KNOWLEDGE_CARDS
        )
        self.knowledge_docs_dir = (
            Path(knowledge_docs_dir)
            if knowledge_docs_dir
            else Path(__file__).resolve().parent
        ).resolve()
        self.lessons_path = (
            Path(lessons_path).resolve() if lessons_path else default_lessons_path()
        )
        if self.lessons_path.name != LESSONS_FILENAME:
            raise EngineeringKnowledgeError(
                f"Lessons path must end in {LESSONS_FILENAME!r}"
            )
        if document_path is not None:
            from walter_bridge.project import resolve_project_root

            self.project_root = resolve_project_root(document_path)
            if (
                project_dir is not None
                and self.project_root != Path(project_dir).expanduser().resolve()
            ):
                raise EngineeringKnowledgeError(
                    "project_dir does not match the root resolved from document_path"
                )
        elif project_dir is not None:
            self.project_root = Path(project_dir).expanduser().resolve()
        else:
            configured = Path(os.environ.get("WALTER_PROJECT_ROOT", Path.cwd()))
            self.project_root = configured.expanduser().resolve()
        self.scope = scope
        self._connection: sqlite3.Connection | None = None

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def __enter__(self) -> EngineeringKnowledgeIndex:
        return self

    def __exit__(self, *_args: Any) -> None:
        self.close()

    def refresh(self) -> None:
        """Rebuild the FTS5 index from all validated local sources."""
        self.close()
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        try:
            connection.execute(
                """
                CREATE VIRTUAL TABLE knowledge USING fts5(
                    title,
                    searchable,
                    kind UNINDEXED,
                    process UNINDEXED,
                    category UNINDEXED,
                    source_file UNINDEXED,
                    entry_id UNINDEXED,
                    document_ref UNINDEXED,
                    version UNINDEXED,
                    payload UNINDEXED,
                    tokenize='unicode61'
                )
                """
            )
            rows = [
                *self._anti_pattern_rows(),
                *self._manufacturing_profile_rows(),
                *self._golden_recipe_rows(),
                *self._knowledge_card_rows(),
                *self._lesson_rows(),
                *self._bundled_markdown_rows(),
            ]
            if self.scope == "project":
                rows.extend(
                    [
                        *self._project_memory_rows(),
                        *self._verification_result_rows(),
                        *self._project_handoff_rows(),
                        *self._project_document_rows(),
                    ]
                )
            connection.executemany(
                """
                INSERT INTO knowledge(
                    title, searchable, kind, process, category, source_file,
                    entry_id, document_ref, version, payload
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            connection.commit()
        except sqlite3.Error as exc:
            connection.close()
            if "fts5" in str(exc).casefold():
                raise EngineeringKnowledgeError(
                    "SQLite FTS5 is unavailable in this Python runtime"
                ) from exc
            raise EngineeringKnowledgeError(f"Cannot build knowledge index: {exc}") from exc
        except Exception:
            connection.close()
            raise
        self._connection = connection

    def search(
        self,
        query: str,
        process: str | None = None,
        category: str | None = None,
        limit: int = 5,
        document_ref: str | None = None,
        kind: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return BM25-ranked structured knowledge with exact provenance."""
        if not isinstance(query, str) or not query.strip():
            raise EngineeringKnowledgeError("query must be a non-empty string")
        if len(query) > _MAX_TEXT_LENGTH:
            raise EngineeringKnowledgeError("query exceeds the 8000-character limit")
        if process is not None and process not in PROCESSES:
            raise EngineeringKnowledgeError(
                f"process must be one of: {', '.join(sorted(PROCESSES))}"
            )
        if category is not None and category not in CATEGORIES:
            raise EngineeringKnowledgeError(
                f"category must be one of: {', '.join(sorted(CATEGORIES))}"
            )
        if kind is not None and kind not in KNOWLEDGE_KINDS:
            raise EngineeringKnowledgeError(
                f"kind must be one of: {', '.join(sorted(KNOWLEDGE_KINDS))}"
            )
        if document_ref is not None:
            from walter_bridge.project import normalize_document_ref

            try:
                document_ref = normalize_document_ref(
                    self.project_root,
                    document_ref=document_ref,
                )
            except ValueError as exc:
                raise EngineeringKnowledgeError(str(exc)) from exc
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise EngineeringKnowledgeError(
                f"limit must be an integer from 1 to {_MAX_SEARCH_RESULTS}"
            )
        tokens = list(dict.fromkeys(_TOKEN_PATTERN.findall(query.casefold())))
        if not tokens:
            raise EngineeringKnowledgeError("query must contain searchable text")
        expression = " OR ".join(f'"{token.replace(chr(34), chr(34) * 2)}"' for token in tokens)
        self.refresh()
        assert self._connection is not None
        clauses = ["knowledge MATCH ?"]
        parameters: list[Any] = [expression]
        if process is not None:
            clauses.append("process = ?")
            parameters.append(process)
        if category is not None:
            clauses.append("category = ?")
            parameters.append(category)
        if kind is not None:
            clauses.append("kind = ?")
            parameters.append(kind)
        if document_ref is not None:
            clauses.append("document_ref = ?")
            parameters.append(document_ref)
        parameters.append(limit)
        try:
            rows = self._connection.execute(
                f"""
                SELECT source_file, entry_id, document_ref, version, kind, payload,
                       CASE
                           WHEN kind = 'project_memory' THEN 0
                           WHEN kind = 'verification_result' THEN 1
                           WHEN kind = 'project_handoff' THEN 2
                           WHEN kind IN ('reference_doc', 'domain_profile') THEN 4
                           ELSE 3
                       END AS priority,
                       bm25(knowledge) AS score
                FROM knowledge
                WHERE {' AND '.join(clauses)}
                ORDER BY priority ASC, score ASC, entry_id ASC
                LIMIT ?
                """,
                parameters,
            ).fetchall()
        except sqlite3.Error as exc:
            raise EngineeringKnowledgeError(f"Knowledge search failed: {exc}") from exc
        return [
            {
                "source_file": row["source_file"],
                "entry_id": row["entry_id"],
                "document_ref": row["document_ref"] or None,
                "version": int(row["version"]),
                "kind": row["kind"],
                "data": json.loads(row["payload"]),
                "score": float(row["score"]),
            }
            for row in rows
        ]

    def record_lesson(
        self,
        title: str,
        process: str,
        material: str,
        lesson: str,
        tags: list[str] | None = None,
        *,
        document_path: str | Path | None = None,
        document_ref: str | None = None,
    ) -> dict[str, Any]:
        """Atomically persist one validated lesson and refresh the index."""
        raw = {
            "id": str(uuid4()),
            "title": title,
            "process": process,
            "material": material,
            "lesson": lesson,
            "tags": [] if tags is None else tags,
            "version": LESSON_VERSION,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        entry = _validate_lesson(raw, 0)
        if self.scope == "project":
            from walter_mcp.project_memory import ProjectMemoryStore

            content = "\n".join(
                (
                    f"**{entry['title']}**",
                    f"Process: {entry['process']}",
                    f"Material: {entry['material']}",
                    entry["lesson"],
                    (
                        f"Tags: {', '.join(entry['tags'])}"
                        if entry["tags"]
                        else "Tags: none"
                    ),
                )
            )
            recorded = ProjectMemoryStore(self.project_root).append(
                "decision",
                content,
                document_path=document_path,
                document_ref=document_ref,
            )
            self.refresh()
            return {
                **recorded,
                "version": 1,
                "kind": "project_memory",
                "data": {
                    **recorded,
                    "title": entry["title"],
                    "process": entry["process"],
                    "material": entry["material"],
                    "lesson": entry["lesson"],
                    "tags": entry["tags"],
                },
            }
        with _LESSON_LOCK:
            lessons = self._load_lessons()
            lessons.append(entry)
            self._write_lessons_atomic(lessons)
        self.refresh()
        return {
            "status": "recorded",
            "source_file": str(self.lessons_path),
            "entry_id": entry["id"],
            "version": entry["version"],
            "kind": "lesson",
            "data": entry,
        }

    def _anti_pattern_rows(self) -> list[tuple[Any, ...]]:
        profiles = load_antipattern_catalog(self.anti_patterns_path)
        return [
            self._row(
                kind="anti_pattern",
                process=entry["process"],
                category="",
                source_file=self._bundled_source_name(self.anti_patterns_path),
                entry_id=entry["id"],
                version=ANTI_PATTERN_VERSION,
                title=entry["id"].replace("-", " "),
                data=entry,
            )
            for entry in profiles
        ]

    def _manufacturing_profile_rows(self) -> list[tuple[Any, ...]]:
        profiles = load_manufacturing_profiles(self.manufacturing_profiles_path)
        return [
            self._row(
                kind="manufacturing_profile",
                process=entry["process"],
                category=entry["category"],
                source_file=self._bundled_source_name(
                    self.manufacturing_profiles_path
                ),
                entry_id=entry["id"],
                version=entry["version"],
                title=entry["title"],
                data=entry,
            )
            for entry in profiles
        ]

    def _golden_recipe_rows(self) -> list[tuple[Any, ...]]:
        recipes = load_golden_recipes(self.golden_recipes_path)
        source_file = self._bundled_source_name(self.golden_recipes_path)
        return [
            self._row(
                kind="golden_recipe",
                process=entry["process"],
                category=entry["category"],
                source_file=source_file,
                entry_id=entry["id"],
                version=entry["version"],
                title=entry["title"],
                data=entry,
            )
            for entry in recipes
        ]

    def _knowledge_card_rows(self) -> list[tuple[Any, ...]]:
        rows: list[tuple[Any, ...]] = []
        for entry_id, process, category, raw_path in self.knowledge_cards:
            path = Path(raw_path)
            if path.is_symlink() or not path.is_file():
                raise EngineeringKnowledgeError(
                    f"Knowledge card must be a regular non-symlink file: {path}"
                )
            if path.stat().st_size > _MAX_LESSONS_BYTES:
                raise EngineeringKnowledgeError(
                    f"Knowledge card exceeds the 2 MiB safety limit: {path}"
                )
            try:
                content = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                raise EngineeringKnowledgeError(
                    f"Cannot read knowledge card {path}: {exc}"
                ) from exc
            title = entry_id.replace("-", " ")
            for line in content.splitlines():
                if line.startswith("# "):
                    heading = line[2:].strip()
                    if heading:
                        title = heading
                    break
            source_file = self._bundled_source_name(path)
            data = {
                "id": entry_id,
                "title": title,
                "process": process,
                "source_file": source_file,
                "content": content,
            }
            rows.append(
                self._row(
                    kind="knowledge_card",
                    process=process,
                    category=category,
                    source_file=source_file,
                    entry_id=entry_id,
                    version=1,
                    title=title,
                    data=data,
                )
            )
        return rows

    @staticmethod
    def _infer_markdown_process(filename: str) -> str:
        lower = filename.casefold()
        for prefix, process in (
            ("fdm_", "fdm"),
            ("cnc_", "cnc"),
            ("sheetmetal_", "sheetmetal"),
            ("sla_", "sla"),
            ("mjf_", "mjf"),
            ("dfm_finishing_", "finishing"),
        ):
            if lower.startswith(prefix):
                return process
        return "general"

    def _bundled_markdown_rows(self) -> list[tuple[Any, ...]]:
        rows: list[tuple[Any, ...]] = []
        knowledge_card_paths = {
            path.resolve() for _, _, _, path in self.knowledge_cards
        }
        sources = (
            (self.knowledge_docs_dir, "reference_doc", ""),
            (self.knowledge_docs_dir / "domains", "domain_profile", "domains/"),
        )
        for directory, kind, entry_prefix in sources:
            if not directory.exists():
                continue
            if directory.is_symlink() or not directory.is_dir():
                raise EngineeringKnowledgeError(
                    f"Knowledge markdown directory is invalid: {directory}"
                )
            for path in sorted(directory.glob("*.md")):
                if path.resolve() in knowledge_card_paths:
                    continue
                if path.is_symlink() or not path.is_file():
                    raise EngineeringKnowledgeError(
                        f"Knowledge document must be a regular non-symlink file: {path}"
                    )
                if path.stat().st_size > _MAX_LESSONS_BYTES:
                    raise EngineeringKnowledgeError(
                        f"Knowledge document exceeds the 2 MiB safety limit: {path}"
                    )
                try:
                    content = path.read_text(encoding="utf-8")
                except (OSError, UnicodeError) as exc:
                    raise EngineeringKnowledgeError(
                        f"Cannot read knowledge document {path}: {exc}"
                    ) from exc
                title = path.stem.replace("_", " ").replace("-", " ")
                for line in content.splitlines():
                    stripped = line.strip()
                    if stripped.startswith("# "):
                        heading = stripped[2:].strip()
                        if heading:
                            title = heading
                        break
                source_file = self._bundled_source_name(path)
                data = {
                    "title": title,
                    "path": source_file,
                    "content": content,
                }
                rows.append(
                    self._row(
                        kind=kind,
                        process=self._infer_markdown_process(path.name),
                        category="",
                        source_file=source_file,
                        entry_id=f"{entry_prefix}{path.stem}",
                        version=1,
                        title=title,
                        data=data,
                    )
                )
        return rows

    def _lesson_rows(self) -> list[tuple[Any, ...]]:
        return [
            self._row(
                kind="lesson",
                process=entry["process"],
                category="",
                source_file=str(self.lessons_path),
                entry_id=entry["id"],
                version=entry["version"],
                title=entry["title"],
                data=entry,
            )
            for entry in self._load_lessons()
        ]

    def _project_memory_rows(self) -> list[tuple[Any, ...]]:
        from walter_mcp.project_memory import ProjectMemoryStore

        store = ProjectMemoryStore(self.project_root)
        memory = store.read()
        return [
            self._row(
                kind="project_memory",
                process="",
                category=entry["category"],
                source_file=memory["path"],
                entry_id=entry["id"],
                document_ref=entry["document_ref"],
                version=2,
                title=f"{entry['category']} {entry['document_ref']} {entry.get('part_ref', '*')}",
                data=entry,
            )
            for entry in memory["entries"]
        ]

    def _verification_result_rows(self) -> list[tuple[Any, ...]]:
        from walter_mcp.verification_log import VerificationLogStore

        store = VerificationLogStore(self.project_root)
        verification = store.read()
        return [
            self._row(
                kind="verification_result",
                process="",
                category=entry["check_type"],
                source_file=verification["path"],
                entry_id=entry["id"],
                document_ref=entry["document_ref"],
                version=1,
                title=(
                    f"{entry['check_type']} {entry['status']} "
                    f"{entry['document_ref']} {entry['part_ref']}"
                ),
                data=entry,
            )
            for entry in verification["entries"]
        ]

    def _project_handoff_rows(self) -> list[tuple[Any, ...]]:
        from walter_mcp.project_handoff import ProjectHandoffStore

        store = ProjectHandoffStore(self.project_root)
        handoff = store.read()
        current = handoff["current"]
        if current is None:
            return []
        return [
            self._row(
                kind="project_handoff",
                process="",
                category="handoff",
                source_file=handoff["path"],
                entry_id=current["id"],
                document_ref=current["document_ref"],
                version=1,
                title=f"handoff {current['document_ref']} {current['goal'][:80]}",
                data=current,
            )
        ]

    def _project_document_rows(self) -> list[tuple[Any, ...]]:
        directory = self.project_root / "walter_docs"
        if not directory.exists():
            return []
        if directory.is_symlink() or not directory.is_dir():
            raise EngineeringKnowledgeError(
                f"Project document directory is invalid: {directory}"
            )
        rows = []
        for path in sorted(directory.glob("*.md")):
            if path.name in {"MEMORY.md", "DECISIONS.md", "VERIFICATION.md", "HANDOFF.md"}:
                continue
            if path.is_symlink() or not path.is_file():
                raise EngineeringKnowledgeError(
                    f"Project document must be a regular non-symlink file: {path}"
                )
            if path.stat().st_size > _MAX_LESSONS_BYTES:
                raise EngineeringKnowledgeError(
                    f"Project document exceeds the 2 MiB safety limit: {path}"
                )
            try:
                content = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                raise EngineeringKnowledgeError(
                    f"Cannot read project document {path}: {exc}"
                ) from exc
            data = {
                "content": content,
                "document_ref": "*",
                "source_file": str(path),
            }
            rows.append(
                self._row(
                    kind="project_doc",
                    process="",
                    category="",
                    source_file=str(path),
                    entry_id=path.name,
                    document_ref="*",
                    version=1,
                    title=path.stem.replace("-", " "),
                    data=data,
                )
            )
        return rows

    @staticmethod
    def _row(
        *,
        kind: str,
        process: str,
        category: str,
        source_file: str,
        entry_id: str,
        document_ref: str = "",
        version: int,
        title: str,
        data: dict[str, Any],
    ) -> tuple[Any, ...]:
        serialized = json.dumps(data, ensure_ascii=False, sort_keys=True)
        searchable = " ".join((title, serialized))
        return (
            title,
            searchable,
            kind,
            process,
            category,
            source_file,
            entry_id,
            document_ref,
            version,
            serialized,
        )

    @staticmethod
    def _bundled_source_name(path: Path) -> str:
        knowledge_root = Path(__file__).resolve().parent
        try:
            return str(path.relative_to(knowledge_root.parent))
        except ValueError:
            return str(path)

    def _load_lessons(self) -> list[dict[str, Any]]:
        self._validate_lessons_paths(create_parent=False)
        if not self.lessons_path.exists():
            return []
        try:
            raw_bytes = self.lessons_path.read_bytes()
        except OSError as exc:
            raise EngineeringKnowledgeError(
                f"Cannot read lessons store {self.lessons_path}: {exc}"
            ) from exc
        if len(raw_bytes) > _MAX_LESSONS_BYTES:
            raise EngineeringKnowledgeError("Lessons store exceeds the 2 MiB safety limit")
        try:
            raw = json.loads(raw_bytes)
        except json.JSONDecodeError as exc:
            raise EngineeringKnowledgeError(
                f"Invalid lessons JSON: {self.lessons_path}: {exc}"
            ) from exc
        if not isinstance(raw, list):
            raise EngineeringKnowledgeError("Lessons store must be a JSON array")
        return [_validate_lesson(entry, index) for index, entry in enumerate(raw)]

    def _write_lessons_atomic(self, lessons: list[dict[str, Any]]) -> None:
        self._validate_lessons_paths(create_parent=True)
        encoded = (
            json.dumps(lessons, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        ).encode("utf-8")
        if len(encoded) > _MAX_LESSONS_BYTES:
            raise EngineeringKnowledgeError("Lessons store would exceed the 2 MiB limit")
        descriptor = -1
        temporary_path: Path | None = None
        try:
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=".lessons_learned.",
                suffix=".tmp",
                dir=self.lessons_path.parent,
            )
            temporary_path = Path(temporary_name)
            if os.name != "nt":
                os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "wb") as stream:
                descriptor = -1
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_path, self.lessons_path)
            temporary_path = None
            os.chmod(self.lessons_path, 0o600)
        except OSError as exc:
            raise EngineeringKnowledgeError(
                f"Cannot atomically update lessons store {self.lessons_path}: {exc}"
            ) from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            if temporary_path is not None:
                with suppress(FileNotFoundError):
                    temporary_path.unlink()

    def _validate_lessons_paths(self, *, create_parent: bool) -> None:
        parent = self.lessons_path.parent
        if parent.is_symlink():
            raise EngineeringKnowledgeError(
                f"Lessons directory must not be a symlink: {parent}"
            )
        if create_parent:
            try:
                parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            except OSError as exc:
                raise EngineeringKnowledgeError(
                    f"Cannot create lessons directory {parent}: {exc}"
                ) from exc
            if os.name != "nt":
                os.chmod(parent, 0o700)
        if parent.exists() and not parent.is_dir():
            raise EngineeringKnowledgeError(
                f"Lessons directory is not a directory: {parent}"
            )
        if self.lessons_path.is_symlink():
            raise EngineeringKnowledgeError(
                f"Lessons store must not be a symlink: {self.lessons_path}"
            )
        if self.lessons_path.exists() and not stat.S_ISREG(
            self.lessons_path.stat().st_mode
        ):
            raise EngineeringKnowledgeError(
                f"Lessons store is not a regular file: {self.lessons_path}"
            )


def search_engineering_knowledge(
    query: str,
    process: str | None = None,
    category: str | None = None,
    limit: int = 5,
    project_dir: str | Path | None = None,
    document_path: str | Path | None = None,
    document_ref: str | None = None,
    scope: str = "global",
    kind: str | None = None,
) -> list[dict[str, Any]]:
    """Search global knowledge and, when requested, one project's visible memory."""
    with EngineeringKnowledgeIndex(
        project_dir=project_dir,
        document_path=document_path,
        scope=scope,
    ) as index:
        return index.search(
            query,
            process=process,
            category=category,
            limit=limit,
            document_ref=document_ref,
            kind=kind,
        )


def record_engineering_lesson(
    title: str,
    process: str,
    material: str,
    lesson: str,
    tags: list[str] | None = None,
    *,
    project_dir: str | Path | None = None,
    document_path: str | Path | None = None,
    document_ref: str | None = None,
    scope: str = "global",
) -> dict[str, Any]:
    """Persist a validated lesson in global or project engineering memory."""
    with EngineeringKnowledgeIndex(
        project_dir=project_dir,
        document_path=document_path,
        scope=scope,
    ) as index:
        return index.record_lesson(
            title,
            process,
            material,
            lesson,
            tags,
            document_path=document_path,
            document_ref=document_ref,
        )
