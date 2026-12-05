# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""``POST /api/graph/query`` and ``GET /api/graph/stores``: a member's
read-only Cypher on the served generation or the project's copy, through
the app's identity check, route permissions and graph binding."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import relate
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from auto_ontology.graph import reader
from auto_ontology.hopsworks import identity
from auto_ontology.server import authz, graph_binding
from auto_ontology.server.entities.tests.test_router import KEY, _signed
from auto_ontology.server.graph import query
from auto_ontology.server.graph import router as graph
from auto_ontology.store import context, history, project_copy
from auto_ontology.store.allowlist import ALLOWLIST
from auto_ontology.store.graph_schema import GRAPH_MODEL
from auto_ontology.store.testing import AppGraph

#: The system's owner, a Data owner who is not, and an Observer.
OWNER, ANNA, OLLE = "owner", "anna", "olle"


def _seed(app_graph: AppGraph) -> None:
    with app_graph.seed():
        context.graph().write(
            "CREATE (:Term {id: 't-order', name: 'Order', source: 'semantic',"
            " description: 'A customer order of the wwi order desk.'})"
            "-[:RELATED_TO {id: 'r1'}]->"
            "(:Term {id: 't-line', name: 'Order line', source: 'semantic'})"
        )
        context.graph().write(
            "CREATE (:Rule {id: 'rule-1', name: 'Credit hold', tag: 'PII'})"
        )


def _copy(app_graph: AppGraph, copies: Path, scratch: Path) -> Path:
    head = history.head(app_graph.lineage.store)
    built = project_copy.publish(
        app_graph.lineage.files.root / f"checkpoint-{head.id}",
        head,
        copies,
        ALLOWLIST,
        system=app_graph.lineage.system,
        model=GRAPH_MODEL,
        accepted=project_copy.accepted_in(app_graph.lineage.store),
        scratch=scratch,
    )
    assert built is not None
    return built


@pytest.fixture
def copies(tmp_path: Path) -> Path:
    return tmp_path / "copies"


@pytest.fixture
def app(
    app_graph: AppGraph, copies: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[FastAPI]:
    monkeypatch.setenv(identity.KEY_ENV, KEY)
    monkeypatch.setenv(identity.HOME_ENV, f"/hopsfs/Users/{OWNER}")
    monkeypatch.delenv("ONTOLOGY_DEV_USER", raising=False)
    roles = {OWNER: "admin", ANNA: "admin", OLLE: "reader"}
    monkeypatch.setattr(identity.member_roles, "role", roles.get)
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
    app.include_router(graph.router, prefix="/api")
    store = app_graph.lineage.store
    app.state.cypher_copies = query.CopyReaders(
        find=lambda: reader.project_copy(copies, store=store)
    )
    _seed(app_graph)
    yield app
    app.state.cypher_copies.close()


@pytest.fixture
def ask(app: FastAPI) -> Callable[..., Any]:
    client = TestClient(app)

    def asking(who: str, statement: str, **body: Any) -> Any:
        return client.post(
            "/api/graph/query", json={"query": statement, **body}, headers=_signed(who)
        )

    return asking


@pytest.fixture
def copied(app_graph: AppGraph, copies: Path, tmp_path: Path) -> Path:
    return _copy(app_graph, copies, tmp_path / "scratch")


COUNT_RULES = "MATCH (r:Rule) RETURN count(r) AS rules"


def test_the_owner_reads_the_served_generation(ask, app_graph: AppGraph) -> None:
    answer = ask(OWNER, "MATCH (t:Term) RETURN t.name, t.description ORDER BY t.name")

    assert answer.status_code == 200, answer.text
    body = answer.json()
    head = app_graph.service.head
    assert (body["store"], body["generation"], body["checkpoint_id"]) == (
        "graph",
        head.generation,
        head.id,
    )
    assert body["columns"] == ["t.name", "t.description"]
    assert body["rows"] == [
        ["Order", "A customer order of the wwi order desk."],
        ["Order line", None],
    ]
    assert body["truncated"] is False and body["ms"] >= 0
    assert ask(OWNER, COUNT_RULES).json()["rows"] == [[1]]


def test_every_other_member_reads_the_project_copy(
    ask, app_graph: AppGraph, copied: Path
) -> None:
    head = app_graph.service.head
    for who in (ANNA, OLLE):
        answer = ask(who, COUNT_RULES)
        assert answer.status_code == 200, answer.text
        body = answer.json()
        assert (body["store"], body["generation"], body["rows"]) == (
            "copy",
            head.generation,
            [[0]],
        )
        assert ask(who, "MATCH (t:Term) RETURN count(t) AS n").json()["rows"] == [[2]]

        refused = ask(who, COUNT_RULES, store="graph")
        assert refused.status_code == 403
        assert "project's copy" in refused.json()["detail"]

    owned = ask(OWNER, COUNT_RULES, store="copy").json()
    assert (owned["store"], owned["rows"]) == ("copy", [[0]])


def test_before_a_copy_is_built_a_member_is_told_so(ask) -> None:
    answer = ask(OLLE, COUNT_RULES)
    assert answer.status_code == 409
    assert "not built yet" in answer.json()["detail"]


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE (:Rule {id: 'rule-2'})",
        "MERGE (t:Term {id: 't-new', name: 'New', source: 'manual'}) RETURN t",
        "MATCH (t:Term {id: 't-order'}) SET t.name = 'Purchase' RETURN t",
        "MATCH (t:Term {id: 't-line'}) DETACH DELETE t",
    ],
)
def test_nothing_writes_on_either_store(
    ask, app_graph: AppGraph, copied: Path, statement: str
) -> None:
    head = history.head(app_graph.lineage.store)

    for who in (OWNER, ANNA):
        refused = ask(who, statement)
        assert refused.status_code == 400, refused.text
        assert "No write operations are allowed" in refused.json()["detail"]

    assert history.head(app_graph.lineage.store) == head
    names = ask(OWNER, "MATCH (t:Term) RETURN t.name AS name ORDER BY name").json()
    assert names["rows"] == [["Order"], ["Order line"]]
    assert ask(ANNA, "MATCH (t:Term) RETURN count(t) AS n").json()["rows"] == [[2]]


