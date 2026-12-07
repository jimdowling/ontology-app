# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""An owner's requests of the system's documents, in RonDB."""

from __future__ import annotations

import os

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
    assert requests.ask_run() is True
    assert requests.ask_run() is False
    answered = requests.run_started()
    assert answered == 2

    assert requests.ask_run() is False
    assert requests.run_ended(answered) is True
    answered = requests.runs_asked()
    assert requests.run_ended(answered) is False
    assert requests.ask_run() is True

    assert requests.run_ended(requests.run_started(), again=True) is True
    requests.close_runs()
    assert requests.ask_run() is True
