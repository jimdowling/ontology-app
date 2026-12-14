# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""An owner's requests of the system's documents, in RonDB."""

from __future__ import annotations

import os
import time
from typing import Any

import pytest

from auto_ontology.dal import document_requests as requests

FIRST, SECOND = "a" * 32, "b" * 32


@pytest.fixture(autouse=True)
def require_store() -> None:
    if not os.environ.get("MYSQL_USER"):
        pytest.skip("MYSQL_* not set")
    from auto_ontology.dal import schema as s
    from auto_ontology.dal.session import store

    store().query_write(s.document_requests.delete())
    table = s.configurations
    store().query_write(table.delete().where(table.c.key == requests.RUNS_KEY))


def test_a_scan_stays_asked_for_until_done_and_kinds_until_changed() -> None:
    requests.ask_scan(FIRST, "Resources/a.pdf", by="anna")
    requests.set_kinds(FIRST, "Resources/a.pdf", ["guide"], by="bo")
    requests.set_kinds(SECOND, "Resources/b.md", ["glossary", "guide"], by="bo")

    found = requests.requests()
    assert (found[FIRST]["scan"], found[FIRST]["scan_requested_by"]) == (True, "anna")
    assert (found[FIRST]["kinds"], found[FIRST]["kinds_set_by"]) == (["guide"], "bo")
    assert (found[SECOND]["scan"], found[SECOND]["kinds"]) == (
        False,
        ["glossary", "guide"],
    )

    assert requests.scans_done([FIRST, SECOND]) == 1
    assert requests.requests()[FIRST]["scan"] is False
    assert requests.requests()[FIRST]["kinds"] == ["guide"]

    cleared = requests.set_kinds(FIRST, "Resources/a.pdf", None, by="cy")
    assert (cleared["kinds"], cleared["kinds_set_by"]) == (None, None)
    assert requests.scans_done([]) == 0


def test_a_run_asked_for_is_read_by_the_open_run_or_starts_one() -> None:
    """The app asks for a run each time it changes the documents entries:
    one asked while a run is open is that run's to read, which runs again;
    one asked once the run closed, while Hopsworks may still report its
    execution active, is the app's to start."""
    assert requests.ask_run().claim is not None
    assert requests.ask_run() == requests.Asked()
    answered = requests.run_started()
    assert answered == 2

    assert requests.ask_run().claim is None
    assert requests.run_ended(answered) is True
    answered = requests.runs_asked()
    assert requests.run_ended(answered) is False
    assert requests.ask_run().claim is not None

    assert requests.run_ended(requests.run_started(), again=True) is True
    requests.close_runs()
    assert requests.ask_run().claim is not None


def test_one_caller_holds_the_start_of_a_run_until_it_starts_or_is_given_back(
    monkeypatch,
) -> None:
    """While the first caller submits its execution, the second may neither
    start one nor take the start over; once given back, or let lapse, the
    next caller starts one, and only one of two that find it lapsed."""
    first = requests.ask_run()
    assert first.claim is not None
    assert requests.ask_run() == requests.Asked()
    assert requests.take_over(first.claim) is None

    requests.release("someone else's")
    assert requests.ask_run() == requests.Asked()
    requests.release(first.claim)
    second = requests.ask_run()
    assert second.claim is not None

    later = time.time() + requests.CLAIM_SECONDS + 1
    monkeypatch.setattr(requests, "_clock", lambda: later)
    lapsed = requests.ask_run()
    assert (lapsed.claim, lapsed.stale, lapsed.holder) == (None, True, second.claim)
    taken = requests.take_over(lapsed.holder)
    assert taken is not None
    assert requests.take_over(lapsed.holder) is None

    answered = requests.run_started()
    requests.release(taken)
    running = requests.ask_run()
    assert (running.claim, running.stale) == (None, True)
    assert running.holder not in (None, taken)
    assert requests.run_ended(answered) is True
    assert requests.runs_asked() == answered + 1


def test_a_deletion_keeps_what_it_says_and_only_what_every_request_kept() -> None:
    asked = requests.ask_delete(
        {FIRST: "Resources/a.pdf", SECOND: "Resources/b.md"},
        [requests.STATEMENTS, requests.PASSAGES],
        by="anna",
    )
    assert asked[FIRST]["delete_requested_by"] == "anna"
    assert asked[FIRST]["delete_requested_at"] is not None
    assert asked[FIRST]["delete_keeps"] == ["passages", "statements"]
    assert asked[FIRST]["file_deleted_at"] is None

    assert requests.files_deleted([FIRST, "c" * 32]) == 1
    assert requests.files_deleted([FIRST]) == 0
    assert requests.requests()[FIRST]["file_deleted_at"] is not None

    # What an earlier request let go may be gone, so a later one cannot keep it.
    again = requests.ask_delete({FIRST: "Resources/a.pdf"}, ["statements"], by="bo")
    assert again[FIRST]["delete_keeps"] == ["statements"]
    assert again[FIRST]["file_deleted_at"] is not None
    wider = requests.ask_delete(
        {FIRST: "Resources/a.pdf"}, ["passages", "statements"], by="bo"
    )
    assert wider[FIRST]["delete_keeps"] == ["statements"]
    assert requests.requests()[SECOND]["delete_keeps"] == ["passages", "statements"]


