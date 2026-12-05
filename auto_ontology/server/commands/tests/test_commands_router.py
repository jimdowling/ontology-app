# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""``POST /api/commands/interpret`` and ``/apply`` through the app's
identity check, route permissions and graph binding, on a graph service of
the test's own."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from auto_ontology.dal import commands as dal
from auto_ontology.hopsworks import identity
from auto_ontology.server import authz, graph_binding
from auto_ontology.server.commands import interpret
from auto_ontology.server.commands import router as commands
from auto_ontology.server.commands.tests import desk
from auto_ontology.server.commands.tests.test_commands_interpret import (
    processes,
    taxonomy,
)
from auto_ontology.server.entities.tests.test_router import KEY, _signed
from auto_ontology.store import history
from auto_ontology.store import lease as leases
from auto_ontology.store.testing import AppGraph

EDITOR, READER = "editor", "reader"


@pytest.fixture
def client(app_graph: AppGraph, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv(identity.KEY_ENV, KEY)
    monkeypatch.delenv("ONTOLOGY_DEV_USER", raising=False)
    roles = {EDITOR: "editor", READER: "reader"}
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
    app.include_router(commands.router, prefix="/api")
    with app_graph.seed():
        desk.write()
    return TestClient(app)


@pytest.fixture
def answers(monkeypatch: pytest.MonkeyPatch) -> Callable[[Any], None]:
    def answer(model: Any) -> None:
        monkeypatch.setattr(interpret, "_strong_model", model)

    return answer


def _generation(app_graph: AppGraph) -> int:
    return history.head(app_graph.lineage.store).generation


def _preview(client: TestClient, tab: str, command: str, who: str = EDITOR) -> Any:
    return client.post(
        "/api/commands/interpret",
        json={"tab": tab, "command": command},
        headers=_signed(who),
    )


def _apply(
    client: TestClient, tab: str, command: str, operations: list, who: str = EDITOR
) -> Any:
    return client.post(
        "/api/commands/apply",
        json={"tab": tab, "command": command, "operations": operations},
        headers=_signed(who),
    )


def test_a_preview_applied_is_one_generation(
    client: TestClient, app_graph: AppGraph, answers: Callable[[Any], None]
) -> None:
    answers(
        processes(
            {"op": "rename_role", "name": "Picker", "text": "Order picker"},
            {"op": "add_step", "process": "Picking", "text": "Seal the box."},
            {"op": "certify_all", "scope": "tab"},
        )
    )
    before = _generation(app_graph)

    preview = _preview(client, "processes", "rename picker, add a step, certify all")
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert [op["op"] for op in body["operations"]] == [
        "rename_role",
        "add_step",
        "certify_all",
    ]
    assert body["count"] == 2 + len(body["operations"][2]["targets"])
    assert _generation(app_graph) == before

    applied = _apply(client, "processes", "rename picker", body["operations"])

    assert applied.status_code == 200, applied.text
    assert len(applied.json()["data"]["done"]) == 3
    assert _generation(app_graph) == before + 1
    with app_graph.service.reading() as view:
        (row,) = view.read(
            "MATCH (r:Role {name: 'Order picker'}) RETURN r.state AS state"
        )
    assert row["state"] == "certified"


def test_a_command_outside_the_set_answers_and_plans_nothing(
    client: TestClient, answers: Callable[[Any], None]
) -> None:
    answers(taxonomy(not_understood="deleting a Term"))

    body = _preview(client, "taxonomy", "delete the Term Order").json()

    assert body == {
        "answer": "I cannot do that: deleting a Term. Nothing was changed.",
        "operations": [],
        "count": 0,
    }


def test_a_reader_may_neither_preview_nor_apply(
    client: TestClient, answers: Callable[[Any], None]
) -> None:
    answers(taxonomy({"op": "certify_all"}))
    preview = _preview(client, "taxonomy", "certify all").json()

    assert _preview(client, "taxonomy", "certify all", who=READER).status_code == 403
    refused = _apply(
        client, "taxonomy", "certify all", preview["operations"], who=READER
    )
    assert refused.status_code == 403


def test_a_stale_preview_and_a_forged_one_are_refused(
    client: TestClient, app_graph: AppGraph, answers: Callable[[Any], None]
) -> None:
    answers(taxonomy({"op": "certify", "target": "term", "name": "Backorder"}))
    operations = _preview(client, "taxonomy", "certify Backorder").json()["operations"]
    with app_graph.seed("meanwhile"):
        backorder = next(t["id"] for t in dal.terms() if t["name"] == "Backorder")
        dal.decide_nodes(dal.TERM, [backorder], "rejected", by="olle")
    before = _generation(app_graph)

    stale = _apply(client, "taxonomy", "certify Backorder", operations)

    assert stale.status_code == 409
    assert "Backorder changed since the preview" in stale.json()["detail"]
    assert _generation(app_graph) == before
    other_view = _apply(client, "processes", "certify", operations)
    assert other_view.status_code == 422


def test_a_jobs_lease_refuses_the_apply(
    client: TestClient, app_graph: AppGraph, answers: Callable[[Any], None]
) -> None:
    answers(taxonomy({"op": "certify_all"}))
    operations = _preview(client, "taxonomy", "certify all").json()["operations"]
    before = _generation(app_graph)

    with leases.held(app_graph.lease_name, "documents#4@job", poll_seconds=0.05):
        refused = _apply(client, "taxonomy", "certify all", operations)

    assert refused.status_code == 423
    assert _generation(app_graph) == before
