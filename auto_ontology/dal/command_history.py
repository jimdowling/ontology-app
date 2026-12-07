# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The command chat's history, in RonDB's ``command_history`` (HWORKS-3744):
each command a member gave in the Taxonomy or the Processes view of a
system, with the chat's answer, the summaries of the operations its preview
showed, and what became of it.

A thread is one member's commands in one view of one system. It keeps its
newest :data:`KEPT` entries: recording one drops the older ones. Recording
and clearing lock the thread's row of ``command_thread`` first, so they
take turns per thread. A row holds what the preview showed, names, counts,
states and the text the member gave, never a value of the data.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import and_, func, select

from auto_ontology.dal import ops
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store, write_transaction
from auto_ontology.dal.types import new_id, utcnow
from auto_ontology.store import _db

PROPOSED, APPLIED, CANCELLED, REFUSED, STALE, EXPIRED, APPLYING = s.COMMAND_STATES
#: Entries a thread keeps.
KEPT = 200

_TABLE = s.command_history


def _thread(username: str, system: str, tab: str) -> Any:
    return and_(
        _TABLE.c.username == username,
        _TABLE.c.system_slug == system,
        _TABLE.c.tab == tab,
    )


def _newest_first(query: Any) -> Any:
    return query.order_by(_TABLE.c.created_at.desc(), _TABLE.c.id.desc())


def _lock(username: str, system: str, tab: str) -> None:
    """Lock the thread's row until the open transaction ends, making it
    first when the thread has none."""
    thread = s.command_thread
    key = {"username": username, "system_slug": system, "tab": tab}
    ops.upsert(thread, key, key=tuple(key))
    store().query_read(
        select(thread.c.username)
        .where(*(thread.c[name] == value for name, value in key.items()))
        .with_for_update()
    )


def _keep_newest(username: str, system: str, tab: str) -> None:
    older = store().query_read(
        _newest_first(select(_TABLE.c.id).where(_thread(username, system, tab))).offset(
            KEPT
        )
    )
    if older:
        store().query_write(
            _TABLE.delete().where(_TABLE.c.id.in_([row["id"] for row in older]))
        )


def record(
    *,
    username: str,
    system: str,
    tab: str,
    command: str,
    answer: str,
    operations: Sequence[dict[str, Any]],
    objects: int,
    preview: str | None,
    stopped: str | None = None,
) -> dict[str, Any]:
    """Add a command to its thread and return the entry: ``proposed`` with
    the id of its ``preview``, ``refused`` without one, and ``cancelled``,
    decided now, with ``stopped`` as its reason, for one its member stopped
    while it was read. Drops the thread's entries beyond the newest
    :data:`KEPT`."""
    entry_id = new_id()
    now = utcnow()
    state = PROPOSED if preview else REFUSED
    values = {
        "id": entry_id,
        "username": username,
        "system_slug": system,
        "tab": tab,
        "command": command,
        "answer": answer,
        "operations": list(operations) or None,
        "objects": objects,
        "preview": preview,
        "state": CANCELLED if stopped else state,
        "reason": stopped,
        "created_at": now,
        "decided_at": now if stopped else None,
    }

    def transaction() -> dict[str, Any]:
        with write_transaction():
            _lock(username, system, tab)
            store().query_write(_TABLE.insert().values(**values))
            _keep_newest(username, system, tab)
            [entry] = store().query_read(
                select(*_TABLE.c).where(_TABLE.c.id == entry_id)
            )
            return entry

    return _db.retrying(transaction)


def _move(
    preview: str, username: str, system: str, tab: str, current: str, **values: Any
) -> bool:
    return bool(
        _db.changed(
            _TABLE.update()
            .where(
                _TABLE.c.preview == preview,
                _thread(username, system, tab),
                _TABLE.c.state == current,
            )
            .values(**values)
        )
    )


def settle(
    preview: str,
    *,
    username: str,
    system: str,
    tab: str,
    state: str,
    generation: int | None = None,
    outcome: dict[str, Any] | None = None,
    reason: str | None = None,
) -> bool:
    """Record what became of the thread's entry whose preview is
    ``preview``, from ``proposed``, or from ``applying`` to ``applied``;
    whether there was one. An entry is settled once: a later call for it
    changes nothing."""
    return _move(
        preview,
        username,
        system,
        tab,
        APPLYING if state == APPLIED else PROPOSED,
        state=state,
        generation=generation,
        outcome=outcome,
        reason=reason,
        decided_at=utcnow(),
    )


def begin_applying(
    preview: str,
    *,
    username: str,
    system: str,
    tab: str,
    operation_id: str | None,
    outcome: dict[str, Any],
) -> bool:
    """Mark the thread's proposed entry whose preview is ``preview``
    ``applying``, with the operation id of the graph write that holds it and
    the apply's outcome, before that write is published; whether there was
    one."""
    return _move(
        preview,
        username,
        system,
        tab,
        PROPOSED,
        state=APPLYING,
        operation_id=operation_id,
        outcome=outcome,
    )


def reopen(preview: str, *, username: str, system: str, tab: str) -> bool:
    """Make the thread's applying entry whose preview is ``preview``
    ``proposed`` again: its write failed and wrote nothing. Whether there
    was one."""
    return _move(
        preview,
        username,
        system,
        tab,
        APPLYING,
        state=PROPOSED,
        operation_id=None,
        outcome=None,
    )


def entries(
    username: str, system: str, tab: str, *, skip: int = 0, limit: int = KEPT
) -> list[dict[str, Any]]:
    """One page of the thread, newest first."""
    return store().query_read(
        _newest_first(select(*_TABLE.c).where(_thread(username, system, tab)))
        .offset(skip)
        .limit(limit)
    )


def count_entries(username: str, system: str, tab: str) -> int:
    [row] = store().query_read(
        select(func.count().label("entries"))
        .select_from(_TABLE)
        .where(_thread(username, system, tab))
    )
    return int(row["entries"])


def clear(username: str, system: str, tab: str) -> int:
    """Delete the thread; how many entries it had."""

    def transaction() -> int:
        with write_transaction():
            _lock(username, system, tab)
            return _db.changed(_TABLE.delete().where(_thread(username, system, tab)))

    return _db.retrying(transaction)
