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
