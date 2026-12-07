# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The translate job against a fake model."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path

import pytest

from auto_ontology.infra import ui_messages
from auto_ontology.infra.ui_messages import (
    Message,
    message_hash,
    messages_path,
    parse_translation,
    served,
)
from auto_ontology.jobs import translate_ui
from auto_ontology.jobs.translate_ui import check, run, translate

ENGLISH: dict[str, Message] = {
    "orders.count": {"one": "{count} order", "other": "{count} orders"},
    "orders.empty": "No orders yet.",
    "orders.placedBy": "Placed by {customer} on {date}",
    "orders.title": "Orders",
}

FRENCH: dict[str, Message] = {
    "orders.count": {
        "one": "{count} commande",
        "many": "{count} de commandes",
        "other": "{count} commandes",
    },
    "orders.empty": "Aucune commande pour l'instant.",
    "orders.placedBy": "Passée par {customer} le {date}",
    "orders.title": "Commandes",
}


def _entries(prompt: str) -> dict[str, Message]:
    return json.loads(prompt.split("Entries (JSON):\n", 1)[1])


class FakeModel:
    """Answers with :data:`FRENCH`, or with what ``answer`` makes of a
    prompt's entries; records each prompt."""

    def __init__(
        self, answer: Callable[[dict[str, Message], int], str] | None = None
    ) -> None:
        self.prompts: list[str] = []
        self._answer = answer

    def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        entries = _entries(prompt)
        if self._answer is not None:
            return self._answer(entries, len(self.prompts))
        return json.dumps({key: FRENCH[key] for key in entries}, ensure_ascii=False)

    def asked(self) -> set[str]:
        return {key for prompt in self.prompts for key in _entries(prompt)}


def _write_english(tmp_path: Path, catalog: dict[str, Message]) -> Path:
    path = tmp_path / "en.json"
    path.write_text(json.dumps(catalog), encoding="utf-8")
    return path


def test_a_translation_keeps_the_placeholders_and_the_languages_plural_forms(
    tmp_path: Path,
) -> None:
    english = _write_english(tmp_path, ENGLISH)
    model = FakeModel()

    assert run("fr", tmp_path, lambda: model, english) == 0

    path = messages_path(tmp_path, "fr")
    written = parse_translation(path.read_bytes(), path)
    assert written.messages == FRENCH
    assert written.sources == {key: message_hash(ENGLISH[key]) for key in ENGLISH}
    assert json.loads(path.read_text())["source"] == ui_messages.catalog_hash(ENGLISH)
    assert served(ENGLISH, written) == FRENCH
    prompt = model.prompts[0]
    assert "into French" in prompt
    assert "exactly the forms one, many, other" in prompt
    assert "Hopsworks, RonDB, Cypher, SQL, LLM" in prompt
    assert "Answer with one JSON object" in prompt


