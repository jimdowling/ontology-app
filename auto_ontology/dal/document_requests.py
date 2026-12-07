# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""What an owner asked of the system's documents (HWORKS-3942 plan D11,
D12), in RonDB's ``document_requests``, which the documents job reads on
its next run: a scan of one document's pages without text, and the kinds
one document is read as, in place of its ``documents`` entry's.

A scan asked for stays asked for until the job leaves the document with no
page due (:func:`scans_done`); asking again changes nothing a scan has
done, since the ledger never sends a scanned page twice. The kinds stay
the document's until an owner sets others, or none, which gives it its
entry's again.

A run of the documents job asked for after the app changed the
``documents`` entries is counted in the ``configurations`` row
:data:`RUNS_KEY`, with whether a run is open: started, or under way, and
to read the requests again before it ends. The app asks (:func:`ask_run`)
and starts a run when none is open, even while Hopsworks still reports
the last one active; a run opens before it reads ``ontology.yaml``
(:func:`run_started`) and closes only when nothing was asked for since
(:func:`run_ended`), else it runs again. Both lock the row, so every
request is read by the run open when it is made or by the one it starts.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import select

from auto_ontology.dal import ops
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store, write_transaction
from auto_ontology.dal.types import utcnow
from auto_ontology.store import _db

_TABLE = s.document_requests
#: The ``configurations`` key of the runs asked for, ``{"asked": <count>,
#: "open": <bool>}``.
RUNS_KEY = "documents.runs"
_NO_RUNS = {"asked": 0, "open": False}


def requests() -> dict[str, dict[str, Any]]:
    """Every document's requests, by document id: ``path``, ``scan`` (a
    scan is asked for), ``scan_requested_by`` and ``_at``, ``kinds`` (the
    owner's, ``None`` for its entry's), ``kinds_set_by`` and ``_at``."""
    rows = store().query_read(select(*_TABLE.c))
    return {row["document_id"]: dict(row) for row in rows}


def ask_scan(document_id: str, path: str, *, by: str | None) -> dict[str, Any]:
    """Ask, as ``by``, for a scan of the document's pages without text;
    returns its requests."""
    now = utcnow()
    ops.upsert(
        _TABLE,
        {
            "document_id": document_id,
            "path": path,
            "scan": True,
            "scan_requested_by": by,
            "scan_requested_at": now,
        },
        key=["document_id"],
        set_=lambda new: {
            "path": new.path,
            "scan": True,
            "scan_requested_by": new.scan_requested_by,
            "scan_requested_at": new.scan_requested_at,
            "updated_at": now,
        },
    )
    return requests()[document_id]


def set_kinds(
    document_id: str, path: str, kinds: Sequence[str] | None, *, by: str | None
) -> dict[str, Any]:
    """Read the document, from the next run on, as ``kinds``, set by
    ``by``; ``None`` gives it its entry's kinds again. Returns its
    requests."""
    now = utcnow()
    values = {
        "document_id": document_id,
        "path": path,
        "kinds": list(kinds) if kinds is not None else None,
        "kinds_set_by": by if kinds is not None else None,
        "kinds_set_at": now if kinds is not None else None,
    }
    ops.upsert(
        _TABLE,
        values,
        key=["document_id"],
        set_=lambda new: {
            "path": new.path,
            "kinds": new.kinds,
            "kinds_set_by": new.kinds_set_by,
            "kinds_set_at": new.kinds_set_at,
            "updated_at": now,
        },
    )
    return requests()[document_id]


def scans_done(document_ids: Iterable[str]) -> int:
    """Mark the scans asked for of ``document_ids`` done; returns how many
    were asked for."""
    ids = sorted(set(document_ids))
    if not ids:
        return 0
    return _db.changed(
        _TABLE.update()
        .where(_TABLE.c.document_id.in_(ids), _TABLE.c.scan.is_(True))
        .values(scan=False, updated_at=utcnow())
    )


def _runs() -> dict[str, Any]:
    """The runs row, locked until the transaction ends, made first when
    there is none."""
    table = s.configurations
    ops.upsert(table, {"key": RUNS_KEY, "value": json.dumps(_NO_RUNS)}, key=["key"])
    rows = store().query_read(
        select(table.c.value).where(table.c.key == RUNS_KEY).with_for_update()
    )
    return {**_NO_RUNS, **json.loads(rows[0]["value"])}


def _write_runs(runs: dict[str, Any]) -> None:
    table = s.configurations
    store().query_write(
        table.update()
        .where(table.c.key == RUNS_KEY)
        .values(value=json.dumps(runs), updated_at=utcnow())
    )


def ask_run() -> bool:
    """Ask for a run of the documents job that reads the entries as
    ``ontology.yaml`` holds them now, written before this. Returns whether
    one must be started: no run is open to read them. A run is open from
    now on, the one the caller starts."""
    with write_transaction():
        runs = _runs()
        _write_runs({"asked": runs["asked"] + 1, "open": True})
    return not runs["open"]


def runs_asked() -> int:
    """How many runs were asked for so far."""
    table = s.configurations
    rows = store().query_read(select(table.c.value).where(table.c.key == RUNS_KEY))
    return int(json.loads(rows[0]["value"])["asked"]) if rows else 0


def run_started() -> int:
    """Open a run of the documents job, which reads ``ontology.yaml`` after
    this; returns how many runs were asked for so far, which it answers."""
    with write_transaction():
        runs = _runs()
        _write_runs({**runs, "open": True})
    return int(runs["asked"])


def run_ended(answered: int, *, again: bool = False) -> bool:
    """Whether a run that answered ``answered`` runs asked for must run
    again: ``again``, or another was asked for since. When not, the run
    closes, and the next asked for is started (:func:`ask_run`)."""
    with write_transaction():
        runs = _runs()
        if again or runs["asked"] != answered:
            return True
        _write_runs({**runs, "open": False})
    return False


def close_runs() -> None:
    """Close the open run, so that the next asked for is started."""
    with write_transaction():
        _write_runs({**_runs(), "open": False})
