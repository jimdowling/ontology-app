# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""The suggestion routes, behind the app's identity check and the route
permissions it ships: against the session's store, and against a graph
service of the test's own for what one bulk write publishes."""

from __future__ import annotations

import hashlib
import hmac
import os
import time
import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from auto_ontology.server.models import SourceSemanticQuery
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from auto_ontology.dal import custom_analyses as ca
from auto_ontology.hopsworks import identity
from auto_ontology.server import authz, graph_binding
from auto_ontology.server.custom_analyses import router as module
from auto_ontology.store import history
from auto_ontology.store import lease as leases
from auto_ontology.store.testing import AppGraph

KEY = "app-secret"
SYSTEM = "sales-ontology"
SEMANTIC_PROJECT = "sales_ontology"


def _signed(username: str) -> dict[str, str]:
    now = int(time.time())
    signature = hmac.new(
        KEY.encode(), f"{username}\n{now}".encode(), hashlib.sha256
    ).hexdigest()
    return {
        "X-Hopsworks-User": username,
        "X-Hopsworks-User-Time": str(now),
        "X-Hopsworks-User-Signature": signature,
    }


# The app refuses a signature older than a few minutes, so each request signs
# anew rather than reusing headers made when the module was imported.
OWNER, SCIENTIST, OBSERVER = "owner", "scientist", "observer"


class Jobs:
    """Records the job starts; ``result`` is what a start returns or raises."""

    def __init__(self) -> None:
        self.started: list[tuple[str, str | None]] = []
        self.result: bool | Exception = True

    def __call__(self, step: str, args: str | None = None) -> bool:
        self.started.append((step, args))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class Project:
    def __init__(
        self, rows: list[dict[str, Any]] | Exception, build: int | None = 7
    ) -> None:
        self.rows = rows
        self.build = build
        self.asked: list[dict[str, Any]] = []

    def query(self, **request: Any) -> list[dict[str, Any]]:
        self.asked.append(request)
        if isinstance(self.rows, Exception):
            raise self.rows
        return self.rows

    def serving(self) -> SimpleNamespace:
        if self.build is None:
            raise RuntimeError("no valid build")
        return SimpleNamespace(build_id=self.build, stale=False)


@pytest.fixture(autouse=True)
def require_store() -> None:
    if not os.environ.get("MYSQL_USER"):
        pytest.skip("MYSQL_* not set")


@pytest.fixture
def database() -> str:
    return f"retail_{uuid.uuid4().hex[:8]}"


@pytest.fixture
def jobs(monkeypatch: pytest.MonkeyPatch) -> Jobs:
    from auto_ontology.hopsworks import jobs as hopsworks_jobs

    found = Jobs()
    monkeypatch.setattr(hopsworks_jobs, "start_pipeline_job", found)
    return found


@pytest.fixture
def vectors(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, list[str]]]:
    seen: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(
        module, "_update_vectors", lambda found: seen.append(("refresh", found))
    )
    return seen


@pytest.fixture
def projects(monkeypatch: pytest.MonkeyPatch) -> dict[str, Project]:
    from auto_ontology.hopsworks import client, config

    found: dict[str, Project] = {}
    layer = SimpleNamespace(get_project=found.get)
    monkeypatch.setattr(
        client, "login", lambda: SimpleNamespace(get_semantic_layer_api=lambda: layer)
    )
    monkeypatch.setattr(
        config,
        "load",
        lambda: SimpleNamespace(
            name=SYSTEM, semantic_project=SimpleNamespace(name=SEMANTIC_PROJECT)
        ),
    )
    return found


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv(identity.KEY_ENV, KEY)
    monkeypatch.delenv("ONTOLOGY_DEV_USER", raising=False)
    roles = {"owner": "admin", "scientist": "editor", "observer": "reader"}
    monkeypatch.setattr(identity.member_roles, "role", roles.get)
    app = FastAPI(dependencies=[Depends(authz.authorize)])
    app.add_middleware(authz.IdentityMiddleware)
    app.include_router(module.router, prefix="/api")
    return TestClient(app)


