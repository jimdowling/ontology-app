# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

from types import SimpleNamespace
from typing import Any

import pytest

from auto_ontology.hopsworks import feature_groups
from auto_ontology.hopsworks.feature_groups import (
    HopsworksFeatureStore,
    PlatformIntelligenceOff,
)


class RestError(Exception):
    def __init__(self, error_code: int) -> None:
        super().__init__(f"refused with {error_code}")
        self.error_code = error_code


def _store_refusing(
    monkeypatch: pytest.MonkeyPatch, code: int
) -> HopsworksFeatureStore:
    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise RestError(code)

    monkeypatch.setattr(feature_groups, "_rest", refuse)
    return HopsworksFeatureStore(
        feature_store=SimpleNamespace(id=3, name="wwi_featurestore"),
        project=SimpleNamespace(name="wwi"),
    )


@pytest.mark.parametrize(
    "code",
    [520012, 520018, 520020],
    ids=[
        "no model without the gateway",
        "no usable project default",
        "member not admitted",
    ],
)
def test_a_project_that_cannot_use_platform_intelligence_reads_as_off(
    monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    store = _store_refusing(monkeypatch, code)

    with pytest.raises(PlatformIntelligenceOff):
        store.infer_metadata(
            "wwi_sales", [{"name": "city_id", "type": "int", "values": []}]
        )


@pytest.mark.parametrize("code", [520019, 520013])
def test_any_other_refusal_is_raised_as_it_came(
    monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    store = _store_refusing(monkeypatch, code)

    with pytest.raises(RestError):
        store.infer_metadata(
            "wwi_sales", [{"name": "city_id", "type": "int", "values": []}]
        )
