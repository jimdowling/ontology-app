# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""The sources routes, through the app's identity check and route
permissions: what ``ontology.yaml`` names against what the catalog holds,
what Hopsworks offers a source, and a source added, changed and removed in
``ontology.yaml`` with the ingest job started."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from auto_ontology.hopsworks import feature_groups, identity, ontology_yaml
from auto_ontology.hopsworks.feature_groups import TableListing
from auto_ontology.hopsworks.tests.fakes import FakeFeatureStore, cached_group
from auto_ontology.hopsworks.tests.system_files import (
    FakeJob,
    FakeJobApi,
    ingest_job,
    job_api,
    system_directory,
)
from auto_ontology.server import authz
from auto_ontology.server.entities.tests.test_router import KEY, _signed
from auto_ontology.server.sources import router as module

OWNER, SCIENTIST, OBSERVER = "meb10000", "scientist", "observer"
INGEST = "sales-ontology-ingest"

SALES = {"data_source": "sales_mysql", "tables": ["sales_orders", "sales_order_lines"]}
PICKED = {"feature_groups": [{"name": "web_events", "version": 2}]}


class Refused(Exception):
    """A Hopsworks client error, with the response's status."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.response = SimpleNamespace(status_code=status)


@pytest.fixture
def system(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The contract example: ``sales_mysql`` with two tables named, and the
    feature group ``web_events`` picked."""
    return system_directory(tmp_path, monkeypatch)


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> FakeFeatureStore:
    """The feature store: ``sales_mysql`` over one database, ``crm_pg`` over
    two, one of them with a table name in two schemas, and two feature
    groups."""
    found = FakeFeatureStore(
        data_sources={
            "sales_mysql": {
                "sales": [
                    TableListing("sales", None, "sales_orders"),
                    TableListing("sales", None, "sales_order_lines"),
                    TableListing("sales", None, "tmp_load"),
                ]
            },
            "crm_pg": {
                "crm": [
                    TableListing("crm", "public", "accounts"),
                    TableListing("crm", "public", "contacts"),
                    TableListing("crm", "archive", "accounts"),
                ],
                "audit": [TableListing("audit", "public", "events")],
            },
        }
    )
    found.add(cached_group("web_events", 2))
    found.add(cached_group("clicks", 1))
    listed = found.databases

    def databases(data_source: str) -> list[str]:
        if data_source not in found.data_sources:
            raise Refused(404, f"storage connector {data_source} was not found")
        return listed(data_source)

    found.databases = databases  # type: ignore[method-assign]
    monkeypatch.setattr(feature_groups, "configured_feature_store", lambda: found)
    monkeypatch.delenv("ONTOLOGY_OWN_TABLES", raising=False)
    return found


@pytest.fixture
def client(
    monkeypatch: pytest.MonkeyPatch, system: Path, store: FakeFeatureStore
) -> TestClient:
    monkeypatch.setenv(identity.KEY_ENV, KEY)
    monkeypatch.delenv("ONTOLOGY_DEV_USER", raising=False)
    roles = {OWNER: "admin", SCIENTIST: "editor", OBSERVER: "reader"}
    monkeypatch.setattr(identity.member_roles, "role", roles.get)
    monkeypatch.setattr(module, "list_catalog_sources", lambda: [])
    app = FastAPI(dependencies=[Depends(authz.authorize)])
    app.add_middleware(authz.IdentityMiddleware)
    app.include_router(module.router, prefix="/api")
    return TestClient(app)


def _stored(system: Path) -> list[dict[str, Any]]:
    return yaml.safe_load((system / "ontology.yaml").read_text())["sources"]


def _runs(api: FakeJobApi) -> int:
    return len(api.jobs[INGEST].executions)


