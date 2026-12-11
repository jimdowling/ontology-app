# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The chat agent as a caller of the app: for whom, and on which routes."""

from __future__ import annotations

import hashlib
import hmac
import time

import pytest
from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.testclient import TestClient

from auto_ontology.agent import link
from auto_ontology.hopsworks import identity
from auto_ontology.server import authz
from auto_ontology.server.agent_chat import service

APP_KEY = "app-secret"
AGENT_KEY = "agent-secret"


def _proxy_signed(username: str) -> dict[str, str]:
    now = int(time.time())
    signature = hmac.new(
        APP_KEY.encode(), f"{username}\n{now}".encode(), hashlib.sha256
    ).hexdigest()
    return {
        "X-Hopsworks-User": username,
        "X-Hopsworks-User-Time": str(now),
        "X-Hopsworks-User-Signature": signature,
    }


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv(identity.KEY_ENV, APP_KEY)
    monkeypatch.delenv("ONTOLOGY_DEV_USER", raising=False)
    roles = {"owner": "admin", "scientist": "editor", "observer": "reader"}
    monkeypatch.setattr(identity.member_roles, "role", roles.get)
    monkeypatch.setattr(service, "_key", AGENT_KEY)
    monkeypatch.setattr(
        authz,
        "route_permissions",
        lambda: {
            "POST /api/chat/completions": frozenset({"chat:use"}),
            "POST /api/chat/cancel": frozenset({"conversation:write"}),
            "GET /api/terms": frozenset({"catalog:read"}),
        },
    )
    app = FastAPI(dependencies=[Depends(authz.authorize)])
    app.add_middleware(authz.IdentityMiddleware)
    api = APIRouter()

    @api.post("/chat/completions")
    def chat(request: Request) -> dict:
        caller = authz.current_caller(request)
        return {"username": caller.username, "role": caller.role}

    @api.post("/chat/cancel")
    def cancel() -> dict:
        return {"cancelled": False}

    @api.get("/terms")
    def terms() -> list:
        return []

    app.include_router(api, prefix="/api")
    return TestClient(app)


def test_the_agent_asks_as_the_member_it_names_with_their_role(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/chat/completions", headers=link.sign("scientist", AGENT_KEY)
    )

    assert response.status_code == 200
    assert response.json() == {"username": "scientist", "role": "editor"}
    stopped = client.post("/api/chat/cancel", headers=link.sign("owner", AGENT_KEY))
    assert stopped.status_code == 200


def test_the_agent_calls_the_chat_routes_only(client: TestClient) -> None:
    response = client.get("/api/terms", headers=link.sign("owner", AGENT_KEY))

    assert response.status_code == 401
    assert "may not call this route" in response.json()["detail"]


def test_a_member_the_project_does_not_have_is_refused(client: TestClient) -> None:
    response = client.post(
        "/api/chat/completions", headers=link.sign("stranger", AGENT_KEY)
    )

    assert response.status_code == 403


def test_the_members_own_permissions_decide(client: TestClient) -> None:
    # An Observer may not chat, whoever asks for them.
    response = client.post(
        "/api/chat/completions", headers=link.sign("observer", AGENT_KEY)
    )

    assert response.status_code == 403
    assert "chat:use" in response.json()["detail"]


def test_a_bad_agent_signature_is_refused_even_beside_the_proxys(
    client: TestClient,
) -> None:
    forged = link.sign("owner", "not-the-key")

    response = client.post(
        "/api/chat/completions", headers={**_proxy_signed("observer"), **forged}
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "bad signature"


def test_an_app_that_keeps_no_key_takes_no_agent_signature(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service, "_key", None)

    response = client.post(
        "/api/chat/completions", headers=link.sign("owner", AGENT_KEY)
    )

    assert response.status_code == 401
    assert "no chat agent" in response.json()["detail"]


def test_the_app_proxys_signature_still_names_a_member(client: TestClient) -> None:
    response = client.post("/api/chat/completions", headers=_proxy_signed("owner"))

    assert response.status_code == 200
    assert response.json() == {"username": "owner", "role": "admin"}
