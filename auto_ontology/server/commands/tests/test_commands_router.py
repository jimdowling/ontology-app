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
from auto_ontology.server.commands.previews import TTL_SECONDS, Gone, Preview, Previews
from auto_ontology.server.commands.tests import desk
from auto_ontology.server.commands.tests.test_commands_interpret import (
    processes,
    taxonomy,
)
from auto_ontology.server.entities.tests.test_router import KEY, _signed
from auto_ontology.store import history
from auto_ontology.store import lease as leases
from auto_ontology.store.testing import AppGraph

EDITOR, OTHER, READER = "editor", "other", "reader"


@pytest.fixture
def client(app_graph: AppGraph, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv(identity.KEY_ENV, KEY)
    monkeypatch.delenv("ONTOLOGY_DEV_USER", raising=False)
    roles = {EDITOR: "editor", OTHER: "editor", READER: "reader"}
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


def _apply(client: TestClient, tab: str, preview: str, who: str = EDITOR) -> Any:
    return client.post(
        "/api/commands/apply",
        json={"tab": tab, "preview": preview},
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
    assert "checks" not in body["operations"][0]
    every = {target["id"] for target in body["operations"][2]["targets"]}
    renamed = body["operations"][0]["targets"][0]["id"]
    assert renamed in every
    assert body["count"] == 1 + len(every)
    assert _generation(app_graph) == before

    applied = _apply(client, "processes", body["preview"])

    assert applied.status_code == 200, applied.text
    assert len(applied.json()["data"]["done"]) == 3
    assert _generation(app_graph) == before + 1
    with app_graph.service.reading() as view:
        (row,) = view.read(
            "MATCH (r:Role {name: 'Order picker'}) RETURN r.state AS state"
        )
    assert row["state"] == "certified"
    again = _apply(client, "processes", body["preview"])
    assert again.status_code == 409
    assert _generation(app_graph) == before + 1


def test_a_command_outside_the_set_answers_and_plans_nothing(
    client: TestClient, answers: Callable[[Any], None]
) -> None:
    answers(taxonomy(not_understood="deleting a Term"))

    body = _preview(client, "taxonomy", "delete the Term Order").json()

    assert body == {
        "answer": "I cannot do that: deleting a Term. Nothing was changed.",
        "preview": None,
        "operations": [],
        "count": 0,
    }


def test_a_reader_may_neither_preview_nor_apply(
    client: TestClient, answers: Callable[[Any], None]
) -> None:
    answers(taxonomy({"op": "certify_all"}))
    preview = _preview(client, "taxonomy", "certify all").json()

    assert _preview(client, "taxonomy", "certify all", who=READER).status_code == 403
    refused = _apply(client, "taxonomy", preview["preview"], who=READER)
    assert refused.status_code == 403


def test_only_a_preview_the_app_holds_for_the_member_and_view_is_applied(
    client: TestClient, app_graph: AppGraph, answers: Callable[[Any], None]
) -> None:
    answers(taxonomy({"op": "certify", "target": "term", "name": "Backorder"}))
    preview = _preview(client, "taxonomy", "certify Backorder").json()
    before = _generation(app_graph)

    for tab, held, who in (
        ("taxonomy", "never-made-by-this-app", EDITOR),
        ("taxonomy", preview["preview"], OTHER),
        ("processes", preview["preview"], EDITOR),
    ):
        refused = _apply(client, tab, held, who=who)
        assert refused.status_code == 409, (tab, who)
        assert "ask again" in refused.json()["detail"]
    forged = client.post(
        "/api/commands/apply",
        json={
            "tab": "taxonomy",
            "preview": preview["preview"],
            "operations": preview["operations"],
        },
        headers=_signed(EDITOR),
    )
    assert forged.status_code == 422
    assert _generation(app_graph) == before

    assert _apply(client, "taxonomy", preview["preview"]).status_code == 200


def test_a_preview_expires(client: TestClient, answers: Callable[[Any], None]) -> None:
    now = [1000.0]
    client.app.state.command_previews = Previews(clock=lambda: now[0])
    answers(taxonomy({"op": "certify", "target": "term", "name": "Backorder"}))
    preview = _preview(client, "taxonomy", "certify Backorder").json()["preview"]

    now[0] += TTL_SECONDS

    expired = _apply(client, "taxonomy", preview)
    assert expired.status_code == 409
    assert "15 minutes" in expired.json()["detail"]


def test_a_stale_preview_is_refused_and_dropped(
    client: TestClient, app_graph: AppGraph, answers: Callable[[Any], None]
) -> None:
    answers(taxonomy({"op": "certify", "target": "term", "name": "Backorder"}))
    preview = _preview(client, "taxonomy", "certify Backorder").json()["preview"]
    with app_graph.seed("meanwhile"):
        backorder = next(t["id"] for t in dal.terms() if t["name"] == "Backorder")
        dal.decide_nodes(dal.TERM, [backorder], "rejected", by="olle")
    before = _generation(app_graph)

    stale = _apply(client, "taxonomy", preview)

    assert stale.status_code == 409
    assert "Backorder changed since the preview" in stale.json()["detail"]
    assert _generation(app_graph) == before
    assert "not held any more" in _apply(client, "taxonomy", preview).json()["detail"]


def test_a_jobs_lease_refuses_the_apply_and_keeps_the_preview(
    client: TestClient, app_graph: AppGraph, answers: Callable[[Any], None]
) -> None:
    answers(taxonomy({"op": "certify_all"}))
    preview = _preview(client, "taxonomy", "certify all").json()["preview"]
    before = _generation(app_graph)

    with leases.held(app_graph.lease_name, "documents#4@job", poll_seconds=0.05):
        refused = _apply(client, "taxonomy", preview)

    assert refused.status_code == 423
    assert _generation(app_graph) == before
    assert _apply(client, "taxonomy", preview).status_code == 200


def test_the_previews_held_are_bounded_oldest_first() -> None:
    previews = Previews(held=2)
    made = [
        previews.keep(Preview("anna", "wwi", "taxonomy", f"command {n}", ()))
        for n in range(3)
    ]

    with pytest.raises(Gone):
        previews.get(made[0], member="anna", system="wwi", tab="taxonomy")
    assert previews.get(made[2], member="anna", system="wwi", tab="taxonomy")
    with pytest.raises(Gone):
        previews.get(made[2], member="anna", system="other", tab="taxonomy")