def _suggest(database: str, name: str = "by_country") -> dict[str, Any]:
    return ca.insert_suggestion(
        f"Revenue by country {name} {database}",
        "Where the money comes from.",
        {
            "database": database,
            "name": name,
            "question": "Revenue by country?",
            "metrics": ["total_revenue"],
            "group_by": ["customer_id__country"],
            "where": [],
            "order_by": [],
            "limit": None,
            "why": "Where the money comes from.",
            "source": "model",
            "model": "m",
        },
    )


def test_members_who_chat_list_a_databases_suggestions(
    client: TestClient, database: str
) -> None:
    first = _suggest(database, "a")
    second = _suggest(database, "b")
    ca.set_suggestion_state(second["id"], "certified")
    _suggest(f"{database}_other")

    for caller in (OWNER, SCIENTIST):
        response = client.get(
            "/api/custom-analyses/suggestions",
            params={"database": database},
            headers=_signed(caller),
        )
        assert response.status_code == 200
        assert [row["id"] for row in response.json()["data"]] == [
            first["id"],
            second["id"],
        ]
    certified = client.get(
        "/api/custom-analyses/suggestions",
        params={"database": database, "state": "certified,rejected"},
        headers=_signed(SCIENTIST),
    ).json()
    assert [row["id"] for row in certified["data"]] == [second["id"]]
    assert certified["count"] == 1


def test_an_observer_cannot_list_certify_reject_or_run(
    client: TestClient, database: str, jobs: Jobs
) -> None:
    row = _suggest(database)

    assert (
        client.get(
            "/api/custom-analyses/suggestions", headers=_signed(OBSERVER)
        ).status_code
        == 403
    )
    for action in ("certify", "reject", "run"):
        response = client.post(
            f"/api/custom-analyses/{row['id']}/{action}", headers=_signed(OBSERVER)
        )
        assert response.status_code == 403, action
    assert ca.get_suggestion(row["id"])["state"] == "suggested"
    assert jobs.started == []


def test_certifying_embeds_it_and_starts_the_publication(
    client: TestClient, database: str, jobs: Jobs, vectors: list
) -> None:
    row = _suggest(database)

    response = client.post(
        f"/api/custom-analyses/{row['id']}/certify", headers=_signed(SCIENTIST)
    )

    assert response.status_code == 200
    body = response.json()["data"]
    assert body["analysis"]["state"] == "certified"
    assert body["publication"] == module.STARTED
    assert ca.get_suggestion(row["id"])["state"] == "certified"
    assert vectors == [("refresh", [row["id"]])]
    assert jobs.started == [("compile", "--publish-only")]


@pytest.mark.parametrize(
    ("result", "publication"),
    [(False, module.JOB_ACTIVE), (RuntimeError("401"), module.NOT_STARTED)],
)
def test_rejecting_removes_its_vector_and_says_how_publication_went(
    client: TestClient,
    database: str,
    jobs: Jobs,
    vectors: list,
    result: bool | Exception,
    publication: str,
) -> None:
    row = _suggest(database)
    jobs.result = result

    response = client.post(
        f"/api/custom-analyses/{row['id']}/reject", headers=_signed(OWNER)
    )

    assert response.status_code == 200
    assert response.json()["data"]["publication"] == publication
    assert ca.get_suggestion(row["id"])["state"] == "rejected"
    assert vectors == [("refresh", [row["id"]])]


def test_only_a_suggestion_is_certified(
    client: TestClient, jobs: Jobs, vectors: list
) -> None:
    missing = str(uuid.uuid4())

    response = client.post(
        f"/api/custom-analyses/{missing}/certify", headers=_signed(OWNER)
    )

    assert response.status_code == 404
    assert (jobs.started, vectors) == ([], [])


