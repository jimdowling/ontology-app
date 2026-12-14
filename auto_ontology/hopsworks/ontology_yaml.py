# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The running app's changes to ``ontology.yaml``: its ``documents`` entries,
its ``sources`` and the name of its documents job.

A change is made as every writer of ``system.yaml`` makes one
(:func:`~auto_ontology.hopsworks.system_record.update_file`), under its own lock
file ``.ontology.yaml.lock`` beside it: the file as HopsFS holds it now,
read through the dataset API, since the app's mount keeps the size of a
file it read before (:mod:`~auto_ontology.hopsworks.current_files`);
changed; parsed as the app and the jobs parse it, so a change they would
refuse is never written; written to a temporary file and renamed over it
only while it is still the version read. The ontology build writes the file
from a template and edits it without the lock, so a write that meets its
edit fails instead of losing it. Comments in the file are lost on the
first write.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from auto_ontology.hopsworks import config as configuration
from auto_ontology.hopsworks.config import OntologyConfig, parse
from auto_ontology.hopsworks.current_files import text
from auto_ontology.hopsworks.system_record import KeptChanging, update_file

LOCK = ".ontology.yaml.lock"

__all__ = [
    "LOCK",
    "KeptChanging",
    "entry_document",
    "readded",
    "source_document",
    "source_schemas",
    "update",
    "with_source",
    "without_files",
    "without_source",
]


def update(
    change: Callable[[dict[str, Any]], None], path: Path | None = None
) -> OntologyConfig:
    """Apply ``change`` to ``ontology.yaml`` (``path``, by default the
    process's) and return the configuration written. Raises
    :class:`~auto_ontology.hopsworks.config.ConfigError` for a change the
    file's contract refuses, and :class:`KeptChanging` when the file kept
    changing or another writer held the lock; nothing is written then."""
    target = path or configuration.config_file()
    written: list[OntologyConfig] = []

    def checked(document: dict[str, Any]) -> None:
        change(document)
        written.append(parse(document))

    update_file(target, checked, lock=LOCK, read=text)
    if path is None:
        configuration.reread()
    return written[-1]


def entry_document(entry: configuration.DocumentsEntry) -> dict[str, Any]:
    """``entry`` as ``ontology.yaml`` writes it, without the keys at their
    defaults."""
    document: dict[str, Any] = {"path": entry.path, "kinds": list(entry.kinds)}
    if entry.include:
        document["include"] = list(entry.include)
    if entry.exclude:
        document["exclude"] = list(entry.exclude)
    if not entry.recursive:
        document["recursive"] = False
    if entry.language:
        document["language"] = entry.language
    if entry.scan:
        document["scan"] = True
    if entry.role_addresses:
        document["role_addresses"] = list(entry.role_addresses)
    if entry.removed:
        document["removed"] = list(entry.removed)
    if entry.added_by:
        document["added_by"] = entry.added_by
    return document


def source_document(entry: configuration.SourceEntry) -> dict[str, Any]:
    """``entry`` as ``ontology.yaml`` writes it, without the keys at their
    defaults."""
    if isinstance(entry, configuration.FeatureGroupsEntry):
        if entry.feature_groups is None:
            every: dict[str, Any] = {"feature_groups": "all"}
            if entry.exclude:
                every["exclude"] = list(entry.exclude)
            return every
        return {
            "feature_groups": [
                {"name": ref.name, "version": ref.version}
                for ref in entry.feature_groups
            ]
        }
    document: dict[str, Any] = {"data_source": entry.data_source}
    if entry.database:
        document["database"] = entry.database
    document["tables"] = "all" if entry.tables is None else list(entry.tables)
    if entry.exclude:
        document["exclude"] = list(entry.exclude)
    return document


def _schema(item: Any) -> str | None:
    """The catalog schema a ``sources`` item is filed under, as
    :func:`~auto_ontology.hopsworks.config.parse` files it; ``None`` for
    one that names neither a data source nor feature groups."""
    if not isinstance(item, dict):
        return None
    if "feature_groups" in item:
        return configuration.FEATURE_GROUPS_SCHEMA
    if "data_source" in item:
        return str(item["data_source"]).strip()
    return None


def source_schemas(document: dict[str, Any]) -> list[str]:
    """The catalog schemas ``document``'s ``sources`` are filed under, each
    once, in the file's order: a data source's name, and
    :data:`~auto_ontology.hopsworks.config.FEATURE_GROUPS_SCHEMA` for its
    ``feature_groups`` items together."""
    found = (_schema(item) for item in document.get("sources") or ())
    return list(dict.fromkeys(schema for schema in found if schema is not None))


