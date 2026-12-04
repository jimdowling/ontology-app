# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""PII detection on each ingest of a source.

A column is classified again when what its decision was made from changed
(its name, its table's name, its description) or the rules it was made
under did, and otherwise left out of the scan. A new decision may add the
``PII`` tag and never takes it off, and never puts back a ``PII`` tag a person
took off the column.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from types import SimpleNamespace

import pytest

from auto_ontology.hopsworks.sources_stage import SourceOutcome
from auto_ontology.hopsworks.tests.fakes import STORE, cached_group
from auto_ontology.pii_detection.models import ColumnInput, PiiDecision, PiiStatus
from auto_ontology.pii_detection.service import PiiTaggingResult
from auto_ontology.server.models import TagTargetType
from auto_ontology.server.tags import router as tags
from auto_ontology.server.tags.router import TagTarget
from auto_ontology.store import cypher

EMPLOYEE = "Full name of the employee who listed the product."


def _products(description: str | None = None) -> SourceOutcome:
    """The ``sales_products`` feature group, its ``name`` described by
    *description*."""
    group = cached_group(
        "sales_products",
        columns=(("product_id", "bigint"), ("name", "string")),
        key=("product_id",),
    )
    features = tuple(
        replace(feature, description=description) if feature.name == "name" else feature
        for feature in group.features
    )
    return SourceOutcome(
        "sales", {"data_source": "sales"}, [replace(group, features=features)]
    )


class _Classifier:
    """PII for a column whose description names an employee, otherwise not;
    records each column it is asked about."""

    def __init__(self) -> None:
        self.asked: list[ColumnInput] = []

    def classify(self, column: ColumnInput) -> PiiDecision:
        self.asked.append(column)
        if "employee" in (column.description or ""):
            return PiiDecision(
                PiiStatus.PII, "person_name", 0.95, "an employee's name", "llm"
            )
        return PiiDecision(PiiStatus.NOT_PII, None, 0.95, "not personal", "llm")


Ingest = Callable[[SourceOutcome], PiiTaggingResult]


@pytest.fixture
def classifier() -> _Classifier:
    return _Classifier()


@pytest.fixture
def ingest(monkeypatch: pytest.MonkeyPatch, classifier: _Classifier) -> Ingest:
    """``ingest(outcome)`` runs one ingest of *outcome* with PII detection on
    and *classifier* behind the rules; returns what detection did. The
    vectors and the propagation to attributes are left out."""
    import auto_ontology.ingestion_service.ingest as mod
    from auto_ontology.pii_detection import service
    from auto_ontology.pii_detection.detector import PiiDetector

    passes: list[PiiTaggingResult] = []
    detect = service.detect_and_tag_pii
    monkeypatch.setattr(mod, "is_pii_detection_enabled", lambda: True)
    monkeypatch.setattr(
        mod,
        "detect_and_tag_pii",
        lambda frame: passes.append(detect(frame, detector=PiiDetector(classifier))),
    )
    monkeypatch.setattr(mod, "run_pii_propagation", lambda label: None)
    monkeypatch.setattr(
        mod, "bound_vectors", SimpleNamespace(refresh_database=lambda name: None)
    )

    def run(outcome: SourceOutcome) -> PiiTaggingResult:
        classifier.asked.clear()
        mod.run_feature_group_ingest(STORE, outcome)
        return passes[-1]

    return run


def _tagged() -> set[str]:
    return {
        row["name"]
        for row in cypher.read(
            "MATCH (c:Column)-[:TAGGED]->(g:Tag {name: 'PII'}) RETURN c.name AS name"
        )
    }


def test_a_description_that_names_a_person_classifies_the_column_again(
    ingest: Ingest, classifier: _Classifier
) -> None:
    first = ingest(_products())
    assert (first.scanned, first.rules_decided) == (2, 1)
    assert [column.column_name for column in classifier.asked] == ["product_id"]
    assert _tagged() == set()

    second = ingest(_products(EMPLOYEE))

    assert classifier.asked == [ColumnInput("name", "sales_products", EMPLOYEE)]
    assert (second.scanned, second.tagged) == (1, 1)
    assert _tagged() == {"name"}


def test_an_unchanged_ingest_scans_nothing(
    ingest: Ingest, classifier: _Classifier
) -> None:
    ingest(_products(EMPLOYEE))

    assert ingest(_products(EMPLOYEE)) == PiiTaggingResult()
    assert classifier.asked == []


@pytest.mark.parametrize(
    "earlier",
    [
        # As the version before kept them: the mark alone.
        "REMOVE c.pii_fingerprint, c.pii_rules_version",
        "SET c.pii_rules_version = c.pii_rules_version - 1",
    ],
    ids=["no fingerprint", "older rules"],
)
def test_a_column_decided_under_older_rules_is_classified_again_once(
    ingest: Ingest, classifier: _Classifier, earlier: str
) -> None:
    ingest(_products())
    cypher.write(f"MATCH (c:Column) {earlier}")

    again = ingest(_products())

    assert (again.scanned, again.processed) == (2, 2)
    assert [column.column_name for column in classifier.asked] == ["product_id"]
    assert ingest(_products()) == PiiTaggingResult()


def test_a_tagged_column_stays_tagged_when_a_new_decision_says_not_pii(
    ingest: Ingest, classifier: _Classifier
) -> None:
    ingest(_products(EMPLOYEE))
    assert _tagged() == {"name"}

    # Nothing points at a person now: the rules decide not PII.
    again = ingest(_products("The product's name as the catalog lists it."))

    assert (again.scanned, again.rules_decided, again.tagged) == (1, 1, 0)
    assert _tagged() == {"name"}


def _name_and_pii() -> tuple[str, str]:
    """The ids of ``sales_products.name`` and of the ``PII`` tag."""
    [row] = cypher.read(
        "MATCH (t:Table {name: 'sales_products'})\n"
        "MATCH (t)-[:CONTAINS]->(c:Column {name: 'name'})\n"
        "MATCH (g:Tag {name: 'PII'})\n"
        "RETURN c.id AS column, g.id AS tag"
    )
    return row["column"], row["tag"]


def _taken_off() -> set[str]:
    return {
        row["name"]
        for row in cypher.read(
            "MATCH (c:Column) WHERE c.pii_removed RETURN c.name AS name"
        )
    }


@pytest.fixture
def person(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """``take_off()`` and ``put_back()`` the ``PII`` tag of
    ``sales_products.name``, as a person does it: through the tags routes."""
    monkeypatch.setattr(tags, "enforce_edit_of", lambda *_args: None)
    request = SimpleNamespace(state=SimpleNamespace())

    def take_off() -> None:
        column, tag = _name_and_pii()
        tags.detach_tag(request, tag, TagTargetType.COLUMN, column)  # type: ignore[arg-type]

    def put_back() -> None:
        column, tag = _name_and_pii()
        tags.attach_tag(
            request,  # type: ignore[arg-type]
            tag,
            TagTarget(type=TagTargetType.COLUMN, id=column),
        )

    return SimpleNamespace(take_off=take_off, put_back=put_back)


def _described_again() -> SourceOutcome:
    return _products(f"{EMPLOYEE} Kept by the order desk.")


def _decided_under_older_rules() -> SourceOutcome:
    cypher.write(
        "MATCH (c:Column {name: 'name'})\n"
        "SET c.pii_rules_version = c.pii_rules_version - 1"
    )
    return _products(EMPLOYEE)


@pytest.mark.parametrize(
    "again",
    [_described_again, _decided_under_older_rules],
    ids=["changed description", "older rules"],
)
def test_a_pii_tag_a_person_took_off_stays_off_when_the_column_is_classified_again(
    ingest: Ingest,
    classifier: _Classifier,
    person: SimpleNamespace,
    again: Callable[[], SourceOutcome],
) -> None:
    ingest(_products(EMPLOYEE))
    person.take_off()
    assert _tagged() == set()

    outcome = again()
    second = ingest(outcome)

    assert _tagged() == set()
    assert [column.column_name for column in classifier.asked] == ["name"]
    assert (second.scanned, second.processed, second.tagged, second.kept_off) == (
        1,
        1,
        0,
        1,
    )
    assert ingest(outcome) == PiiTaggingResult()


def test_a_person_putting_pii_back_clears_the_record_and_a_later_removal_is_recorded(
    ingest: Ingest, person: SimpleNamespace
) -> None:
    ingest(_products(EMPLOYEE))
    person.take_off()
    assert _taken_off() == {"name"}

    person.put_back()

    assert _taken_off() == set()
    assert _tagged() == {"name"}

    person.take_off()
    assert _taken_off() == {"name"}
    again = ingest(_described_again())
    assert (again.tagged, again.kept_off) == (0, 1)
    assert _tagged() == set()