def test_a_deletion_leaves_a_scan_and_kinds_asked_for_and_goes_with_its_row() -> None:
    requests.ask_scan(FIRST, "Resources/a.pdf", by="anna")
    requests.set_kinds(FIRST, "Resources/a.pdf", ["guide"], by="bo")
    requests.ask_delete({FIRST: "Resources/a.pdf"}, [], by="anna")
    found = requests.requests()[FIRST]
    assert (found["scan"], found["kinds"], found["delete_keeps"]) == (
        True,
        ["guide"],
        [],
    )

    # A file is at the path again: the deletion goes, what else was asked stays.
    assert requests.undo_delete([FIRST, SECOND]) == 1
    found = requests.requests()[FIRST]
    assert found["delete_requested_at"] is None and found["delete_keeps"] is None
    assert (found["scan"], found["kinds"]) == (True, ["guide"])

    requests.ask_delete({FIRST: "Resources/a.pdf"}, [], by="anna")
    assert requests.forget([FIRST, SECOND]) == 1
    assert FIRST not in requests.requests()


def test_a_deletion_records_the_confirmed_file_until_it_is_deleted_or_undone() -> None:
    asked = requests.ask_delete(
        {FIRST: "Resources/a.pdf", SECOND: "Resources/b.md"},
        [],
        by="anna",
        file_ids={FIRST: 7001, SECOND: None},
    )
    assert (asked[FIRST]["delete_file_id"], asked[SECOND]["delete_file_id"]) == (
        7001,
        None,
    )

    # Asked again before the job ran, the file at the path now is the one.
    again = requests.ask_delete(
        {FIRST: "Resources/a.pdf"}, [], by="anna", file_ids={FIRST: 7002}
    )
    assert again[FIRST]["delete_file_id"] == 7002
    # Once deleted, the id of the file deleted stays.
    requests.files_deleted([FIRST])
    later = requests.ask_delete(
        {FIRST: "Resources/a.pdf"}, [], by="anna", file_ids={FIRST: 7003}
    )
    assert later[FIRST]["delete_file_id"] == 7002

    requests.undo_delete([FIRST])
    assert requests.requests()[FIRST]["delete_file_id"] is None


def test_a_pending_deletion_shows_no_change_until_it_is_completed() -> None:
    """A first request of the second document and a second request of the
    first, pending while ontology.yaml is updated: a read finds the requests
    as they were, and the documents held, until the deletion is completed;
    completed again, nothing changes."""
    requests.set_kinds(FIRST, "Resources/a.pdf", ["guide"], by="bo")
    requests.ask_delete(
        {FIRST: "Resources/a.pdf"}, ["passages", "statements"], by="anna"
    )
    before = requests.requests()
    assert before[FIRST]["delete_held"] is False
    documents = {FIRST: "Resources/a.pdf", SECOND: "Resources/b.md"}

    hold = requests.hold_delete(
        documents, ["passages"], by="bo", file_ids={FIRST: 7001, SECOND: 7002}
    )

    during = requests.requests()
    assert during[FIRST] == {**before[FIRST], "delete_held": True}
    assert during[SECOND]["delete_requested_at"] is None
    assert during[SECOND]["delete_held"] is True
    with pytest.raises(requests.DeletePending):
        requests.hold_delete({SECOND: "Resources/b.md"}, [], by="bo", file_ids={})

    completed = requests.complete_delete(hold)

    assert completed[FIRST]["delete_keeps"] == completed[SECOND]["delete_keeps"]
    assert completed[SECOND]["delete_keeps"] == ["passages"]
    assert (
        completed[FIRST]["delete_file_id"],
        completed[SECOND]["delete_file_id"],
    ) == (
        7001,
        7002,
    )
    assert completed[SECOND]["delete_requested_by"] == "bo"
    assert not completed[FIRST]["delete_held"] and not completed[SECOND]["delete_held"]
    after = requests.requests()
    assert requests.complete_delete(hold) == {}
    assert requests.requests() == after


def test_a_dropped_pending_deletion_leaves_every_request_as_it_was() -> None:
    requests.ask_delete(
        {FIRST: "Resources/a.pdf"}, ["passages", "statements"], by="anna"
    )
    before = requests.requests()
    documents = {FIRST: "Resources/a.pdf", SECOND: "Resources/b.md"}

    requests.drop_delete(requests.hold_delete(documents, [], by="bo", file_ids={}))

    assert requests.requests() == before

    # Another call's pending deletion is not dropped by this one's token.
    theirs = requests.hold_delete(documents, [], by="bo", file_ids={})
    requests.drop_delete("someone else's")
    assert requests.requests()[FIRST]["delete_held"] is True
    requests.drop_delete(theirs)
    assert requests.requests() == before


