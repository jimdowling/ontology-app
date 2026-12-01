# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""What compile writes back to the feature groups (plan D44)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from auto_ontology.dal.tests.builders import Ontology
from auto_ontology.hopsworks.descriptions import write_back
from auto_ontology.hopsworks.feature_groups import Feature
from auto_ontology.hopsworks.tests.fakes import STORE, FakeFeatureStore, cached_group


@pytest.fixture
def catalog() -> Ontology:
    ontology = Ontology()
    database = ontology.database(STORE)
    schema = ontology.schema(database, "feature_groups")
    for name in ("orders", "tagged"):
        table = ontology.table(
            schema,
            name,
            feature_group=name,
            feature_group_version=1,
            feature_group_id=1,
            feature_store=STORE,
        )
        ontology.column(table, "id", description="The order's number " * 20)
        ontology.column(table, "status", description="Where the order is")
        ontology.column(table, "note")
        ontology.term(name.title(), represents=[table], description=f"An {name} row")
    return ontology


def test_empty_descriptions_are_filled_and_written_ones_kept(catalog: Ontology) -> None:
    store = FakeFeatureStore()
    orders = cached_group(
        "orders", columns=(("id", "bigint"), ("status", "varchar"), ("note", "varchar"))
    )
    store.add(
        replace(
            orders,
            features=(
                orders.features[0],
                replace(orders.features[1], description="Set in Hopsworks"),
                orders.features[2],
            ),
        )
    )
    store.add(cached_group("tagged", description="Already described"))
    store.refuse_descriptions.add("tagged")

    assert write_back(STORE, store) == (1, 1)

    ((_, name, description, features),) = [
        call for call in store.calls if call[0] == "write_descriptions"
    ]
    assert (name, description) == ("orders", "An orders row")
    # A feature with a description keeps it, a column without one gives none,
    # and a description is cut to what Hopsworks takes.
    assert list(features) == ["id"]
    assert len(features["id"]) <= 256 and features["id"].endswith("...")
    assert [f.description for f in store.groups[("orders", 1)].features][1] == (
        "Set in Hopsworks"
    )


def test_a_feature_group_with_every_description_is_not_written(
    catalog: Ontology,
) -> None:
    store = FakeFeatureStore()
    store.add(cached_group("orders", description="Kept", columns=(("id", "bigint"),)))
    store.add(
        replace(
            store.groups[("orders", 1)],
            features=(Feature("id", "bigint", description="Kept too", primary=True),),
        )
    )
    assert write_back(STORE, store) == (0, 0)
    assert store.calls == []
