# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""A member's Cypher statement, run read-only on the ontology graph
(HWORKS-3744).

The system's owner reads the generation the app serves, on the reader
threads of the app's :class:`~auto_ontology.store.serving.GraphService`;
every other member reads the project's copy of the newest generation that
has one, which leaves out what an Observer may not see
(:mod:`auto_ontology.store.allowlist`). Both are opened read-only, so relate
refuses a statement that writes. Earlier generations and the vectors store
are not offered.

relate 1.5.0 materialises every row of a statement before the first is
fetched, and a statement wrapped as ``CALL () { ... } RETURN * LIMIT n`` too,
inside the subquery. So a statement runs with ``LIMIT <limit + 1>`` appended
when relate takes that, which stops the work at the rows asked for when the
plan streams, and as written when it does not (a statement with its own
``LIMIT``, a procedure call without ``YIELD``); a time limit bounds it either
way.
"""

from __future__ import annotations

import json
import math
import re
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, time as clock_time
from pathlib import Path
from typing import Any

import relate

from auto_ontology.graph import reader
from auto_ontology.store.serving import Snapshot

GRAPH = "graph"
COPY = "copy"
TIMEOUT_SECONDS = 10.0
DEFAULT_LIMIT = 200
MAX_LIMIT = 1000
#: A cell's compact JSON is cut to this many characters, and the rows of an
#: answer to about this many in all.
CELL_CHARACTERS = 4096
ANSWER_CHARACTERS = 2 * 1024 * 1024
#: Each reader holds the whole copy in memory: one, and statements queue.
COPY_READERS = 1

#: ``LOAD CSV`` reads outside the store, which relate allows from a
#: directory ``RELATE_LOAD_CSV_DIR`` names; ``db.createLabel`` answers on a
#: read-only open.
_REFUSED = re.compile(r"\bload\s+csv\b|\bdb\s*\.\s*create", re.IGNORECASE)
_TIMED_OUT = "StatementTimeout"


#: Statements a pod runs at once; one on the graph store, so that a long one
#: leaves a reader of the served generation to the app's other requests.
SLOTS = 2
GRAPH_SLOTS = 1
_slots = threading.BoundedSemaphore(SLOTS)
_graph_slots = threading.BoundedSemaphore(GRAPH_SLOTS)


class Refused(ValueError):
    """The statement is not run here."""


class TimedOut(Exception):
    """The statement ran past :data:`TIMEOUT_SECONDS` and was stopped."""


class Busy(Exception):
    """As many statements as the pod runs at once are running."""


@contextmanager
def slot(store: str) -> Iterator[None]:
    """Hold one of the pod's slots for a statement on ``store`` for the
    block. Raises :class:`Busy` at once when none is free."""
    held = [_slots] if store == COPY else [_slots, _graph_slots]
    taken = []
    try:
        for semaphore in held:
            if not semaphore.acquire(blocking=False):
                raise Busy(
                    f"{SLOTS} Cypher statements run at once, {GRAPH_SLOTS} on the "
                    "graph store: try again when one has finished"
                )
            taken.append(semaphore)
        yield
    finally:
        for semaphore in taken:
            semaphore.release()


@dataclass(frozen=True)
class Answer:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool
    ms: int


def check(statement: str) -> str:
    """The statement as it is run: without a trailing ``;``. Raises
    :class:`Refused` for ``LOAD CSV`` and a ``db.create...`` procedure."""
    if _REFUSED.search(statement):
        raise Refused(
            "LOAD CSV and the db.create procedures are not run here: the "
            "Cypher tab only reads the ontology graph"
        )
    return statement.strip().rstrip(";").rstrip()


def _execute(
    db: relate.Connection, statement: str, parameters: dict[str, Any], limit: int
) -> relate.Cursor:
    try:
        return db.execute(f"{statement}\nLIMIT {limit + 1}", parameters)
    except relate.ProgrammingError as error:
        if error.stage != "compile":
            raise
    return db.execute(statement, parameters)


def run(
    db: relate.Connection,
    statement: str,
    parameters: dict[str, Any] | None,
    limit: int,
) -> Answer:
    """Run the checked ``statement`` on the read-only connection ``db``, on
    its own thread, with :data:`TIMEOUT_SECONDS`, and return at most
    ``limit`` rows with each value as JSON (:func:`value`).

    Raises :class:`TimedOut`, and ``relate.Error`` for a statement relate
    refuses or fails. The connection's own time limit is restored."""
    previous = db.statement_timeout
    db.statement_timeout = TIMEOUT_SECONDS
    started = time.monotonic()
    try:
        cursor = _execute(db, statement, parameters or {}, limit)
        records = cursor.fetchmany(limit + 1)
    except relate.OperationalError as error:
        if error.kind == _TIMED_OUT:
            raise TimedOut(str(error)) from error
        raise
    finally:
        db.statement_timeout = previous
    ms = round((time.monotonic() - started) * 1000)
    columns = list(cursor.columns)
    rows: list[list[Any]] = []
    size = 0
    truncated = len(records) > limit
    for record in records[:limit]:
        row = []
        for column in columns:
            cell, cut = _cut(value(record[column]))
            truncated |= cut
            row.append(cell)
            size += len(json.dumps(cell, ensure_ascii=False))
        if size > ANSWER_CHARACTERS:
            truncated = True
            break
        rows.append(row)
    return Answer(columns, rows, truncated, ms)