def test_running_one_returns_its_saved_querys_rows(
    client: TestClient, database: str, projects: dict[str, Project], monkeypatch
) -> None:
    monkeypatch.setattr(module, "MAX_ROWS", 2)
    row = _suggest(database)
    name = SEMANTIC_PROJECT
    project = projects[name] = Project(
        [{"country": "SE", "total_revenue": 3}, {"country": "DE", "total_revenue": 2}]
        + [{"country": "FR", "total_revenue": 1}]
    )

    response = client.post(
        f"/api/custom-analyses/{row['id']}/run", headers=_signed(SCIENTIST)
    )

    assert response.status_code == 200
    data = response.json()["data"]
    sources = data.pop("sources")
    assert data == {
        "semantic_project": name,
        "saved_query": "by_country",
        "columns": ["country", "total_revenue"],
        "rows": [
            {"country": "SE", "total_revenue": 3},
            {"country": "DE", "total_revenue": 2},
        ],
        "truncated": True,
    }
    assert project.asked == [{"saved_query": "by_country", "dataframe_type": "python"}]
    assert sources["question"] == "Revenue by country?"
    assert sources["semantic_query"] == SourceSemanticQuery(
        project=name, saved_query="by_country", build=7
    ).model_dump(mode="json")
    assert "statements" not in sources and "analyses_used" not in sources
    assert set(sources["models"].values()) == {None}
    assert sources["started_at"] <= sources["finished_at"]


def test_a_run_whose_build_cannot_be_read_still_names_its_project(
    client: TestClient, database: str, projects: dict[str, Project]
) -> None:
    row = _suggest(database)
    name = SEMANTIC_PROJECT
    projects[name] = Project([{"country": "SE", "total_revenue": 3}], build=None)

    response = client.post(
        f"/api/custom-analyses/{row['id']}/run", headers=_signed(SCIENTIST)
    )

    assert response.status_code == 200
    assert response.json()["data"]["sources"]["semantic_query"] == SourceSemanticQuery(
        project=name, saved_query="by_country"
    ).model_dump(mode="json")


def test_running_one_fails_plainly(
    client: TestClient, database: str, projects: dict[str, Project]
) -> None:
    row = _suggest(database)
    url = f"/api/custom-analyses/{row['id']}/run"

    assert client.post(url, headers=_signed(SCIENTIST)).status_code == 404

    projects[SEMANTIC_PROJECT] = Project(RuntimeError("Trino down"))
    failed = client.post(url, headers=_signed(SCIENTIST))
    assert failed.status_code == 502
    assert "Trino down" in failed.json()["detail"]

    ca.set_suggestion_state(row["id"], "rejected")
    assert client.post(url, headers=_signed(SCIENTIST)).status_code == 409


# ---------------------------------------------------------------------------
# Many at once
# ---------------------------------------------------------------------------


def _bulk(client: TestClient, action: str, ids: list[str], who: str = SCIENTIST) -> Any:
    return client.post(
        "/api/custom-analyses/bulk",
        json={"action": action, "ids": ids},
        headers=_signed(who),
    )


def test_an_observer_cannot_decide_many(
    client: TestClient, database: str, jobs: Jobs, vectors: list
) -> None:
    row = _suggest(database)

    assert _bulk(client, "certify", [row["id"]], who=OBSERVER).status_code == 403
    assert ca.get_suggestion(row["id"])["state"] == "suggested"
    assert (jobs.started, vectors) == ([], [])


def test_certifying_many_answers_each_id_and_publishes_once(
    client: TestClient, database: str, jobs: Jobs, vectors: list
) -> None:
    first, second = _suggest(database, "a"), _suggest(database, "b")
    missing = str(uuid.uuid4())

    answer = _bulk(
        client, "certify", [second["id"], missing, first["id"], second["id"]]
    )

    assert answer.status_code == 200, answer.text
    data = answer.json()["data"]
    assert [(row["id"], row["state"]) for row in data["done"]] == [
        (second["id"], "certified"),
        (first["id"], "certified"),
    ]
    assert data["skipped"] == [{"id": missing, "reason": module.NOT_A_SUGGESTION}]
    assert data["publication"] == module.STARTED
    assert {ca.get_suggestion(row["id"])["state"] for row in (first, second)} == {
        "certified"
    }
    assert [sorted(ids) for _, ids in vectors] == [sorted([first["id"], second["id"]])]
    assert jobs.started == [("compile", "--publish-only")]