@pytest.mark.parametrize(
    ("statement", "says"),
    [
        ("LOAD CSV FROM 'file:///etc/hostname' AS line RETURN line", "LOAD CSV"),
        ("load  csv from 'file:///etc/hostname' as line return line", "LOAD CSV"),
        ("CALL db.createLabel('Secret')", "db.create"),
        ("MATCH (t:Term) RETURN t; MATCH (r:Rule) RETURN r", "syntax error"),
        ("MATCH (t:Term RETURN t", "syntax error"),
    ],
)
def test_a_refused_statement_answers_400_with_the_reason(
    ask, statement: str, says: str
) -> None:
    refused = ask(OWNER, statement)
    assert refused.status_code == 400
    assert says in refused.json()["detail"]


def test_one_trailing_semicolon_is_one_statement(ask) -> None:
    answer = ask(OWNER, "MATCH (t:Term) RETURN count(t) AS n;")
    assert answer.status_code == 200, answer.text
    assert answer.json()["rows"] == [[2]]


def test_parameters_are_passed(ask) -> None:
    answer = ask(
        OWNER,
        "MATCH (t:Term {name: $name}) RETURN t.id AS id",
        parameters={"name": "Order line"},
    )
    assert answer.json()["rows"] == [["t-line"]]


def test_the_rows_are_capped_and_the_cap_bounds_the_work(
    ask, monkeypatch: pytest.MonkeyPatch
) -> None:
    capped = ask(OWNER, "UNWIND range(1, 500) AS n RETURN n", limit=10).json()
    assert capped["rows"] == [[n] for n in range(1, 11)]
    assert capped["truncated"] is True

    own = ask(OWNER, "UNWIND range(1, 500) AS n RETURN n LIMIT 5").json()
    assert (len(own["rows"]), own["truncated"]) == (5, False)

    exact = ask(OWNER, "UNWIND range(1, 3) AS n RETURN n", limit=3).json()
    assert (len(exact["rows"]), exact["truncated"]) == (3, False)

    # Four million rows: materialised in full they run past this limit.
    monkeypatch.setattr(query, "TIMEOUT_SECONDS", 1.0)
    vast = ask(
        OWNER, "UNWIND range(1, 2000) AS a UNWIND range(1, 2000) AS b RETURN a, b"
    )
    assert vast.status_code == 200, vast.text
    assert (len(vast.json()["rows"]), vast.json()["truncated"]) == (200, True)

    for limit in (0, query.MAX_LIMIT + 1):
        assert ask(OWNER, "RETURN 1 AS n", limit=limit).status_code == 422


def test_relate_materialises_a_subquery_so_wrapping_bounds_nothing(
    tmp_path: Path,
) -> None:
    """Why the cap is a ``LIMIT`` appended and not the statement wrapped in
    ``CALL () { ... } RETURN * LIMIT n``: relate 1.5.0 builds the whole
    subquery first, and refuses one whose ``RETURN`` is not aliased."""
    relate.connect(str(tmp_path / "store")).close()
    db = relate.connect(str(tmp_path / "store"), read_only=True)
    try:
        vast = "UNWIND range(1, 2000) AS a UNWIND range(1, 2000) AS b RETURN a, b"
        with pytest.raises(relate.DataError, match="single value"):
            db.execute(f"CALL () {{ {vast} }} RETURN * LIMIT 3")
        assert len(db.execute(f"{vast}\nLIMIT 3").fetchall()) == 3
        with pytest.raises(relate.ProgrammingError, match="must be aliased"):
            db.execute("CALL () { UNWIND [1] AS n RETURN n + 1 } RETURN * LIMIT 3")
    finally:
        db.close()


