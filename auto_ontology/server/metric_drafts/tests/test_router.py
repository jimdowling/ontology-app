# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""The draft routes (plan D43): only the asker reads and confirms a draft,
a confirmation names the hash chat showed, can be repeated, answers the
question and adds the answer to the conversation it was asked in; and both
routes are in the route tables."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from auto_ontology.dal import schema as s
from auto_ontology.dal.metric_drafts import insert_draft
from auto_ontology.hopsworks import identity
from auto_ontology.hopsworks.semantic_project import Project
from auto_ontology.retrieval.semantic_chat import drafts
from auto_ontology.retrieval.semantic_chat.drafts import Confirmer
from auto_ontology.retrieval.semantic_chat.tests.support import (
    FakeAsk,
    FakeClock,
    chat,
    draft,
    wwi_system,
)
from auto_ontology.server import authz, graph_binding
from auto_ontology.server.chat.conversation_dal import create_conversation
from auto_ontology.server.conversations import router as conversations
from auto_ontology.server.metric_drafts import router as drafts_router
from auto_ontology.store import lease

KEY = "app-secret"
ASKER, OTHER = "scientist", "other_scientist"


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


@pytest.fixture(autouse=True)
def require_store(chat_directory: Any) -> Iterator[None]:
    if not os.environ.get("MYSQL_USER"):
        pytest.skip("MYSQL_* not set")
    from auto_ontology.dal.session import store

    store().query_write(s.metric_drafts.delete())
    yield
    store().query_write(s.metric_drafts.delete())


@pytest.fixture
def system(monkeypatch: pytest.MonkeyPatch) -> Any:
    fake, _ = wwi_system()
    fake.rows = lambda request: [{"stock_value": 1234.5}]
    the_chat = chat(fake, FakeAsk([]))
    monkeypatch.setattr(
        drafts_router,
        "confirmer",
        lambda request: Confirmer(
            open_project=lambda: Project(fake),
            answer=the_chat.run_record,
            clock=FakeClock(),
            wait_seconds=0,
        ),
    )
    return fake


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv(identity.KEY_ENV, KEY)
    monkeypatch.delenv("ONTOLOGY_DEV_USER", raising=False)
    monkeypatch.setattr(
        identity.member_roles,
        "role",
        lambda user: "reader" if user == "reader" else "editor",
    )
    app = FastAPI(dependencies=[Depends(authz.authorize)])
    app.add_middleware(authz.IdentityMiddleware)
    app.include_router(drafts_router.router, prefix="/api")
    app.include_router(conversations.router, prefix="/api")
    return TestClient(app)


def _stored(conversation_id: str | None = None) -> dict[str, Any]:
    text = drafts.render(draft())
    return insert_draft(
        asker=ASKER,
        conversation_id=conversation_id,
        name="stock_value",
        definition=text,
        definition_hash=drafts.digest(text),
        words=drafts.words(draft()),
        question="What is the value of the stock on hand?",
        query={"metrics": ["stock_value"]},
    )


def _confirm(client: TestClient, row: dict[str, Any], user: str = ASKER) -> Any:
    return client.post(
        f"/api/metric-drafts/{row['id']}/confirm",
        json={"hash": row["definition_hash"]},
        headers=_signed(user),
    )


def test_only_the_asker_reads_a_draft(client: TestClient, system: Any) -> None:
    row = _stored()

    mine = client.get(f"/api/metric-drafts/{row['id']}", headers=_signed(ASKER))
    theirs = client.get(f"/api/metric-drafts/{row['id']}", headers=_signed(OTHER))

    assert mine.status_code == 200
    view = mine.json()["data"]["draft"]
    assert (view["name"], view["label"], view["state"]) == (
        "stock_value",
        "Stock value",
        "pending_confirmation",
    )
    assert view["hash"] == row["definition_hash"]
    assert mine.json()["data"]["answer"] is None
    assert theirs.status_code == 404


def test_a_confirmation_answers_and_adds_the_answer_to_the_conversation(
    client: TestClient, system: Any
) -> None:
    conversation = create_conversation(ASKER, "stock")
    row = _stored(conversation["id"])

    response = _confirm(client, row)

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["draft"]["state"] == "completed"
    assert json.loads(data["answer"]["sql_response_from_db"][0]) == [
        {"stock_value": 1234.5}
    ]
    assert data["answer"]["semantic_query"]["request"]["metrics"] == ["stock_value"]
    messages = client.get(
        f"/api/conversations/{conversation['id']}", headers=_signed(ASKER)
    ).json()["messages"]
    assert [m["role"] for m in messages] == ["assistant", "assistant"]
    assert messages[0]["sql_code"] == data["answer"]["sql_code"]
    assert messages[0]["semantic_query"]["request"]["metrics"] == ["stock_value"]
    assert json.loads(messages[1]["sql_response"]) == [{"stock_value": 1234.5}]

    again = _confirm(client, row)

    assert again.status_code == 200
    assert again.json()["data"]["draft"]["state"] == "completed"
    assert (
        len(
            client.get(
                f"/api/conversations/{conversation['id']}", headers=_signed(ASKER)
            ).json()["messages"]
        )
        == 2
    ), "a repeated confirmation adds nothing"


def test_a_confirmation_of_another_hash_or_member_is_refused(
    client: TestClient, system: Any
) -> None:
    row = _stored()

    other_hash = client.post(
        f"/api/metric-drafts/{row['id']}/confirm",
        json={"hash": "0" * 64},
        headers=_signed(ASKER),
    )
    other_member = _confirm(client, row, OTHER)
    unknown = client.post(
        f"/api/metric-drafts/{uuid.uuid4()}/confirm",
        json={"hash": row["definition_hash"]},
        headers=_signed(ASKER),
    )

    assert (other_hash.status_code, other_member.status_code, unknown.status_code) == (
        409,
        404,
        404,
    )
    assert not [c for c in system.calls if c[0] == "save_file"]


def test_while_another_draft_is_added_the_confirmation_says_when_to_retry(
    client: TestClient, system: Any
) -> None:
    row = _stored()

    with lease.held(drafts.LEASE, holder="another draft"):
        response = _confirm(client, row)

    assert response.status_code == 409
    assert int(response.headers["Retry-After"]) >= 1
    assert "another drafted metric" in response.json()["detail"]


def test_a_reader_may_not_confirm(client: TestClient, system: Any) -> None:
    row = _stored()

    assert _confirm(client, row, "reader").status_code == 403


def test_the_routes_are_in_both_route_tables() -> None:
    permissions = authz.route_permissions()
    kinds = graph_binding.route_graph()

    assert permissions["GET /api/metric-drafts/{}"] == {"chat:use"}
    assert permissions["POST /api/metric-drafts/{}/confirm"] == {"chat:use"}
    assert kinds["GET /api/metric-drafts/{}"] == graph_binding.NONE
    assert kinds["POST /api/metric-drafts/{}/confirm"] == graph_binding.MANUAL
