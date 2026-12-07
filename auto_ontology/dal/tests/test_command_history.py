# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The command chat's history, in RonDB: what an entry keeps, what became
of it, the bound on a thread, and that a thread is one member's view of
one system."""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from auto_ontology.dal import command_history as history
from auto_ontology.dal import migrations
from auto_ontology.dal import schema as s

WWI = "wwi"
RENAME = [
    {
        "op": "rename_role",
        "summary": "Rename the role Picker to Order picker",
        "count": 1,
    }
]


@pytest.fixture(autouse=True)
def require_store() -> None:
    if not os.environ.get("MYSQL_USER"):
        pytest.skip("MYSQL_* not set")
    from auto_ontology.dal.session import store

    store().query_write(s.command_history.delete())


def _record(
    command: str = "rename Picker to Order picker",
    *,
    username: str = "anna",
    tab: str = "processes",
    system: str = WWI,
    preview: str | None = "preview-1",
) -> dict[str, Any]:
    return history.record(
        username=username,
        system=system,
        tab=tab,
        command=command,
        answer="1 change, 1 object: Apply to make them.",
        operations=RENAME if preview else [],
        objects=1 if preview else 0,
        preview=preview,
    )


def _settle(preview: str, state: str, username: str = "anna", **values: Any) -> bool:
    return history.settle(
        preview, username=username, system=WWI, tab="processes", state=state, **values
    )


def test_the_create_step_holds_no_value_of_the_data() -> None:
    """A row keeps what the preview showed: no column for rows, values or
    the operations' targets."""
    create = next(
        step for step in migrations.steps() if step.id == "create:command_history"
    )
    assert create.table == s.command_history.name
    assert {column.name for column in s.command_history.columns} == {
        "id",
        "username",
        "system_slug",
        "tab",
        "command",
        "answer",
        "operations",
        "objects",
        "preview",
        "state",
        "generation",
        "outcome",
        "reason",
        "created_at",
        "decided_at",
        "operation_id",
    }


def test_a_command_with_a_preview_is_proposed_and_one_without_refused() -> None:
    proposed = _record()
    refused = _record("delete the Term Order", preview=None)

    assert proposed["state"] == history.PROPOSED
    assert proposed["preview"] == "preview-1"
    assert proposed["operations"] == RENAME
    assert proposed["objects"] == 1
    assert refused["state"] == history.REFUSED
    assert refused["operations"] is None
    assert [e["command"] for e in history.entries("anna", WWI, "processes")] == [
        "delete the Term Order",
        "rename Picker to Order picker",
    ]


def test_an_entry_is_settled_once_with_its_outcome() -> None:
    _record()
    outcome = {
        "done": ["Rename the role Picker to Order picker"],
        "skipped": [{"summary": "Certify step 2", "reason": "It is gone."}],
    }

    assert not _settle("preview-1", history.APPLIED, generation=7, outcome=outcome)
    history.begin_applying(
        "preview-1",
        username="anna",
        system=WWI,
        tab="processes",
        operation_id="op-1",
        outcome=outcome,
    )
    assert _settle("preview-1", history.APPLIED, generation=7, outcome=outcome)
    assert not _settle("preview-1", history.CANCELLED)

    (entry,) = history.entries("anna", WWI, "processes")
    assert entry["state"] == history.APPLIED
    assert entry["generation"] == 7
    assert entry["outcome"] == outcome
    assert entry["decided_at"] is not None


def test_only_the_threads_own_entry_is_settled() -> None:
    _record()

    assert not _settle("preview-1", history.STALE, username="olle")
    assert not history.settle(
        "preview-1", username="anna", system=WWI, tab="taxonomy", state=history.STALE
    )
    assert not history.settle(
        "preview-1",
        username="anna",
        system="other",
        tab="processes",
        state=history.STALE,
    )
    assert _settle("preview-1", history.STALE, reason="Picker changed")
    (entry,) = history.entries("anna", WWI, "processes")
    assert (entry["state"], entry["reason"]) == (history.STALE, "Picker changed")


def test_a_thread_keeps_its_newest_entries() -> None:
    for n in range(history.KEPT + 3):
        _record(f"command {n}", preview=None)
    _record("olle's command", username="olle", preview=None)
    _record("anna's taxonomy command", tab="taxonomy", preview=None)

    kept = history.entries("anna", WWI, "processes")
    assert len(kept) == history.KEPT
    assert kept[0]["command"] == f"command {history.KEPT + 2}"
    assert kept[-1]["command"] == "command 3"
    assert history.count_entries("anna", WWI, "processes") == history.KEPT
    assert history.count_entries("olle", WWI, "processes") == 1
    assert history.count_entries("anna", WWI, "taxonomy") == 1


def test_a_thread_is_read_by_pages_newest_first() -> None:
    for n in range(5):
        _record(f"command {n}", preview=None)

    page = history.entries("anna", WWI, "processes", skip=1, limit=2)

    assert [entry["command"] for entry in page] == ["command 3", "command 2"]


