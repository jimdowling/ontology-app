# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""What the app made of the documents entries whose kinds say ``auto``, in
RonDB."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

from auto_ontology.dal import entry_kinds
from auto_ontology.documents.model import EntryKinds


@pytest.fixture(autouse=True)
def require_store() -> Iterator[None]:
    if not os.environ.get("MYSQL_USER"):
        pytest.skip("MYSQL_* not set")
    from auto_ontology.dal import schema as s
    from auto_ontology.dal.session import store

    store().query_write(s.document_entry_kinds.delete())
    yield
    store().query_write(s.document_entry_kinds.delete())


def test_an_entry_is_kept_as_first_classified_and_a_failure_too() -> None:
    first = entry_kinds.record(
        "Resources/wwi", EntryKinds(("glossary", "guide"), "2 of 3 of its files")
    )
    again = entry_kinds.record("Resources/wwi", EntryKinds(("other",), "later"))
    failed = entry_kinds.record(
        "Resources/wwi/notices", EntryKinds(None, "the fast model did not answer")
    )

    assert (first.kinds, first.reason) == (("glossary", "guide"), "2 of 3 of its files")
    assert first.classified_at is not None
    assert again == first
    assert (failed.kinds, failed.read_as) == (None, ("other",))
    assert entry_kinds.classified() == {
        "Resources/wwi": first,
        "Resources/wwi/notices": failed,
    }


def test_what_an_entry_no_longer_auto_was_classified_as_is_forgotten() -> None:
    import copy

    from auto_ontology.hopsworks.config import parse
    from auto_ontology.hopsworks.tests.test_config import DOCUMENT
    from auto_ontology.jobs.documents import auto_entries_classified

    kept = entry_kinds.record("Resources/wwi", EntryKinds(("guide",), "1 of 1"))
    entry_kinds.record("Resources/wwi/old", EntryKinds(("other",), "A notice"))
    entry_kinds.record("Resources/wwi/codes.xlsx", EntryKinds(("glossary",), "Codes"))
    document = copy.deepcopy(DOCUMENT)
    document["documents"] = [
        {"path": "Resources/wwi", "kinds": ["auto"]},
        {"path": "Resources/wwi/codes.xlsx", "kinds": ["glossary"]},
        {"path": "Resources/wwi/new", "kinds": ["auto"]},
    ]

    assert auto_entries_classified(parse(document)) == {"Resources/wwi": kept}
    assert entry_kinds.classified() == {"Resources/wwi": kept}

    entry_kinds.forget(["Resources/wwi", "Resources/wwi/never"])
    assert entry_kinds.classified() == {}
