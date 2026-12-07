# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""The configuration routes, on the test store."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("MYSQL_USER"), reason="MYSQL_* not set"
)


def test_entity_resolution_of_personal_data_is_switched_after_the_seed() -> None:
    from auto_ontology.dal import settings
    from auto_ontology.infra.feature_flags import (
        ENTITY_RESOLUTION_PII_KEY,
        is_entity_resolution_pii_enabled,
    )
    from auto_ontology.server.settings import router

    settings.seed_configuration(ENTITY_RESOLUTION_PII_KEY, "false")
    try:
        assert router.put_entity_resolution_pii(router.Toggle(enabled=True)) == {
            "enabled": True
        }
        assert is_entity_resolution_pii_enabled()
        assert router.get_entity_resolution_pii() == {"enabled": True}
    finally:
        router.put_entity_resolution_pii(router.Toggle(enabled=False))
    assert router.get_entity_resolution_pii() == {"enabled": False}


def test_only_who_manages_pii_switches_it() -> None:
    import auto_ontology.server

    permissions = json.loads(
        (
            Path(auto_ontology.server.__file__).parent / "route_permissions.json"
        ).read_text()
    )
    assert permissions["GET /api/configurations/entity-resolution-pii"] == ["pii:read"]
    assert permissions["PUT /api/configurations/entity-resolution-pii"] == [
        "pii:manage"
    ]


def test_compilation_switched_on_starts_no_job_that_is_not_the_systems(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The name ontology.yaml records for the wwi system's compile job was
    taken by another system's: switching compilation on keeps the switch,
    starts nothing and says what that job runs."""
    from fastapi import HTTPException

    from auto_ontology.hopsworks.tests.system_files import (
        job_api,
        pipeline_job,
        system_directory,
    )
    from auto_ontology.ingestion_service.config import is_semantic_compilation_enabled
    from auto_ontology.server.settings import router

    system_directory(tmp_path, monkeypatch)
    taken = pipeline_job("compile")
    taken.config["defaultArgs"] = (
        "--config Users/meb10000/returns-ontology/ontology.yaml"
    )
    job_api(monkeypatch, taken)
    try:
        with pytest.raises(HTTPException) as refused:
            router.put_semantic_compilation(router.Toggle(enabled=True))
        assert refused.value.status_code == 409
        assert "not this system's compile job" in str(refused.value.detail)
        assert "returns-ontology" in str(refused.value.detail)
        assert is_semantic_compilation_enabled()
        assert taken.executions == []
    finally:
        router.put_semantic_compilation(router.Toggle(enabled=False))
