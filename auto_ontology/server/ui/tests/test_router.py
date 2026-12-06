# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The UI's catalog: what the app reads as it starts, and serves."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from auto_ontology.infra import ui_messages
from auto_ontology.infra.ui_messages import (
    Message,
    Translation,
    UiMessages,
    message_hash,
    messages_path,
    served,
    write_translation,
)
from auto_ontology.server.ui import router as ui

ENGLISH: dict[str, Message] = {
    "orders.count": {"one": "{count} order", "other": "{count} orders"},
    "orders.placedBy": "Placed by {customer} on {date}",
    "orders.title": "Orders",
}


def _translation(**messages: Message) -> Translation:
    return Translation(
        language="fr",
        source="",
        messages=messages,
        sources={key: message_hash(ENGLISH[key]) for key in messages if key in ENGLISH},
    )


def _english(tmp_path: Path) -> Path:
    path = tmp_path / "en.json"
    path.write_text(json.dumps(ENGLISH), encoding="utf-8")
    return path


def test_only_keys_translated_from_the_english_the_app_ships_are_served() -> None:
    translation = _translation(
        **{
            "orders.title": "Commandes",
            "orders.placedBy": "Passée par {customer} le {date}",
            "orders.count": {"one": "{count} commande", "other": "{count} commandes"},
        }
    )
    translation.messages["orders.gone"] = "Disparue"
    translation.sources["orders.gone"] = message_hash("Gone")
    translation.sources["orders.placedBy"] = message_hash("Placed by {customer}")

    assert served(ENGLISH, translation) == {"orders.title": "Commandes"}


def test_the_catalog_of_ui_language_is_read_at_start(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    english = _english(tmp_path)
    write_translation(
        messages_path(tmp_path, "de"),
        ENGLISH,
        Translation(
            language="de",
            source="",
            messages={"orders.title": "Bestellungen"},
            sources={"orders.title": message_hash("Orders")},
        ),
    )
    with caplog.at_level(logging.INFO):
        found = ui_messages.load("de", tmp_path, english)

    assert found == UiMessages("de", "de", {"orders.title": "Bestellungen"})
    assert "1 of its 3 keys translated" in caplog.text


def test_a_missing_catalog_is_english_said_in_the_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        found = ui_messages.load("it", tmp_path, _english(tmp_path))

    assert found == UiMessages(language="en", configured="it", messages={})
    assert "messages.it.json does not exist: the app shows English" in caplog.text


def test_an_unreadable_catalog_is_english(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = messages_path(tmp_path, "fr")
    path.parent.mkdir()
    path.write_text("{not json", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        found = ui_messages.load("fr", tmp_path, _english(tmp_path))

    assert found == UiMessages(language="en", configured="fr", messages={})
    assert "cannot be read" in caplog.text


def test_english_reads_no_file(tmp_path: Path) -> None:
    assert ui_messages.load("en", tmp_path / "missing", tmp_path / "missing.json") == (
        UiMessages()
    )


def test_the_app_reads_ui_language_from_ontology_yaml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.hopsworks import config

    read: list[tuple[str, Path]] = []

    def load(configured: str, directory: Path) -> UiMessages:
        read.append((configured, directory))
        return UiMessages("es", "es", {"orders.title": "Pedidos"})

    monkeypatch.setattr(config, "load", lambda: type("C", (), {"ui_language": "es"}))
    monkeypatch.setattr(config, "system_directory", lambda: tmp_path)
    monkeypatch.setattr(ui_messages, "load", load)

    assert ui.read_at_start().messages == {"orders.title": "Pedidos"}
    assert read == [("es", tmp_path)]


def test_without_ontology_yaml_the_app_is_english(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from auto_ontology.hopsworks import config

    def load() -> None:
        raise config.ConfigError("cannot find ontology.yaml")

    monkeypatch.setattr(config, "load", load)
    assert ui.read_at_start() == UiMessages()


def _client(found: UiMessages | None) -> TestClient:
    app = FastAPI()
    app.include_router(ui.router, prefix="/api")
    if found is not None:
        app.state.ui_messages = found
    return TestClient(app)


def test_the_route_serves_what_the_app_read() -> None:
    response = _client(
        UiMessages(
            "fr",
            "fr",
            {
                "orders.title": "Commandes",
                "orders.count": {
                    "one": "{count} commande",
                    "many": "{count} de commandes",
                    "other": "{count} commandes",
                },
            },
        )
    ).get("/api/ui/messages")

    assert response.status_code == 200
    assert response.json() == {
        "language": "fr",
        "configured": "fr",
        "messages": {
            "orders.title": "Commandes",
            "orders.count": {
                "one": "{count} commande",
                "many": "{count} de commandes",
                "other": "{count} commandes",
            },
        },
    }


def test_before_the_app_read_a_catalog_the_route_answers_english() -> None:
    assert _client(None).get("/api/ui/messages").json() == {
        "language": "en",
        "configured": "en",
        "messages": {},
    }


def test_every_member_who_reads_the_catalog_reads_the_ui_text() -> None:
    import auto_ontology.server

    root = Path(auto_ontology.server.__file__).parent
    permissions = json.loads((root / "route_permissions.json").read_text())
    graph = json.loads((root / "route_graph.json").read_text())
    assert permissions["GET /api/ui/messages"] == ["catalog:read"]
    assert graph["GET /api/ui/messages"] == "none"


def test_the_app_reads_its_catalog_as_it_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from auto_ontology.hopsworks import ontology_store
    from auto_ontology.server import __main__ as main

    def start(app: FastAPI) -> None:
        app.state.graph = object()
        app.state.vectors_server = SimpleNamespace(address=None)

    found = UiMessages("fr", "fr", {"orders.title": "Commandes"})
    monkeypatch.setenv(ontology_store.STORE_ROOT_VARIABLE, str(tmp_path))
    monkeypatch.setattr(main, "_prepare_store_on_hopsworks", lambda: None)
    monkeypatch.setattr(main.graph_lifecycle, "start", start)
    monkeypatch.setattr(main.graph_lifecycle, "stop", lambda _app: None)
    monkeypatch.setattr(main, "start_pool", lambda *_args: None)
    monkeypatch.setattr(main, "shutdown_pool", lambda: None)
    monkeypatch.setattr(main, "close_store", lambda: None)
    monkeypatch.setattr(main.ui, "read_at_start", lambda: found)

    with TestClient(main.create_app()) as client:
        assert client.app.state.ui_messages is found