def with_source(document: dict[str, Any], entry: configuration.SourceEntry) -> None:
    """Change ``document``, ``ontology.yaml``, so that ``entry`` is its
    source of ``entry``'s schema: in place of the items filed under that
    schema, where the first of them was, or after its other sources when it
    has none."""
    kept: list[Any] = []
    placed = False
    for item in document.get("sources") or ():
        if _schema(item) != entry.schema:
            kept.append(item)
        elif not placed:
            kept.append(source_document(entry))
            placed = True
    if not placed:
        kept.append(source_document(entry))
    document["sources"] = kept


def without_source(document: dict[str, Any], schema: str) -> None:
    """Change ``document``, ``ontology.yaml``, so that it has no source
    filed under ``schema``; every other source stays as it is."""
    document["sources"] = [
        item for item in document.get("sources") or () if _schema(item) != schema
    ]


def _path(entry: Any) -> str:
    return str((entry or {}).get("path", "")).strip().strip("/")


def without_files(
    document: dict[str, Any], paths: Iterable[str]
) -> tuple[set[str], dict[str, str]]:
    """Change ``document``, ``ontology.yaml``, so that none of its
    ``documents`` entries selects the files at ``paths``, as
    :func:`~auto_ontology.documents.sources.leaving` says: an entry of one
    of them goes, and every other entry that selects one leaves it out with
    a pattern that matches it alone, in its ``exclude`` and its
    ``removed``. Returns the paths of the entries that
    went, and, by path, why a file could not be left out, which leaves it
    as it was. Raises :class:`~auto_ontology.hopsworks.config.ConfigError`
    for entries the file's contract refuses."""
    from auto_ontology.documents.sources import leaving

    entries = configuration.documents_entries(document.get("documents"))
    dropped: set[str] = set()
    excluded: dict[str, list[str]] = {}
    refused: dict[str, str] = {}
    for path in paths:
        try:
            plan = leaving(path, entries)
        except ValueError as error:
            refused[path] = str(error)
            continue
        dropped.update(plan.dropped)
        for entry, pattern in plan.excluded.items():
            excluded.setdefault(entry, []).append(pattern)
    kept = []
    for entry in document.get("documents") or []:
        path = _path(entry)
        if path in dropped:
            continue
        if path in excluded:
            entry = {
                **entry,
                "exclude": [*(entry.get("exclude") or []), *excluded[path]],
                "removed": [*(entry.get("removed") or []), *excluded[path]],
            }
        kept.append(entry)
    if document.get("documents") is not None or kept:
        document["documents"] = kept
    return dropped, refused


def without_entries_at(document: dict[str, Any], paths: Iterable[str]) -> set[str]:
    """Change ``document``, ``ontology.yaml``, so that it has no
    ``documents`` entry of one of the files at ``paths`` itself, files that
    are being deleted: such an entry would list nothing from then on. Every
    other entry stays as it is, so a file put at one of the paths later is
    read as any file of its entry. Returns the paths of the entries that
    went."""
    gone = {path.strip().strip("/") for path in paths}
    dropped: set[str] = set()
    kept = []
    for entry in document.get("documents") or []:
        if _path(entry) in gone:
            dropped.add(_path(entry))
            continue
        kept.append(entry)
    if dropped:
        document["documents"] = kept
    return dropped


def readded(entry: Any, added: Iterable[configuration.DocumentsEntry]) -> Any:
    """``entry``, a ``documents`` entry as ``ontology.yaml`` holds it,
    without the patterns of its ``removed`` that leave out a file one of
    the ``added`` entries selects, which adding it again undoes
    (:func:`~auto_ontology.documents.sources.readds`): out of its
    ``exclude`` and its ``removed``. Every other ``exclude`` pattern
    stays."""
    from auto_ontology.documents.sources import readds

    if not isinstance(entry, dict) or not isinstance(entry.get("removed"), list):
        return entry
    added = tuple(added)
    undone = [
        pattern
        for pattern in entry["removed"]
        if isinstance(pattern, str) and readds(_path(entry), pattern, added)
    ]
    if not undone:
        return entry
    exclude = list(entry.get("exclude") or [])
    for pattern in undone:
        if pattern in exclude:
            exclude.remove(pattern)
    removed = [pattern for pattern in entry["removed"] if pattern not in undone]
    kept = {k: v for k, v in entry.items() if k not in ("exclude", "removed")}
    return {
        **kept,
        **({"exclude": exclude} if exclude else {}),
        **({"removed": removed} if removed else {}),
    }