def test_each_source_says_what_the_next_ingest_does_about_it(
    client: TestClient, system: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def named(document: dict[str, Any]) -> None:
        document["sources"] = [
            SALES,
            {"data_source": "online", "tables": "all"},
            {"data_source": "crm_pg", "database": "crm", "tables": "all"},
        ]

    ontology_yaml.update(named)
    every = {"feature_groups": "all", "exclude": [], "implied_by": "online"}
    held = [
        {
            "database_name": "fs",
            "schema": "feature_groups",
            "tables": 3,
            "source": every,
        },
        {
            "database_name": "fs",
            "schema": "old_pg",
            "tables": 4,
            "source": {"data_source": "old_pg", "tables": "all", "database": None},
        },
        {
            "database_name": "fs",
            "schema": "online",
            "tables": 0,
            "source": {"data_source": "online", "tables": "all", "database": None},
        },
        {
            "database_name": "fs",
            "schema": "sales_mysql",
            "tables": 1,
            "source": {**SALES, "tables": ["sales_orders"], "database": None},
        },
    ]
    monkeypatch.setattr(module, "list_catalog_sources", lambda: held)

    rows = client.get("/api/sources", headers=_signed(OBSERVER)).json()

    assert [(row["schema"], row["state"], row["tables"]) for row in rows] == [
        ("feature_groups", "ingested", 3),
        ("old_pg", "removed", 4),
        ("online", "ingested", 0),
        ("sales_mysql", "changed", 1),
        ("crm_pg", "added", 0),
    ]
    by_schema = {row["schema"]: row for row in rows}
    assert by_schema["feature_groups"]["configured"] is None
    assert by_schema["old_pg"]["configured"] is None
    assert by_schema["sales_mysql"]["source"]["tables"] == ["sales_orders"]
    assert by_schema["sales_mysql"]["configured"] == {**SALES, "database": None}
    added = {"data_source": "crm_pg", "tables": "all", "database": "crm"}
    assert by_schema["crm_pg"] == {
        "schema": "crm_pg",
        "database_name": None,
        "tables": 0,
        "source": added,
        "configured": added,
        "state": "added",
    }

    def dropped(document: dict[str, Any]) -> None:
        document["sources"] = [SALES]

    ontology_yaml.update(dropped)
    rows = client.get("/api/sources", headers=_signed(OBSERVER)).json()
    assert {row["schema"]: row["state"] for row in rows} == {
        "feature_groups": "removed",
        "old_pg": "removed",
        "online": "removed",
        "sales_mysql": "changed",
    }


def test_every_member_lists_the_sources_and_only_a_data_owner_changes_them(
    client: TestClient, system: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = job_api(monkeypatch, ingest_job())
    before = (system / "ontology.yaml").read_text()
    crm = {"data_source": "crm_pg", "database": "crm", "tables": ["contacts"]}

    for member in (SCIENTIST, OBSERVER):
        headers = _signed(member)
        assert client.get("/api/sources", headers=headers).status_code == 200
        refused = [
            client.get(
                "/api/sources/available/tables?data_source=crm_pg", headers=headers
            ),
            client.get("/api/sources/available/feature-groups", headers=headers),
            client.post("/api/sources", json=crm, headers=headers),
            client.put("/api/sources", json=SALES, headers=headers),
            client.delete("/api/sources?schema=feature_groups", headers=headers),
            client.post("/api/sources/ingest", headers=headers),
        ]
        assert [response.status_code for response in refused] == [403] * 6

    assert (system / "ontology.yaml").read_text() == before
    assert _runs(api) == 0


def test_a_data_source_is_added_with_its_tables_and_the_ingest_job_started(
    client: TestClient, system: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = job_api(monkeypatch, ingest_job())
    crm = {
        "data_source": "crm_pg",
        "database": "crm",
        "tables": ["public.accounts", "contacts"],
    }

    added = client.post("/api/sources", json=crm, headers=_signed(OWNER))

    assert added.status_code == 200, added.text
    assert added.json() == {
        "sources": [SALES, crm, PICKED],
        "ingest": {"started": True, "running": True, "error": None},
    }
    assert _stored(system) == [SALES, PICKED, crm]
    assert _runs(api) == 1
    # The job's own arguments, so no --source: a run for one source removes none.
    assert api.jobs[INGEST].executions[0].args is None

    again = client.post("/api/sources", json=crm, headers=_signed(OWNER))
    assert again.status_code == 409
    assert "already names the source crm_pg" in again.json()["detail"]
    assert _stored(system) == [SALES, PICKED, crm]
    assert _runs(api) == 1


def test_every_table_of_a_database_is_added_less_what_is_left_out(
    client: TestClient, system: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_api(monkeypatch, ingest_job())

    def unpicked(document: dict[str, Any]) -> None:
        document["sources"] = [SALES]

    ontology_yaml.update(unpicked)
    every = {"feature_groups": "all", "exclude": ["tmp_*", " scratch "]}

    added = client.post("/api/sources", json=every, headers=_signed(OWNER))

    assert added.status_code == 200, added.text
    written = {"feature_groups": "all", "exclude": ["tmp_*", "scratch"]}
    assert _stored(system) == [SALES, written]

    audit = {"data_source": "crm_pg", "database": "audit"}
    added = client.post("/api/sources", json=audit, headers=_signed(OWNER))
    assert added.status_code == 200, added.text
    assert _stored(system)[-1] == {**audit, "tables": "all"}


@pytest.mark.parametrize(
    ("body", "status", "reason"),
    [
        ({"data_source": "hr_oracle"}, 404, "Hopsworks lists no data source hr_oracle"),
        (
            {"data_source": "crm_pg", "database": "sales"},
            422,
            "lists no database sales: it lists crm, audit",
        ),
        ({"data_source": "crm_pg"}, 422, "give the source a database"),
        (
            {"data_source": "crm_pg", "database": "crm", "tables": ["orders"]},
            422,
            "table orders fits 0 tables of crm_pg",
        ),
        (
            {"data_source": "crm_pg", "database": "crm", "tables": ["accounts"]},
            422,
            "name it as <schema>.<table>",
        ),
        (
            {"data_source": "crm_pg", "database": "crm", "tables": []},
            422,
            "Choose at least one table",
        ),
        (
            {
                "data_source": "crm_pg",
                "database": "crm",
                "tables": ["contacts"],
                "exclude": ["tmp_*"],
            },
            422,
            "exclude goes with tables: all",
        ),
        (
            {"data_source": "crm_pg", "database": "audit", "exclude": [" "]},
            422,
            "exclude holds an empty name",
        ),
        ({"data_source": "crm_pg", "schemas": ["public"]}, 422, None),
        ({}, 422, None),
    ],
)
def test_an_entry_the_ingest_job_would_stop_on_is_refused_and_nothing_written(
    client: TestClient,
    system: Path,
    monkeypatch: pytest.MonkeyPatch,
    body: dict[str, Any],
    status: int,
    reason: str | None,
) -> None:
    api = job_api(monkeypatch, ingest_job())
    before = (system / "ontology.yaml").read_text()

    refused = client.post("/api/sources", json=body, headers=_signed(OWNER))

    assert refused.status_code == status, refused.text
    if reason is not None:
        assert reason in refused.json()["detail"]
    assert (system / "ontology.yaml").read_text() == before
    assert _runs(api) == 0


def test_a_feature_group_the_feature_store_lacks_is_not_picked(
    client: TestClient, system: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_api(monkeypatch, ingest_job())
    before = _stored(system)

    for picked, reason in [
        ([{"name": "clicks", "version": 3}], "no feature group clicks version 3"),
        ([], "Pick at least one feature group"),
    ]:
        refused = client.put(
            "/api/sources", json={"feature_groups": picked}, headers=_signed(OWNER)
        )
        assert refused.status_code == 422, refused.text
        assert reason in refused.json()["detail"]
    assert _stored(system) == before


def test_a_failing_hopsworks_is_not_taken_for_a_missing_data_source(
    client: TestClient, store: FakeFeatureStore
) -> None:
    def failing(data_source: str) -> list[str]:
        raise Refused(500, "the data source did not answer")

    store.databases = failing  # type: ignore[method-assign]

    refused = client.post(
        "/api/sources", json={"data_source": "crm_pg"}, headers=_signed(OWNER)
    )

    assert refused.status_code == 502
    assert "the data source did not answer" in refused.json()["detail"]


def test_the_tables_of_a_source_are_changed_in_its_place(
    client: TestClient, system: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = job_api(monkeypatch, ingest_job())
    chosen = {"data_source": "sales_mysql", "tables": ["sales_orders", "tmp_load"]}

    changed = client.put("/api/sources", json=chosen, headers=_signed(OWNER))

    assert changed.status_code == 200, changed.text
    assert changed.json()["ingest"] == {
        "started": True,
        "running": True,
        "error": None,
    }
    assert _stored(system) == [chosen, PICKED]

    every = {"data_source": "sales_mysql", "tables": "all", "exclude": ["tmp_*"]}
    changed = client.put("/api/sources", json=every, headers=_signed(OWNER))
    assert changed.status_code == 200, changed.text
    # The run started above read ontology.yaml before this change.
    assert changed.json()["ingest"] == {
        "started": False,
        "running": True,
        "error": None,
    }
    assert _stored(system) == [every, PICKED]
    assert _runs(api) == 1

    picked = {
        "feature_groups": [
            {"name": "clicks", "version": 1},
            {"name": "web_events", "version": 2},
            {"name": "clicks", "version": 1},
        ]
    }
    changed = client.put("/api/sources", json=picked, headers=_signed(OWNER))
    assert changed.status_code == 200, changed.text
    assert _stored(system) == [every, {"feature_groups": picked["feature_groups"][:2]}]

    unknown = client.put(
        "/api/sources",
        json={"data_source": "crm_pg", "database": "audit"},
        headers=_signed(OWNER),
    )
    assert unknown.status_code == 404
    assert "names no source crm_pg" in unknown.json()["detail"]


def test_a_source_is_removed_but_never_the_only_one(
    client: TestClient, system: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = job_api(monkeypatch, ingest_job())

    missing = client.delete("/api/sources?schema=crm_pg", headers=_signed(OWNER))
    assert missing.status_code == 404
    assert _runs(api) == 0

    removed = client.delete(
        "/api/sources?schema=feature_groups", headers=_signed(OWNER)
    )
    assert removed.status_code == 200, removed.text
    assert removed.json() == {
        "sources": [SALES],
        "ingest": {"started": True, "running": True, "error": None},
    }
    assert _stored(system) == [SALES]

    only = client.delete("/api/sources?schema=sales_mysql", headers=_signed(OWNER))
    assert only.status_code == 409
    assert "the system's only source" in only.json()["detail"]
    assert _stored(system) == [SALES]
    assert _runs(api) == 1


def test_a_change_meeting_another_edit_is_refused(
    client: TestClient, system: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = job_api(monkeypatch, ingest_job())
    path = system / "ontology.yaml"
    before = path.read_text()
    reads: list[int] = []

    def changing(found: Path) -> str:
        reads.append(1)
        return before + f"# edit {len(reads)}\n"

    monkeypatch.setattr(ontology_yaml, "text", changing)

    busy = client.delete("/api/sources?schema=feature_groups", headers=_signed(OWNER))

    assert busy.status_code == 409
    assert "kept changing" in busy.json()["detail"]
    assert path.read_text() == before
    assert _runs(api) == 0


def test_a_change_stays_when_the_ingest_job_cannot_be_started(
    client: TestClient, system: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_api(monkeypatch)

    removed = client.delete(
        "/api/sources?schema=feature_groups", headers=_signed(OWNER)
    )

    assert removed.status_code == 200, removed.text
    ingest = removed.json()["ingest"]
    assert (ingest["started"], ingest["running"]) == (False, False)
    assert "has no ingest job" in ingest["error"]
    assert _stored(system) == [SALES]


def test_the_ingest_job_is_started_on_request_unless_one_runs_or_it_is_anothers(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = job_api(monkeypatch, ingest_job())

    first = client.post("/api/sources/ingest", headers=_signed(OWNER))
    second = client.post("/api/sources/ingest", headers=_signed(OWNER))

    assert first.json() == {"ingest": {"started": True, "running": True, "error": None}}
    assert second.json() == {
        "ingest": {"started": False, "running": True, "error": None}
    }
    assert _runs(api) == 1

    foreign = FakeJob(
        INGEST, {"appPath": "/Projects/sales/Resources/etl.py", "defaultArgs": ""}
    )
    api = job_api(monkeypatch, foreign)
    refused = client.post("/api/sources/ingest", headers=_signed(OWNER)).json()
    assert (refused["ingest"]["started"], refused["ingest"]["running"]) == (
        False,
        False,
    )
    assert "not this system's ingest job" in refused["ingest"]["error"]
    assert foreign.executions == []


def test_a_data_source_offers_its_databases_and_tables_with_what_is_selected(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def offered(query: str) -> Any:
        return client.get(
            f"/api/sources/available/tables?{query}", headers=_signed(OWNER)
        )

    sales = offered("data_source=sales_mysql").json()
    assert (sales["databases"], sales["database"]) == (["sales"], "sales")
    assert [(table["name"], table["selected"]) for table in sales["tables"]] == [
        ("sales_order_lines", True),
        ("sales_orders", True),
        ("tmp_load", False),
    ]

    crm = offered("data_source=crm_pg").json()
    assert crm == {
        "data_source": "crm_pg",
        "databases": ["crm", "audit"],
        "database": None,
        "tables": [],
        "unlisted": [],
    }
    crm = offered("data_source=crm_pg&database=crm").json()
    assert crm["tables"] == [
        {"name": "archive.accounts", "schema": "archive", "selected": False},
        {"name": "contacts", "schema": "public", "selected": False},
        {"name": "public.accounts", "schema": "public", "selected": False},
    ]

    def spanning(document: dict[str, Any]) -> None:
        document["sources"] = [
            {"data_source": "crm_pg", "tables": ["public.contacts", "events", "old"]}
        ]

    ontology_yaml.update(spanning)
    crm = offered("data_source=crm_pg&database=crm").json()
    assert [table["name"] for table in crm["tables"] if table["selected"]] == [
        "contacts"
    ]
    assert crm["unlisted"] == ["events", "old"]

    assert offered("data_source=hr_oracle").status_code == 404
    assert offered("data_source=crm_pg&database=sales").status_code == 422

    monkeypatch.setenv("ONTOLOGY_OWN_TABLES", "^tmp_")
    sales = offered("data_source=sales_mysql").json()
    assert [table["name"] for table in sales["tables"]] == [
        "sales_order_lines",
        "sales_orders",
    ]


def test_every_table_selected_leaves_out_what_the_entry_excludes(
    client: TestClient,
) -> None:
    def every(document: dict[str, Any]) -> None:
        document["sources"] = [
            {"data_source": "sales_mysql", "tables": "all", "exclude": ["tmp_*"]},
            {"feature_groups": "all", "exclude": ["click*"]},
        ]

    ontology_yaml.update(every)

    sales = client.get(
        "/api/sources/available/tables?data_source=sales_mysql",
        headers=_signed(OWNER),
    ).json()
    groups = client.get(
        "/api/sources/available/feature-groups", headers=_signed(OWNER)
    ).json()

    assert {table["name"]: table["selected"] for table in sales["tables"]} == {
        "sales_order_lines": True,
        "sales_orders": True,
        "tmp_load": False,
    }
    assert {group["name"]: group["selected"] for group in groups["feature_groups"]} == {
        "clicks": False,
        "web_events": True,
    }


def test_the_feature_groups_are_offered_with_what_is_picked(
    client: TestClient,
) -> None:
    offered = client.get(
        "/api/sources/available/feature-groups", headers=_signed(OWNER)
    )

    assert offered.json() == {
        "feature_groups": [
            {"name": "clicks", "version": 1, "kind": "cached", "selected": False},
            {"name": "web_events", "version": 2, "kind": "cached", "selected": True},
        ]
    }