def test_a_mixed_batch_moves_only_what_is_not_yet_rejected(
    client: TestClient, database: str, jobs: Jobs, vectors: list
) -> None:
    certified, rejected = _suggest(database, "c"), _suggest(database, "r")
    waiting = _suggest(database, "w")
    ca.set_suggestion_state(certified["id"], "certified")
    ca.set_suggestion_state(rejected["id"], "rejected")
    missing = str(uuid.uuid4())

    answer = _bulk(
        client,
        "reject",
        [certified["id"], rejected["id"], missing, waiting["id"]],
        who=OWNER,
    )

    assert answer.status_code == 200, answer.text
    data = answer.json()["data"]
    assert [row["id"] for row in data["done"]] == [
        certified["id"],
        rejected["id"],
        waiting["id"],
    ]
    assert {row["state"] for row in data["done"]} == {"rejected"}
    assert [row["id"] for row in data["skipped"]] == [missing]
    assert [sorted(ids) for _, ids in vectors] == [
        sorted([certified["id"], waiting["id"]])
    ]
    assert jobs.started == [("compile", "--publish-only")]


@pytest.fixture
def published() -> Any:
    """Records the suggestions' states as published, as a publication that
    succeeded records them, and forgets them after the test."""
    from auto_ontology.dal import schema as s
    from auto_ontology.dal.session import store

    yield lambda: ca.record_published(ca.suggestion_states_digest())
    store().query_write(
        s.configurations.delete().where(s.configurations.c.key == ca.PUBLISHED_KEY)
    )


def test_a_batch_that_changes_nothing_starts_no_publication(
    client: TestClient, database: str, jobs: Jobs, vectors: list, published: Any
) -> None:
    row = _suggest(database)
    ca.set_suggestion_state(row["id"], "certified")
    published()

    answer = _bulk(client, "certify", [row["id"], str(uuid.uuid4())])

    assert answer.status_code == 200, answer.text
    data = answer.json()["data"]
    assert [found["id"] for found in data["done"]] == [row["id"]]
    assert data["publication"] is None
    assert (jobs.started, vectors) == ([], [])


def test_a_batch_repeated_starts_the_publication_its_decisions_wait_for(
    client: TestClient, database: str, jobs: Jobs, vectors: list, published: Any
) -> None:
    rows = [_suggest(database, "a"), _suggest(database, "b")]
    ids = [row["id"] for row in rows]
    published()
    jobs.result = RuntimeError("the jobs service did not answer")

    first = _bulk(client, "reject", ids).json()["data"]
    assert first["publication"] == module.NOT_STARTED

    jobs.result = True
    again = _bulk(client, "reject", ids).json()["data"]
    assert [row["state"] for row in again["done"]] == ["rejected", "rejected"]
    assert again["publication"] == module.STARTED
    assert len(jobs.started) == 2
    assert [sorted(found) for _, found in vectors] == [sorted(ids)]

    # A single decision waits as a batch's does.
    ca.set_suggestion_state(ids[0], "certified")
    assert _bulk(client, "certify", ids[:1]).json()["data"]["publication"] == (
        module.STARTED
    )

    published()
    assert _bulk(client, "certify", ids[:1]).json()["data"]["publication"] is None
    assert len(jobs.started) == 3