def test_past_the_time_limit_the_statement_stops_and_the_reader_is_kept(
    ask, app_graph: AppGraph, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(query, "TIMEOUT_SECONDS", 0.2)
    slow = (
        "UNWIND range(1, 2000) AS a UNWIND range(1, 2000) AS b "
        "UNWIND range(1, 50) AS c RETURN count(*) AS n"
    )

    stopped = ask(OWNER, slow)

    assert stopped.status_code == 408, stopped.text
    assert "ran past 0.2 s" in stopped.json()["detail"]
    assert ask(OWNER, "MATCH (t:Term) RETURN count(t) AS n").json()["rows"] == [[2]]
    with app_graph.service.reading() as view:
        assert view.call(lambda db: db.statement_timeout) is None


def test_a_pod_runs_two_statements_at_once_and_one_on_the_graph_store(
    ask, copied: Path
) -> None:
    assert query._graph_slots.acquire(blocking=False)
    try:
        assert ask(OWNER, COUNT_RULES).status_code == 429
        assert ask(OWNER, COUNT_RULES, store="copy").status_code == 200
    finally:
        query._graph_slots.release()
    assert query._slots.acquire(blocking=False)
    assert query._slots.acquire(blocking=False)
    try:
        busy = ask(ANNA, COUNT_RULES)
        assert busy.status_code == 429
        assert "at once" in busy.json()["detail"]
    finally:
        query._slots.release()
        query._slots.release()
    assert ask(ANNA, COUNT_RULES).status_code == 200


def test_nodes_relationships_and_paths_come_back_as_json(ask) -> None:
    body = ask(
        OWNER,
        "MATCH p = (a:Term {id: 't-order'})-[r:RELATED_TO]->(b)"
        " RETURN a, r, p, date('2026-12-05') AS day",
    ).json()

    order, related, path, day = body["rows"][0]
    assert order["labels"] == ["Term"]
    assert (order["properties"]["id"], order["properties"]["name"]) == (
        "t-order",
        "Order",
    )
    assert (related["type"], related["properties"]["id"]) == ("RELATED_TO", "r1")
    assert [node["properties"]["id"] for node in path["nodes"]] == ["t-order", "t-line"]
    assert [link["type"] for link in path["relationships"]] == ["RELATED_TO"]
    assert day == "2026-12-05"


def test_a_long_value_is_cut(ask) -> None:
    body = ask(
        OWNER, "RETURN reduce(s = '', n IN range(1, 5000) | s + 'x') AS s"
    ).json()
    (cell,) = body["rows"][0]
    assert len(cell) == query.CELL_CHARACTERS + len("...")
    assert body["truncated"] is True


def test_the_stores_say_who_reads_what(
    app: FastAPI, app_graph: AppGraph, copies: Path, tmp_path: Path
) -> None:
    client = TestClient(app)
    head = app_graph.service.head

    owned = client.get("/api/graph/stores", headers=_signed(OWNER)).json()
    assert owned == {
        "owner": True,
        "stores": [
            {"store": "graph", "generation": head.generation, "checkpoint_id": head.id},
            {"store": "copy", "generation": None, "checkpoint_id": None},
        ],
    }

    _copy(app_graph, copies, tmp_path / "scratch")
    seen = client.get("/api/graph/stores", headers=_signed(OLLE)).json()
    assert seen == {
        "owner": False,
        "stores": [
            {"store": "copy", "generation": head.generation, "checkpoint_id": head.id}
        ],
    }


def test_a_newer_copy_replaces_the_one_open(
    app_graph: AppGraph, copies: Path, tmp_path: Path
) -> None:
    store = app_graph.lineage.store
    readers = query.CopyReaders(find=lambda: reader.project_copy(copies, store=store))
    _seed(app_graph)
    _copy(app_graph, copies, tmp_path / "scratch")
    try:
        with readers.reading() as (first, snapshot):
            with app_graph.seed("later"):
                context.graph().write(
                    "CREATE (:Term {id: 't-wave', name: 'Pick wave', source: 'manual'})"
                )
            _copy(app_graph, copies, tmp_path / "scratch-2")
            with readers.reading() as (second, newer):
                assert second.head.generation == first.head.generation + 1
                count = "MATCH (t:Term) RETURN count(t) AS n"
                assert newer.read(count) == [{"n": 3}]
            assert snapshot.read(count) == [{"n": 2}]
        with pytest.raises(Exception, match="not running|has ended"):
            snapshot.read(count)
    finally:
        readers.close()


def test_the_app_owner_is_the_member_whose_home_the_app_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(identity.HOME_ENV, "/hopsfs/Users/meb10000/")
    assert identity.app_owner() == "meb10000"
    monkeypatch.delenv(identity.HOME_ENV)
    assert identity.app_owner() is None
