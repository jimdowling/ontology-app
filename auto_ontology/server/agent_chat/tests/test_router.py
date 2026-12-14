# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""Whether the agent's chat is served: the link the app keeps, and the chat
app Hopsworks has for the agent."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from auto_ontology.agent import link
from auto_ontology.server.agent_chat import router, service


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(router.router, prefix="/api")
    return TestClient(app)


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    monkeypatch.setenv("HOSTNAME", "pythonapp-shop--bank-6bb464f989-6c8gc")
    service.start(tmp_path)
    yield tmp_path
    service.stop()


def test_starting_keeps_the_link(started: Path) -> None:
    assert service.key() == link.read_key(started)
    assert link.read_address(started) == link.Address(
        "http://pythonapp-shop--bank-svc:8080"
    )
    service.stop()
    assert service.key() is None


def test_a_system_without_an_agent_serves_its_own_chat(
    client: TestClient, started: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []
    monkeypatch.setattr(service, "_lookup", asked.append)

    assert client.get("/api/agent-chat").json() == {"enabled": False, "page": None}
    assert asked == [], "Hopsworks is not asked about an agent that never started"


def test_the_agents_chat_app_is_framed_while_it_serves(
    client: TestClient, started: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    link.write_agent(started, "bankagent")
    found = {"bankagent": service.ChatApp("bankagent_chat", True)}
    asked: list[str] = []

    def lookup(deployment: str) -> service.ChatApp | None:
        asked.append(deployment)
        return found.get(deployment)

    monkeypatch.setattr(service, "_lookup", lookup)

    assert client.get("/api/agent-chat").json() == {
        "enabled": True,
        "page": "../bankagent_chat/",
    }
    # Asked once for a while: every Chat page opened does not ask Hopsworks again.
    assert client.get("/api/agent-chat").json()["enabled"] is True
    assert asked == ["bankagent"]


@pytest.mark.parametrize(
    "app", [None, service.ChatApp("bankagent_chat", False)], ids=["none", "stopped"]
)
def test_an_agent_without_a_serving_chat_app_leaves_the_apps_own_chat(
    client: TestClient,
    started: Path,
    monkeypatch: pytest.MonkeyPatch,
    app: service.ChatApp | None,
) -> None:
    link.write_agent(started, "bankagent")
    monkeypatch.setattr(service, "_lookup", lambda deployment: app)

    assert client.get("/api/agent-chat").json() == {"enabled": False, "page": None}


def test_what_hopsworks_said_is_asked_again_after_a_while(
    started: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    link.write_agent(started, "bankagent")
    answers = [None, service.ChatApp("bankagent_chat", True)]
    monkeypatch.setattr(service, "_lookup", lambda deployment: answers.pop(0))
    clock = [100.0]
    monkeypatch.setattr(service.time, "monotonic", lambda: clock[0])

    assert service.chat_app() is None
    clock[0] += service.CACHE_SECONDS - 1
    assert service.chat_app() is None
    clock[0] += 2
    assert service.chat_app() == service.ChatApp("bankagent_chat", True)


def test_a_hopsworks_that_does_not_answer_leaves_the_apps_own_chat(
    client: TestClient, started: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    link.write_agent(started, "bankagent")

    def down(deployment: str) -> service.ChatApp | None:
        raise ConnectionError("no route to Hopsworks")

    monkeypatch.setattr(service, "_lookup", down)

    assert client.get("/api/agent-chat").json() == {"enabled": False, "page": None}
