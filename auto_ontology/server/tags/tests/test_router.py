# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""The system-managed ``PII`` tag can be neither deleted nor renamed.

PII detection finds the tag by name on every ingestion pass, so losing it or
its name would split PII labels across two tags. The route is the one gate
every caller -- the settings page and a direct API call alike -- goes through.

Taking ``PII`` off a column records on the column that a person did, which
detection reads before it tags the column again.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import HTTPException

from auto_ontology.dal.tags import PII_TAG_NAME, TARGET_COLUMN, get_or_create_tag
from auto_ontology.dal.tests.builders import Ontology, built
from auto_ontology.server.models import TagTargetType
from auto_ontology.server.tags import router
from auto_ontology.server.tags.router import (
    TagUpdate,
    delete_tag,
    detach_tag,
    update_tag,
)


def _tag(name: str) -> dict[str, Any]:
    return {"id": "tag-1", "name": name}


@pytest.fixture
def writes(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []
    monkeypatch.setattr(
        router.dal, "delete_tag", lambda tag_id: calls.append("delete") or True
    )
    monkeypatch.setattr(
        router.dal,
        "update_tag",
        lambda **kwargs: calls.append("update") or _tag(kwargs["name"]),
    )
    monkeypatch.setattr(router, "resolve_internal_user", lambda *a, **k: None)
    return calls


@pytest.fixture
def unchecked_target(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep cascade tests focused on tag cleanup, not entity authorization."""
    monkeypatch.setattr(router, "enforce_edit_of", lambda *_args: None)


@pytest.mark.parametrize("name", ["PII", "pii", " Pii "])
def test_the_pii_tag_cannot_be_deleted(
    monkeypatch: pytest.MonkeyPatch, writes: list[str], name: str
) -> None:
    monkeypatch.setattr(router.dal, "get_tag", lambda tag_id: _tag(name))

    with pytest.raises(HTTPException) as refused:
        delete_tag("tag-1")

    assert refused.value.status_code == 403
    assert writes == []


def test_the_pii_tag_cannot_be_renamed(
    monkeypatch: pytest.MonkeyPatch, writes: list[str]
) -> None:
    monkeypatch.setattr(router.dal, "get_tag", lambda tag_id: _tag("PII"))

    with pytest.raises(HTTPException) as refused:
        update_tag(None, "tag-1", TagUpdate(name="Personal"))  # type: ignore[arg-type]

    assert refused.value.status_code == 403
    assert writes == []


def test_an_ordinary_tag_is_still_deleted(
    monkeypatch: pytest.MonkeyPatch, writes: list[str]
) -> None:
    monkeypatch.setattr(router.dal, "get_tag", lambda tag_id: _tag("GDPR"))

    assert delete_tag("tag-1") == {"data": {"id": "tag-1"}}
    assert writes == ["delete"]


def test_an_unknown_tag_is_still_a_404(
    monkeypatch: pytest.MonkeyPatch, writes: list[str]
) -> None:
    monkeypatch.setattr(router.dal, "get_tag", lambda tag_id: None)

    with pytest.raises(HTTPException) as refused:
        delete_tag("tag-1")

    assert refused.value.status_code == 404
    assert writes == []


def test_detaching_pii_from_a_column_untags_its_attributes(
    monkeypatch: pytest.MonkeyPatch,
    unchecked_target: None,
) -> None:
    seen: list[tuple[str, Any]] = []
    monkeypatch.setattr(router.dal, "detach_tag", lambda **_k: [])
    monkeypatch.setattr(router.dal, "get_tag", lambda _tag_id: _tag("PII"))
    monkeypatch.setattr(router.dal, "is_protected_tag", lambda tag: True)
    monkeypatch.setattr(
        router,
        "untag_attributes_of_column",
        lambda column_id, tag_id: seen.append((column_id, tag_id)),
    )
    monkeypatch.setattr(
        router,
        "mark_pii_removed",
        lambda column_id, removed: seen.append((column_id, removed)),
    )

    assert detach_tag(None, "tag-1", TagTargetType.COLUMN, "col-1") == {  # type: ignore[arg-type]
        "data": [],
        "count": 0,
    }
    assert seen == [("col-1", "tag-1"), ("col-1", True)]


def test_detaching_pii_from_a_term_does_not_untag_attributes(
    monkeypatch: pytest.MonkeyPatch,
    unchecked_target: None,
) -> None:
    monkeypatch.setattr(router.dal, "detach_tag", lambda **_k: [])
    monkeypatch.setattr(router.dal, "get_tag", lambda _tag_id: _tag("PII"))

    def unexpected(_column_id: str, _tag_id: str) -> None:
        raise AssertionError("only a column detach cascades to attributes")

    monkeypatch.setattr(router, "untag_attributes_of_column", unexpected)

    detach_tag(None, "tag-1", TagTargetType.TERM, "term-1")  # type: ignore[arg-type]


def test_detaching_an_ordinary_tag_from_a_column_does_not_untag_attributes(
    monkeypatch: pytest.MonkeyPatch,
    unchecked_target: None,
) -> None:
    monkeypatch.setattr(router.dal, "detach_tag", lambda **_k: [])
    monkeypatch.setattr(router.dal, "get_tag", lambda _tag_id: _tag("GDPR"))
    monkeypatch.setattr(router.dal, "is_protected_tag", lambda tag: False)

    def unexpected(_column_id: str, _tag_id: str) -> None:
        raise AssertionError("only the PII tag cascades from a column")

    monkeypatch.setattr(router, "untag_attributes_of_column", unexpected)

    detach_tag(None, "tag-1", TagTargetType.COLUMN, "col-1")  # type: ignore[arg-type]


@pytest.fixture
def ontology() -> Iterator[Ontology]:
    from auto_ontology.infra.mysql import store_configured

    if not store_configured():
        pytest.skip("MYSQL_* not set")
    yield from built()


def test_taking_pii_off_a_column_records_that_a_person_did(
    ontology: Ontology, unchecked_target: None
) -> None:
    from auto_ontology.store import cypher

    schema = ontology.schema(ontology.database(ontology.prefix))
    table = ontology.table(schema, "orders", columns=("listed_by",))
    column = ontology.column_of(table, "listed_by")
    pii = str(get_or_create_tag(name=PII_TAG_NAME)["id"])
    other = ontology.tag(f"{ontology.prefix}-desk")
    ontology.label(pii, TARGET_COLUMN, column)
    ontology.label(other, TARGET_COLUMN, column)

    def recorded() -> Any:
        [row] = cypher.read(
            "MATCH (c:Column {id: $id}) RETURN c.pii_removed AS removed", id=column
        )
        return row["removed"]

    detach_tag(None, other, TagTargetType.COLUMN, column)  # type: ignore[arg-type]
    assert recorded() is None

    detach_tag(None, pii, TagTargetType.COLUMN, column)  # type: ignore[arg-type]
    assert recorded() is True
