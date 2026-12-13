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

The deletion of a document's file (HWORKS-4183) is asked for here too
(:func:`ask_delete`), with what of the document stays in the system without
it: its passages, the statements it made in the ontology, both or neither.
The job deletes the file on its next run (:func:`files_deleted`), under the
lease that keeps it the only writer of the index. From then on the row is
what tells every run that the document's file is gone on purpose, so that
what stays is not taken out as a missing file's is; it goes once nothing
stays (:func:`forget`), or once a file is at its path again
(:func:`undo_delete`).

A run of the documents job asked for after the app changed the
``documents`` entries is counted in the ``configurations`` row
:data:`RUNS_KEY`, with whether a run is open, and who holds it: a caller
that claimed the start of one, or the run itself once it started. The
app asks (:func:`ask_run`); a caller that finds no run open claims its
start and alone starts one, even while Hopsworks still reports the last
execution active, and gives the claim back when it cannot
(:func:`release`). A run opens before it reads ``ontology.yaml``
(:func:`run_started`), taking the run over from the claim, and closes
only when nothing was asked for since (:func:`run_ended`), else it runs
again. A run whose execution ended without closing it, or a claim older
than :data:`CLAIM_SECONDS` whose start never ran, is taken over by the
next caller that finds no execution active (:func:`take_over`). Each
step locks the row, so every request is read by the run open when it is
made or by the one it starts, and two callers never both start one.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from auto_ontology.dal import ops
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store, write_transaction
from auto_ontology.dal.types import utcnow
from auto_ontology.store import _db

_TABLE = s.document_requests
#: The ``configurations`` key of the runs asked for, ``{"asked": <count>,
#: "open": <bool>, "holder": <token>, "claimed": <epoch seconds>}``:
#: ``holder`` names the claim or the run that holds the open run,
#: ``claimed`` when a caller claimed its start, ``None`` once it started.
RUNS_KEY = "documents.runs"
_NO_RUNS = {"asked": 0, "open": False, "holder": None, "claimed": None}
_CLOSED = {"open": False, "holder": None, "claimed": None}
#: Seconds a claim to start a run is its caller's alone: longer than a
#: Hopsworks job submission takes, after which the execution it made shows
#: active and keeps the run from being taken over.
CLAIM_SECONDS = 120
_clock = time.time


def requests() -> dict[str, dict[str, Any]]:
    """Every document's requests, by document id: ``path``, ``scan`` (a
    scan is asked for), ``scan_requested_by`` and ``_at``, ``kinds`` (the
    owner's, ``None`` for its entry's), ``kinds_set_by`` and ``_at``, and
    for one whose file is to be deleted ``delete_requested_by`` and ``_at``,
    ``delete_keeps`` (what stays of it) and ``file_deleted_at`` once the job
    deleted it."""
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


#: What of a document may stay when its file is deleted: its passages, with
#: its page ledger and its row, and the statements it made in the ontology.
PASSAGES = "passages"
STATEMENTS = "statements"
KEEPS = (PASSAGES, STATEMENTS)


def ask_delete(
    documents: Mapping[str, str], keeps: Iterable[str], *, by: str | None
) -> dict[str, dict[str, Any]]:
    """Ask, as ``by``, for the deletion of the files of ``documents``, each
    document's path by its id, keeping ``keeps`` of each (of :data:`KEEPS`).
    A document whose file was asked to be deleted before keeps only what
    both requests keep, since what the first let go may be gone. Returns
    their requests by id."""
    wanted = [keep for keep in KEEPS if keep in set(keeps)]
    now = utcnow()
    with write_transaction():
        before = requests()
        for document_id, path in documents.items():
            earlier = before.get(document_id) or {}
            kept = wanted
            if earlier.get("delete_requested_at") is not None:
                kept = [k for k in wanted if k in (earlier.get("delete_keeps") or [])]
            ops.upsert(
                _TABLE,
                {
                    "document_id": document_id,
                    "path": path,
                    "delete_requested_by": by,
                    "delete_requested_at": now,
                    "delete_keeps": kept,
                },
                key=["document_id"],
                set_=lambda new: {
                    "path": new.path,
                    "delete_requested_by": new.delete_requested_by,
                    "delete_requested_at": new.delete_requested_at,
                    "delete_keeps": new.delete_keeps,
                    "updated_at": now,
                },
            )
        after = requests()
    return {document_id: after[document_id] for document_id in documents}