def test_decisions_wait_until_a_publication_of_their_states_succeeds(
    database: str, published: Any
) -> None:
    assert ca.decisions_unpublished() is False
    row = _suggest(database)
    assert ca.decisions_unpublished() is True
    published()
    assert ca.decisions_unpublished() is False
    ca.set_suggestion_state(row["id"], "rejected")
    assert ca.decisions_unpublished() is True


@pytest.mark.parametrize(
    ("result", "publication"),
    [(False, module.JOB_ACTIVE), (RuntimeError("401"), module.NOT_STARTED)],
)
def test_a_batch_says_how_its_publication_went(
    client: TestClient,
    database: str,
    jobs: Jobs,
    vectors: list,
    result: bool | Exception,
    publication: str,
) -> None:
    rows = [_suggest(database, "a"), _suggest(database, "b")]
    jobs.result = result

    answer = _bulk(client, "certify", [row["id"] for row in rows])

    assert answer.status_code == 200, answer.text
    assert answer.json()["data"]["publication"] == publication
    assert len(jobs.started) == 1


def test_a_batch_is_bounded(
    client: TestClient, database: str, jobs: Jobs, vectors: list
) -> None:
    row = _suggest(database)

    assert _bulk(client, "remove", [row["id"]]).status_code == 422
    assert _bulk(client, "certify", []).status_code == 422
    too_many = [f"q{n}" for n in range(module.BULK_LIMIT + 1)]
    assert _bulk(client, "certify", too_many).status_code == 422
    assert ca.get_suggestion(row["id"])["state"] == "suggested"
    assert jobs.started == []


@pytest.fixture
def served(
    app_graph: AppGraph, monkeypatch: pytest.MonkeyPatch, database: str
) -> tuple[TestClient, list[str]]:
    """A client of an app with a graph service of the test's own, which holds
    three suggestions."""
    monkeypatch.setenv(identity.KEY_ENV, KEY)
    monkeypatch.delenv("ONTOLOGY_DEV_USER", raising=False)
    monkeypatch.setattr(identity.member_roles, "role", {SCIENTIST: "editor"}.get)
    app = FastAPI(
        dependencies=[
            Depends(authz.authorize),
            Depends(graph_binding.bind_graph, scope="function"),
        ]
    )
    app.add_middleware(authz.IdentityMiddleware)
    graph_binding.register_handlers(app)
    graph_binding.install(
        app, app_graph.service, lease_name=app_graph.lease_name, holder="app"
    )
    app.include_router(module.router, prefix="/api")
    with app_graph.seed():
        ids = [_suggest(database, name)["id"] for name in ("a", "b", "c")]
    return TestClient(app), ids


def _served_states(app_graph: AppGraph, ids: list[str]) -> list[str]:
    with app_graph.service.reading() as view:
        rows = view.read(
            "MATCH (ca:CustomAnalysis) WHERE ca.id IN $ids RETURN ca.state AS state",
            {"ids": ids},
        )
    return sorted(row["state"] for row in rows)


def test_a_batch_is_one_publication_of_the_ontology(
    served: tuple[TestClient, list[str]],
    app_graph: AppGraph,
    jobs: Jobs,
    vectors: list,
) -> None:
    client, ids = served
    before = history.head(app_graph.lineage.store).generation

    answer = _bulk(client, "certify", ids)

    assert answer.status_code == 200, answer.text
    assert history.head(app_graph.lineage.store).generation == before + 1
    assert _served_states(app_graph, ids) == ["certified"] * 3


def test_a_jobs_lease_refuses_the_batch(
    served: tuple[TestClient, list[str]],
    app_graph: AppGraph,
    jobs: Jobs,
    vectors: list,
) -> None:
    client, ids = served
    head = history.head(app_graph.lineage.store)

    with leases.held(app_graph.lease_name, "compile#3@job", poll_seconds=0.05):
        refused = _bulk(client, "reject", ids)

    assert refused.status_code == 423
    assert history.head(app_graph.lineage.store) == head
    assert _served_states(app_graph, ids) == ["suggested"] * 3
    assert jobs.started == []
