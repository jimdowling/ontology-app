# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The running app's changes to ``ontology.yaml``: its ``documents`` entries
and the name of its documents job.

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
    "update",
    "without_files",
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