def test_a_pending_deletion_is_decided_by_ontology_yaml_once_past_the_hold(
    monkeypatch,
) -> None:
    """Younger than the hold time it is left to its call; older, it is
    dropped while one of its documents keeps an entry of its own, and
    completed once none does; while ontology.yaml cannot be read, neither."""
    from datetime import timedelta

    from auto_ontology.dal.types import utcnow

    read: list[bool] = []

    def entries(*paths: str) -> Any:
        def found() -> set[str]:
            read.append(True)
            return set(paths)

        return found

    requests.hold_delete(
        {FIRST: "Resources/a.pdf"}, ["statements"], by="anna", file_ids={FIRST: 7001}
    )
    requests.hold_delete(
        {SECOND: "Resources/b.md"}, [], by="anna", file_ids={SECOND: 7002}
    )
    assert requests.reconcile_deletes(entries("Resources")) == {}
    assert read == []

    later = utcnow() + timedelta(seconds=requests.HOLD_SECONDS + 1)
    monkeypatch.setattr(requests, "utcnow", lambda: later)
    assert requests.reconcile_deletes(lambda: None) == {}
    assert requests.reconcile_deletes(entries("Resources/b.md"), [FIRST]) == {
        FIRST: "completed"
    }
    found = requests.requests()[FIRST]
    assert (found["delete_keeps"], found["delete_file_id"]) == (["statements"], 7001)

    assert requests.reconcile_deletes(entries("Resources", "/Resources/b.md/")) == {
        SECOND: "dropped"
    }
    assert SECOND not in requests.requests()


def _two_pending(monkeypatch) -> str:
    """The deletion of both documents' files pending, keeping everything,
    and older than the hold time; its token."""
    from datetime import timedelta

    from auto_ontology.dal.types import utcnow

    hold = requests.hold_delete(
        {FIRST: "Resources/a.pdf", SECOND: "Resources/b.md"},
        requests.KEEPS,
        by="anna",
        file_ids={FIRST: 7001, SECOND: 7002},
    )
    later = utcnow() + timedelta(seconds=requests.HOLD_SECONDS + 1)
    monkeypatch.setattr(requests, "utcnow", lambda: later)
    return hold


def test_each_document_of_a_pending_deletion_is_decided_on_its_own(
    monkeypatch,
) -> None:
    """Both entries were taken out, and then the second document's entry
    was added again: its pending deletion is dropped, and the first's is
    completed as asked."""
    _two_pending(monkeypatch)

    done = requests.reconcile_deletes(lambda: {"Resources", "Resources/b.md"})

    assert done == {FIRST: "completed", SECOND: "dropped"}
    found = requests.requests()
    assert (found[FIRST]["delete_keeps"], found[FIRST]["delete_file_id"]) == (
        ["passages", "statements"],
        7001,
    )
    assert SECOND not in found


@pytest.mark.parametrize(
    ("entries", "expected"),
    [
        ({"Resources/a.pdf", "Resources/b.md"}, ("dropped", "dropped")),
        (set(), ("completed", "completed")),
    ],
)
def test_a_pending_deletion_of_two_documents_with_both_or_neither_entry(
    monkeypatch, entries: set[str], expected: tuple[str, str]
) -> None:
    _two_pending(monkeypatch)

    done = requests.reconcile_deletes(lambda: entries)

    assert (done[FIRST], done[SECOND]) == expected
    found = requests.requests()
    for document_id in (FIRST, SECOND):
        completed = expected[0] == "completed"
        assert (document_id in found) is completed
        if completed:
            assert found[document_id]["delete_held"] is False


def test_completing_or_dropping_some_documents_leaves_the_others_pending(
    monkeypatch,
) -> None:
    hold = _two_pending(monkeypatch)

    first = requests.complete_delete(hold, [FIRST])

    assert list(first) == [FIRST]
    found = requests.requests()
    assert found[FIRST]["delete_held"] is False
    assert found[SECOND]["delete_held"] is True
    assert found[SECOND]["delete_requested_at"] is None
    # Again, the first is no longer pending and nothing changes.
    assert requests.complete_delete(hold, [FIRST]) == {}
    assert requests.requests() == found

    requests.drop_delete(hold, [SECOND])
    dropped = requests.requests()
    assert SECOND not in dropped and dropped[FIRST] == found[FIRST]
    requests.drop_delete(hold, [SECOND])
    assert requests.requests() == dropped


def test_a_pending_deletion_written_without_its_choices_keeps_everything() -> None:
    from auto_ontology.dal import schema as s
    from auto_ontology.dal.session import store

    hold = requests.hold_delete(
        {FIRST: "Resources/a.pdf"}, [], by="anna", file_ids={FIRST: 7001}
    )
    store().query_write(
        s.document_requests.update().values(
            delete_hold_by=None, delete_hold_keeps=None, delete_hold_file_id=None
        )
    )

    completed = requests.complete_delete(hold)[FIRST]

    assert completed["delete_keeps"] == ["passages", "statements"]
    assert completed["delete_file_id"] is None
