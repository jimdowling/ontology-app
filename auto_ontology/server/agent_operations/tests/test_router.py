# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""``POST /api/agent/operations`` through the app's identity check, route
permissions and graph binding, on the wwi order desk's handbook."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from auto_ontology.agent import link
from auto_ontology.dal import commands as dal
from auto_ontology.dal import settings as settings_dal
from auto_ontology.hopsworks import identity
from auto_ontology.server import authz, graph_binding
from auto_ontology.server.agent_chat import service as agent_chat
from auto_ontology.server.agent_operations import router as operations
from auto_ontology.server.commands.tests import desk
from auto_ontology.server.entities.tests.test_router import KEY, _signed
from auto_ontology.store import context, history
from auto_ontology.store.testing import AppGraph

AGENT_KEY = "ab" * 32
EDITOR, READER = "sara", "olle"


@pytest.fixture
def client(app_graph: AppGraph, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv(identity.KEY_ENV, KEY)
    monkeypatch.delenv("ONTOLOGY_DEV_USER", raising=False)
    monkeypatch.setattr(
        identity.member_roles, "role", {EDITOR: "editor", READER: "reader"}.get
    )
    monkeypatch.setattr(agent_chat, "key", lambda: AGENT_KEY)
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
    app.include_router(operations.router, prefix="/api")
    with app_graph.seed():
        desk.write()
    return TestClient(app)


def _changed(client: TestClient, who: str = EDITOR, **body: Any) -> Any:
    return client.post(
        "/api/agent/operations",
        json={"reason": "the member asked", **body},
        headers=link.sign(who, AGENT_KEY),
    )


def _generation(app_graph: AppGraph) -> int:
    return history.head(app_graph.lineage.store).generation


def _read(app_graph: AppGraph, read: Any) -> Any:
    with context.reading(app_graph.service):
        return read()


def test_the_agents_changes_are_one_generation(
    client: TestClient, app_graph: AppGraph
) -> None:
    before = _generation(app_graph)
    (backorder,) = [t for t in _read(app_graph, dal.terms) if t["name"] == "Backorder"]
    assert backorder["synonyms"], "the fixture's Backorder has other names to keep"

    written = _changed(
        client,
        terms=[{"op": "add_term", "name": "Short pick", "text": "A pick with gaps."}],
        processes=[
            {"op": "add_step", "process": "Picking", "text": "Seal the box."},
            {"op": "add_rule", "process": "Picking", "text": "Seal every box."},
        ],
        synonyms=[{"term": "restorder", "add": ["back order"]}],
        acronyms=[{"name": "SKU", "description": "Stock keeping unit."}],
    )

    assert written.status_code == 200, written.text
    data = written.json()["data"]
    assert data["skipped"] == []
    assert len(data["done"]) == 5
    assert data["generation"] == before + 1 == _generation(app_graph)
    terms = {t["name"]: t for t in _read(app_graph, dal.terms)}
    assert "Short pick" in terms
    assert terms["Backorder"]["synonyms"] == [*backorder["synonyms"], "back order"]
    assert _read(app_graph, lambda: settings_dal.find_acronym("SKU")) is not None
    (picking,) = [p for p in _read(app_graph, dal.processes) if p["name"] == "Picking"]
    assert picking["steps"][-1]["text"] == "Seal the box."


def test_a_name_that_matches_nothing_changes_nothing(
    client: TestClient, app_graph: AppGraph
) -> None:
    before = _generation(app_graph)

    refused = _changed(
        client,
        acronyms=[{"name": "SKU", "description": "Stock keeping unit."}],
        processes=[{"op": "add_step", "process": "Packing", "text": "Weigh it."}],
    )

    assert refused.status_code == 422, refused.text
    assert "Nothing was changed" in refused.json()["detail"]
    assert _generation(app_graph) == before
    assert _read(app_graph, lambda: settings_dal.find_acronym("SKU")) is None


def test_an_acronym_that_exists_changes_nothing(client: TestClient) -> None:
    assert _changed(client, acronyms=[{"name": "SKU", "description": "x"}]).is_success

    again = _changed(client, acronyms=[{"name": "SKU", "description": "y"}])

    assert again.status_code == 422
    assert "SKU" in again.json()["detail"]


def test_a_member_who_may_not_edit_changes_nothing_through_the_agent(
    client: TestClient,
) -> None:
    body = {"acronyms": [{"name": "SKU", "description": "Stock keeping unit."}]}

    assert _changed(client, READER, **body).status_code == 403
    by_proxy = client.post(
        "/api/agent/operations",
        json={"reason": "r", **body},
        headers=_signed(READER),
    )
    assert by_proxy.status_code == 403


def test_a_call_that_asks_nothing_is_refused(client: TestClient) -> None:
    assert _changed(client).status_code == 422


def test_other_names_are_added_beside_those_of_the_term_and_taken_by_name() -> None:
    edit = operations.Synonyms(
        term="Backorder", add=["back order", "Late line"], remove=["RESTORDER"]
    )

    assert edit.applied(["restorder", "late line"]) == ["late line", "back order"]
    with pytest.raises(ValidationError):
        operations.Synonyms(term="Backorder")