def test_a_broken_answer_is_asked_again_and_a_key_failing_twice_stays_english(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def answer(entries: dict[str, Message], call: int) -> str:
        if call == 1:
            return "Voici la traduction : commandes"
        found = {key: FRENCH[key] for key in entries}
        # Drops a placeholder every time.
        if "orders.placedBy" in found:
            found["orders.placedBy"] = "Passée par {customer}"
        return f"```json\n{json.dumps(found)}\n```"

    model = FakeModel(answer)
    with caplog.at_level("WARNING"):
        outcome = translate(ENGLISH, "fr", None, model)

    assert len(model.prompts) == 2
    assert "the answer was not one JSON object" in model.prompts[1]
    assert outcome.fell_back == ("orders.placedBy",)
    assert "orders.placedBy" not in outcome.translation.messages
    assert outcome.translated == 3
    assert (
        "orders.placedBy stays in English: keep the placeholders {customer}, {date} exactly"
        in caplog.text
    )


def test_the_run_ends_with_one_line_of_its_requests_translated_keys_and_fallbacks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Two first batches, and one more for the key refused in them: three
    requests, three keys translated, one fell back."""
    monkeypatch.setattr(translate_ui, "BATCH_KEYS", 2)

    def answer(entries: dict[str, Message], call: int) -> str:
        found = {key: FRENCH[key] for key in entries}
        if "orders.placedBy" in found:
            found["orders.placedBy"] = "Passée par {customer}"
        return json.dumps(found)

    model = FakeModel(answer)
    english = _write_english(tmp_path, ENGLISH)
    with caplog.at_level("INFO", logger=translate_ui.__name__):
        assert run("fr", tmp_path, lambda: model, english) == 0

    assert len(model.prompts) == 3
    last = caplog.records[-1].getMessage()
    assert last.endswith(
        ": 3 of 4 keys in French, 3 translated now, 0 kept, 0 removed, "
        "1 fell back to English, in 3 requests to the model"
    )


def test_a_refused_key_is_retried_once_with_the_reason() -> None:
    def answer(entries: dict[str, Message], call: int) -> str:
        found = {key: FRENCH[key] for key in entries}
        if call == 1:
            found["orders.count"] = {
                "one": "{count} commande",
                "other": "{count} commandes",
            }
        return json.dumps(found)

    model = FakeModel(answer)
    outcome = translate(ENGLISH, "fr", None, model)

    assert outcome.fell_back == ()
    assert outcome.translation.messages == FRENCH
    assert _entries(model.prompts[1]) == {"orders.count": ENGLISH["orders.count"]}
    assert (
        "orders.count: answer an object with the forms one, many, other"
        in (model.prompts[1])
    )


def test_a_run_whose_model_answers_nothing_fails_and_the_app_stays_english(
    tmp_path: Path,
) -> None:
    def down(prompt: str) -> str:
        raise ConnectionError("endpoint unreachable")

    english = _write_english(tmp_path, ENGLISH)
    assert run("fr", tmp_path, lambda: down, english) == 1
    path = messages_path(tmp_path, "fr")
    assert served(ENGLISH, parse_translation(path.read_bytes(), path)) == {}


def test_a_rerun_translates_only_new_and_changed_keys_and_drops_gone_ones(
    tmp_path: Path,
) -> None:
    english_path = _write_english(tmp_path, ENGLISH)
    assert run("fr", tmp_path, lambda: FakeModel(), english_path) == 0

    changed = {key: value for key, value in ENGLISH.items() if key != "orders.empty"}
    changed["orders.title"] = "Open orders"
    changed["orders.total"] = "Total: {amount}"
    english_path = _write_english(tmp_path, changed)
    answers = {
        "orders.title": "Commandes ouvertes",
        "orders.total": "Total : {amount}",
    }
    model = FakeModel(
        lambda entries, call: json.dumps({k: answers[k] for k in entries})
    )
    assert run("fr", tmp_path, lambda: model, english_path) == 0

    assert model.asked() == {"orders.title", "orders.total"}
    path = messages_path(tmp_path, "fr")
    written = parse_translation(path.read_bytes(), path)
    assert written.messages == {
        "orders.count": FRENCH["orders.count"],
        "orders.placedBy": FRENCH["orders.placedBy"],
        "orders.title": "Commandes ouvertes",
        "orders.total": "Total : {amount}",
    }
    assert set(written.sources) == set(written.messages)

    untouched = FakeModel()
    assert run("fr", tmp_path, lambda: untouched, english_path) == 0
    assert untouched.prompts == []


def test_a_key_that_fell_back_is_asked_again_by_the_next_run(tmp_path: Path) -> None:
    english_path = _write_english(tmp_path, ENGLISH)

    def without_title(entries: dict[str, Message], call: int) -> str:
        return json.dumps({k: FRENCH[k] for k in entries if k != "orders.title"})

    assert run("fr", tmp_path, lambda: FakeModel(without_title), english_path) == 0
    model = FakeModel()
    assert run("fr", tmp_path, lambda: model, english_path) == 0
    assert model.asked() == {"orders.title"}


def test_a_saved_translation_a_check_now_refuses_is_shown_in_english_and_redone(
    tmp_path: Path,
) -> None:
    """A catalog saved before each plural form had to keep its English
    form's placeholders: its count of orders without {count} in many and
    other is served as English, and the next run asks for it again."""
    english_path = _write_english(tmp_path, ENGLISH)
    dropped = {
        "one": "{count} commande",
        "many": "Des commandes",
        "other": "Les commandes",
    }
    saved = ui_messages.Translation(
        language="fr",
        source="",
        messages={**FRENCH, "orders.count": dropped},
        sources={key: message_hash(message) for key, message in ENGLISH.items()},
    )
    path = messages_path(tmp_path, "fr")
    ui_messages.write_translation(path, ENGLISH, saved)
    assert served(ENGLISH, saved) == {
        key: message for key, message in FRENCH.items() if key != "orders.count"
    }

    model = FakeModel()
    assert run("fr", tmp_path, lambda: model, english_path) == 0

    assert model.asked() == {"orders.count"}
    assert served(ENGLISH, parse_translation(path.read_bytes(), path)) == FRENCH


def test_the_catalog_is_written_whole_or_not_at_all(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    english_path = _write_english(tmp_path, ENGLISH)
    assert run("fr", tmp_path, lambda: FakeModel(), english_path) == 0
    path = messages_path(tmp_path, "fr")
    before = path.read_bytes()

    def replace(source: str, target: object) -> None:
        raise OSError("the mount went away")

    monkeypatch.setattr(ui_messages.os, "replace", replace)
    english_path = _write_english(tmp_path, {**ENGLISH, "orders.title": "All orders"})
    answers = {"orders.title": "Toutes les commandes"}
    model = FakeModel(
        lambda entries, call: json.dumps({k: answers[k] for k in entries})
    )
    with pytest.raises(OSError, match="the mount went away"):
        run("fr", tmp_path, lambda: model, english_path)

    assert path.read_bytes() == before
    assert sorted(p.name for p in path.parent.iterdir()) == ["messages.fr.json"]


def test_english_does_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from auto_ontology.hopsworks import config

    def no_model() -> translate_ui.Ask:
        raise AssertionError("English asked for a model")

    monkeypatch.setattr(config, "load", lambda: type("C", (), {"ui_language": "en"}))
    monkeypatch.setattr(config, "system_directory", lambda: tmp_path)
    monkeypatch.setattr(translate_ui, "_model", no_model)

    assert translate_ui.main([]) == 0
    assert not (tmp_path / "ui").exists()


@pytest.mark.parametrize(
    ("source", "answer", "language", "reason"),
    [
        ("Orders", {"one": "x", "other": "y"}, "fr", "answer a text"),
        (
            {"one": "{count} order", "other": "{count} orders"},
            {"one": "{count} Bestellung", "other": "{count} Bestellungen"},
            "de",
            "",
        ),
        (
            {"one": "{count} order", "other": "{count} orders"},
            "{count} ordini",
            "it",
            "answer an object with the forms one, many, other",
        ),
        ("Placed by {customer}", "Passée par {client}", "fr", "keep the placeholders"),
        ("Placed by {customer}", "Passée par {customer} {customer}}", "fr", "keep"),
        ("Orders", "Pedidos {count}", "es", "it has no placeholders"),
        ("Orders", "Comman\x07des", "fr", "control character"),
        ("Orders", "Commandes " * 10, "fr", "far longer than the English"),
        ("Orders", "<b>Commandes</b>", "fr", "adds markup"),
        ("Orders", "**Commandes**", "fr", "adds markup"),
        ("Orders", "  ", "fr", "the text is empty"),
        ("Run <slug>-translate", "Lancez <slug>-translate", "fr", ""),
    ],
)
def test_check_holds_each_answer_to_its_english(
    source: Message, answer: object, language: str, reason: str
) -> None:
    translated, found = check(source, answer, language)
    if reason:
        assert translated is None
        assert reason in found
    else:
        assert translated is not None and found == ""


#: The removal dialog's count of the files that leave, as the app ships it.
FILES_LEAVE = ui_messages.english()["documents.remove.filesLeave"]


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (
            {
                "one": "{count} fichier quitte l'index et l'ontologie.",
                "many": "Des fichiers quittent l'index et l'ontologie.",
                "other": "Les fichiers quittent l'index et l'ontologie.",
            },
            "keep the placeholders {count} in the form many",
        ),
        (
            {
                "one": "{count} fichier quitte l'index et l'ontologie.",
                "many": "{count} de fichiers quittent l'index et l'ontologie.",
                "other": "Les fichiers quittent l'index et l'ontologie.",
            },
            "keep the placeholders {count} in the form other",
        ),
        (
            {
                "one": "Le fichier quitte l'index et l'ontologie.",
                "many": "{count} de fichiers quittent l'index et l'ontologie.",
                "other": "{count} fichiers quittent l'index et l'ontologie.",
            },
            "keep the placeholders {count} in the form one",
        ),
    ],
)
def test_each_plural_form_keeps_the_placeholders_of_its_english_form(
    answer: dict[str, str], reason: str
) -> None:
    """The removal dialog's count kept in some forms only: a French many
    takes the English other's placeholders."""
    assert all("{count}" in text for text in FILES_LEAVE.values())

    translated, found = check(FILES_LEAVE, answer, "fr")

    assert translated is None
    assert found == reason


def test_a_form_whose_english_has_no_count_may_leave_it_out() -> None:
    english = {"one": "One order", "other": "{count} orders"}
    answer = {
        "one": "Une commande",
        "many": "{count} de commandes",
        "other": "{count} commandes",
    }
    assert check(english, answer, "fr") == (answer, "")
    with_count = {**answer, "one": "{count} commande"}
    assert check(english, with_count, "fr") == (with_count, "")


def test_a_plural_answer_keeps_only_the_forms_the_language_needs() -> None:
    translated, _ = check(
        {"one": "{count} order", "other": "{count} orders"},
        {
            "one": "{count} pedido",
            "many": "{count} de pedidos",
            "other": "{count} pedidos",
            "few": "x",
        },
        "es",
    )
    assert translated == {
        "one": "{count} pedido",
        "many": "{count} de pedidos",
        "other": "{count} pedidos",
    }


def test_batches_cut_at_the_key_and_character_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(translate_ui, "BATCH_KEYS", 2)
    entries = {f"k.{index}": "Order" for index in range(5)}
    assert [list(batch) for batch in translate_ui.batches(entries)] == [
        ["k.0", "k.1"],
        ["k.2", "k.3"],
        ["k.4"],
    ]
    monkeypatch.setattr(translate_ui, "BATCH_KEYS", 40)
    monkeypatch.setattr(translate_ui, "BATCH_CHARACTERS", 20)
    assert [len(batch) for batch in translate_ui.batches(entries)] == [2, 2, 1]


#: The frontend's English catalog, whose build the app ships as
#: ``server/static/i18n/en.json``.
FRONTEND_CATALOG = (
    Path(__file__).resolve().parents[3] / "frontend" / "lib" / "i18n" / "en"
)


def test_every_message_of_the_frontends_catalog_is_one_the_job_can_translate() -> None:
    catalog: dict[str, Message] = {}
    for path in sorted(FRONTEND_CATALOG.glob("*.json")):
        entries = json.loads(path.read_text(encoding="utf-8"))
        assert all(key.startswith(f"{path.stem}.") for key in entries), path.name
        catalog.update(entries)
    assert catalog
    for key, message in catalog.items():
        assert ui_messages.is_message(message), key
        if isinstance(message, dict):
            assert set(message) == {"one", "other"}, key
        for text in ui_messages.forms(message):
            assert (
                text.count("{") == text.count("}") == len(re.findall(r"\{\w+\}", text))
            ), key
        assert (
            check(
                message,
                message
                if isinstance(message, str)
                else {
                    "one": message["one"],
                    "many": message["other"],
                    "other": message["other"],
                },
                "fr",
            )[0]
            is not None
        ), key