def test_a_member_reads_and_clears_only_their_own_view() -> None:
    _record("anna's")
    _record("anna's taxonomy", tab="taxonomy", preview=None)
    _record("anna's elsewhere", system="other", preview=None)
    _record("olle's", username="olle", preview="preview-2")

    assert [e["command"] for e in history.entries("olle", WWI, "processes")] == [
        "olle's"
    ]
    assert history.clear("anna", WWI, "processes") == 1

    assert history.entries("anna", WWI, "processes") == []
    assert history.count_entries("anna", WWI, "taxonomy") == 1
    assert history.count_entries("anna", "other", "processes") == 1
    assert history.count_entries("olle", WWI, "processes") == 1


def test_an_apply_is_applying_until_it_is_applied_or_proposed_again() -> None:
    """Applying keeps the graph write's operation id and the apply's
    outcome; it is neither cancelled nor expired, and a failed write makes
    it proposed again, with neither."""
    _record()
    outcome = {"done": ["Rename the role Picker to Order picker"], "skipped": []}

    assert history.begin_applying(
        "preview-1",
        username="anna",
        system=WWI,
        tab="processes",
        operation_id="op-1",
        outcome=outcome,
    )
    for state in (history.CANCELLED, history.EXPIRED, history.STALE):
        assert not _settle("preview-1", state)
    (entry,) = history.entries("anna", WWI, "processes")
    assert (entry["state"], entry["operation_id"], entry["outcome"]) == (
        history.APPLYING,
        "op-1",
        outcome,
    )
    assert entry["decided_at"] is None

    assert history.reopen("preview-1", username="anna", system=WWI, tab="processes")
    (entry,) = history.entries("anna", WWI, "processes")
    assert (entry["state"], entry["operation_id"], entry["outcome"]) == (
        history.PROPOSED,
        None,
        None,
    )
    assert not _settle("preview-1", history.APPLIED, generation=7)

    history.begin_applying(
        "preview-1",
        username="anna",
        system=WWI,
        tab="processes",
        operation_id="op-2",
        outcome=outcome,
    )
    assert _settle("preview-1", history.APPLIED, generation=7, outcome=outcome)
    (entry,) = history.entries("anna", WWI, "processes")
    assert (entry["state"], entry["generation"], entry["operation_id"]) == (
        history.APPLIED,
        7,
        "op-2",
    )


def test_the_table_refuses_a_state_it_does_not_know() -> None:
    from sqlalchemy.exc import DBAPIError

    from auto_ontology.dal.session import store

    _record()

    with pytest.raises(DBAPIError, match="ck_command_history_states"):
        store().query_write(
            s.command_history.update()
            .where(s.command_history.c.preview == "preview-1")
            .values(state="unknown")
        )


def _record_in_turn(
    monkeypatch: pytest.MonkeyPatch, wait: Any, *commands: str
) -> list[threading.Thread]:
    """Record ``commands`` at once, each in a database session of its own,
    each calling ``wait`` once it has dropped the thread's older entries,
    before its transaction ends."""
    keep_newest = history._keep_newest

    def kept(*thread: str) -> None:
        keep_newest(*thread)
        wait()

    monkeypatch.setattr(history, "_keep_newest", kept)
    started = [
        threading.Thread(target=_record, args=(command,), kwargs={"preview": None})
        for command in commands
    ]
    for thread in started:
        thread.start()
    return started


def test_two_commands_recorded_at_once_keep_the_newest_200(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two commands of the wwi desk given at once in two tabs, at 199
    entries: unserialised, each would see 200 entries in its own
    transaction, drop none, and leave 201."""
    for n in range(history.KEPT - 1):
        _record(f"command {n}", preview=None)
    both_counted = threading.Barrier(2, timeout=0.5)

    def wait() -> None:
        try:
            both_counted.wait()
        except threading.BrokenBarrierError:
            pass

    for thread in _record_in_turn(monkeypatch, wait, "tab 1", "tab 2"):
        thread.join(timeout=30)

    assert history.count_entries("anna", WWI, "processes") == history.KEPT
    kept = history.entries("anna", WWI, "processes")
    assert {entry["command"] for entry in kept[:2]} == {"tab 1", "tab 2"}
    assert kept[-1]["command"] == "command 1"


def test_a_command_is_answered_with_its_entry_when_a_clear_follows_at_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A wwi desk command recorded while the member clears the view in
    another tab, whose clear, in a database session of its own, commits
    right after the command's transaction: the command is answered with its
    entry, and the clear deletes it with the older one."""
    _record("older", preview=None)
    cleared: list[int] = []
    clearing: list[threading.Thread] = []
    transaction = history.write_transaction

    @contextmanager
    def then_cleared() -> Iterator[None]:
        with transaction():
            yield
        if clearing:
            return
        clearing.append(
            threading.Thread(
                target=lambda: cleared.append(history.clear("anna", WWI, "processes"))
            )
        )
        clearing[0].start()
        clearing[0].join(timeout=30)

    monkeypatch.setattr(history, "write_transaction", then_cleared)

    entry = _record("newest", preview=None)

    assert entry["command"] == "newest"
    assert cleared == [2]
    assert history.entries("anna", WWI, "processes") == []
