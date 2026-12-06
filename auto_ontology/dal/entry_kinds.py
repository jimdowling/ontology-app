# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""What the app made of the documents entries whose kinds say ``auto``, in
RonDB's ``document_entry_kinds``: written by the documents run that first
classifies an entry, read by every later run and by the app, so that an
entry is classified once. What an entry was classified as goes with the
entry: when the app adds or removes an entry at its path, and when a
documents run finds its path no entry whose kinds say ``auto``, so that an
entry made again at the path is classified again.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable

from sqlalchemy import select

from auto_ontology.dal import ops
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.dal.types import utcnow
from auto_ontology.documents.model import EntryKinds, document_id

_TABLE = s.document_entry_kinds


def classified() -> dict[str, EntryKinds]:
    """Every entry classified so far, by its path."""
    rows = store().query_read(select(*_TABLE.c))
    return {
        row["path"]: EntryKinds(
            tuple(row["kinds"]) if row["kinds"] is not None else None,
            row["reason"],
            row["classified_at"],
        )
        for row in rows
    }


def record(path: str, found: EntryKinds) -> EntryKinds:
    """Keep ``found`` as what the entry at ``path`` was classified as, at
    the time of the call; one recorded before stays. Returns what is
    kept."""
    ops.upsert(
        _TABLE,
        {
            "entry_id": document_id(path),
            "path": path,
            "kinds": list(found.kinds) if found.kinds is not None else None,
            "reason": found.reason,
            "classified_at": utcnow(),
        },
        key=["entry_id"],
    )
    return classified()[path]


def forget(paths: Iterable[str]) -> None:
    """Forget what the entries at ``paths`` were classified as."""
    for batch in ops.chunks(sorted({document_id(path) for path in paths})):
        store().query_write(_TABLE.delete().where(_TABLE.c.entry_id.in_(batch)))


def kept_for(paths: Collection[str]) -> dict[str, EntryKinds]:
    """What the entries at ``paths``, the ones whose kinds say ``auto``
    now, were classified as, by path, once what any other entry was
    classified as is forgotten. For the documents run, under the documents
    lease."""
    found = classified()
    forget(path for path in found if path not in paths)
    return {path: kinds for path, kinds in found.items() if path in paths}