def value(found: Any) -> Any:
    """A value of a row as JSON: a node as its ``labels`` and
    ``properties``, a relationship as its ``type`` and ``properties``, a
    path as its ``nodes`` and ``relationships``, a temporal value in ISO
    8601, anything else JSON cannot hold as its text."""
    if found is None or isinstance(found, (bool, int, str)):
        return found
    if isinstance(found, float):
        return found if math.isfinite(found) else str(found)
    if isinstance(found, relate.Node):
        return {"labels": list(found.labels), "properties": value(dict(found))}
    if isinstance(found, relate.Relationship):
        return {"type": found.type, "properties": value(dict(found))}
    if isinstance(found, relate.Path):
        return {
            "nodes": [value(node) for node in found.nodes],
            "relationships": [value(link) for link in found.relationships],
        }
    if isinstance(found, Mapping):
        return {str(key): value(inner) for key, inner in found.items()}
    if isinstance(found, (list, tuple, set, frozenset)):
        return [value(inner) for inner in found]
    if isinstance(found, (date, clock_time)):
        return found.isoformat()
    if isinstance(found, bytes):
        return f"<{len(found)} bytes>"
    return str(found)


def _cut(cell: Any) -> tuple[Any, bool]:
    text = cell if isinstance(cell, str) else json.dumps(cell, ensure_ascii=False)
    if len(text) <= CELL_CHARACTERS:
        return cell, False
    return text[:CELL_CHARACTERS] + "...", True


# ---------------------------------------------------------------------------
# The project's copy
# ---------------------------------------------------------------------------


@dataclass
class _Open:
    copy: reader.Checkpoint
    snapshot: Snapshot
    users: int = 0


@dataclass
class CopyReaders:
    """The project's copy, open read-only on reader threads of its own, for
    every member's statements; a newer copy found by the next statement
    replaces it, and the one it replaced closes once its last statement
    ends. ``find`` is :func:`auto_ontology.graph.reader.project_copy`."""

    find: Callable[[], reader.Checkpoint] = reader.project_copy
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _open: _Open | None = None

    @contextmanager
    def reading(self) -> Iterator[tuple[reader.Checkpoint, Snapshot]]:
        """The newest copy and its snapshot, kept open for the block.
        Raises what ``find`` raises: :class:`reader.GraphNotPublishedError`
        before a job built a copy."""
        found = self.find()
        with self._lock:
            current = self._open
            if current is None or current.copy.path != found.path:
                current = _Open(found, _snapshot(found.path))
                self._retire(self._open)
                self._open = current
            current.users += 1
        try:
            yield current.copy, current.snapshot
        finally:
            with self._lock:
                current.users -= 1
                if current is not self._open:
                    self._retire(current)

    def close(self) -> None:
        """Close the copy open now; for a stopping app."""
        with self._lock:
            current, self._open = self._open, None
            self._retire(current)

    @staticmethod
    def _retire(found: _Open | None) -> None:
        if found is not None and not found.users:
            found.snapshot.close()


def _snapshot(path: Path) -> Snapshot:
    return Snapshot(path, readers=COPY_READERS, name="cypher-copy")
