# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""An owner's requests of the system's documents, in RonDB."""

from __future__ import annotations

import os
import time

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