def files_deleted(document_ids: Iterable[str]) -> int:
    """Record that the files of ``document_ids`` are deleted, as asked;
    returns how many were asked for and not recorded yet."""
    ids = sorted(set(document_ids))
    if not ids:
        return 0
    now = utcnow()
    return _db.changed(
        _TABLE.update()
        .where(
            _TABLE.c.document_id.in_(ids),
            _TABLE.c.delete_requested_at.is_not(None),
            _TABLE.c.file_deleted_at.is_(None),
        )
        .values(file_deleted_at=now, updated_at=now)
    )


def files_gone() -> frozenset[str]:
    """The ids of the documents whose file the job deleted as asked and of
    which something stays in the system."""
    return frozenset(
        document_id
        for document_id, request in requests().items()
        if request.get("file_deleted_at") is not None
    )


def undo_delete(document_ids: Iterable[str]) -> int:
    """Take the deletion off the requests of ``document_ids``: a file is at
    the path again, read as any file is, or the file may not be deleted
    now. Returns how many had one."""
    ids = sorted(set(document_ids))
    if not ids:
        return 0
    return _db.changed(
        _TABLE.update()
        .where(_TABLE.c.document_id.in_(ids), _TABLE.c.delete_requested_at.is_not(None))
        .values(
            delete_requested_by=None,
            delete_requested_at=None,
            delete_keeps=None,
            file_deleted_at=None,
            updated_at=utcnow(),
        )
    )


def forget(document_ids: Iterable[str]) -> int:
    """Delete the requests of ``document_ids``, documents of which nothing
    stays; returns how many had requests."""
    ids = sorted(set(document_ids))
    if not ids:
        return 0
    return _db.changed(_TABLE.delete().where(_TABLE.c.document_id.in_(ids)))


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


@dataclass(frozen=True)
class Asked:
    """What :func:`ask_run` answered: ``claim``, the token of the start of
    a run the caller now holds, which they alone make, or give back
    (:func:`release`); else, when ``stale``, the open run's ``holder`` may
    be taken over (:func:`take_over`) once Hopsworks shows no execution of
    the job active. Neither while another caller's claim is fresh."""

    claim: str | None = None
    stale: bool = False
    holder: str | None = None


def _claimed(runs: dict[str, Any]) -> str:
    claim = uuid.uuid4().hex
    _write_runs({**runs, "open": True, "holder": claim, "claimed": _clock()})
    return claim


def _fresh(runs: dict[str, Any]) -> bool:
    claimed = runs["claimed"]
    return claimed is not None and _clock() - claimed < CLAIM_SECONDS


def ask_run() -> Asked:
    """Ask for a run of the documents job that reads the entries as
    ``ontology.yaml`` holds them now, written before this: the caller
    claims its start when no run is open to read them."""
    with write_transaction():
        runs = _runs()
        runs = {**runs, "asked": runs["asked"] + 1}
        if not runs["open"]:
            return Asked(claim=_claimed(runs))
        _write_runs(runs)
    if _fresh(runs):
        return Asked()
    return Asked(stale=True, holder=runs["holder"])


def take_over(holder: str | None) -> str | None:
    """Claim the start of a run in place of ``holder``, which
    :func:`ask_run` found holding a run whose execution is no longer
    active, or a claim it let lapse; the claim, or ``None`` when another
    caller or a run took the row since. Starts one too when the run
    closed since."""
    with write_transaction():
        runs = _runs()
        if runs["open"] and (runs["holder"] != holder or _fresh(runs)):
            return None
        return _claimed(runs)


def release(claim: str) -> None:
    """Give back ``claim``, whose run could not be started: the run closes,
    and the next caller to ask starts one."""
    with write_transaction():
        runs = _runs()
        if runs["holder"] == claim:
            _write_runs({**runs, **_CLOSED})


def runs_asked() -> int:
    """How many runs were asked for so far."""
    table = s.configurations
    rows = store().query_read(select(table.c.value).where(table.c.key == RUNS_KEY))
    return int(json.loads(rows[0]["value"])["asked"]) if rows else 0


def run_started() -> int:
    """Open a run of the documents job, which reads ``ontology.yaml`` after
    this, held by the run from now on; returns how many runs were asked
    for so far, which it answers."""
    with write_transaction():
        runs = _runs()
        _write_runs({**runs, "open": True, "holder": uuid.uuid4().hex, "claimed": None})
    return int(runs["asked"])


def run_ended(answered: int, *, again: bool = False) -> bool:
    """Whether a run that answered ``answered`` runs asked for must run
    again: ``again``, or another was asked for since. When not, the run
    closes, and the next asked for is started (:func:`ask_run`)."""
    with write_transaction():
        runs = _runs()
        if again or runs["asked"] != answered:
            return True
        _write_runs({**runs, **_CLOSED})
    return False


def close_runs() -> None:
    """Close the open run, so that the next asked for is started."""
    with write_transaction():
        _write_runs({**_runs(), **_CLOSED})
