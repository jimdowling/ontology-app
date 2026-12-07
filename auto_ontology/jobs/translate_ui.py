# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""Translate the app's own text into the system's UI language.

The job ``<slug>-translate`` runs this before the app first starts, and again
after the app moves to a new commit or ``ui.language`` changes. It reads
``ui.language`` from ``ontology.yaml`` and the English catalog the app ships
(:mod:`auto_ontology.infra.ui_messages`), asks the system's LLM (``llm``)
for batches of keys, checks each answer, and writes the language's catalog
to ``ui/messages.<language>.json`` in the system directory. It needs no
database and takes no lease.

A rerun sends only the keys that are new, whose English changed or that an
earlier run could not translate, and drops the keys the catalog no longer
has. A key whose answer fails a check is asked once more with the reason;
one that fails again is left out, and the app shows its English. The run
ends with one line of how many requests it sent the model, how many keys
it translated and how many fell back to English, and fails only when it
translated none of the keys it had to.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import unicodedata
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from auto_ontology.infra.ui_messages import (
    ENGLISH,
    PLURAL_FORMS,
    CatalogError,
    Message,
    Translation,
    english,
    forms,
    message_hash,
    messages_path,
    parse_translation,
    placeholders,
    write_translation,
)
from auto_ontology.utils.plural import plural

logger = logging.getLogger(__name__)

LANGUAGE_NAMES = {"fr": "French", "es": "Spanish", "de": "German", "it": "Italian"}

#: Names a translation keeps as they are.
PRODUCT_NAMES = ("Hopsworks", "RonDB", "Cypher", "SQL", "LLM")

#: Keys, and characters of English, sent in one request: an answer the model
#: writes in one go, which a failure costs only that much of.
BATCH_KEYS = 40
BATCH_CHARACTERS = 4000
#: Requests in flight at once.
WORKERS = 4

#: Markup a translation may hold only where its English does.
_MARKUP = ("<", ">", "`", "**", "](")
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$")

Ask = Callable[[str], str]


@dataclass(frozen=True)
class Outcome:
    translation: Translation
    #: Keys this run translated, kept from the last run, and dropped as gone.
    translated: int
    kept: int
    removed: int
    #: Keys this run had to translate and could not: the app shows their English.
    fell_back: tuple[str, ...]
    #: Requests sent to the model: one per batch, retries included.
    requests: int = 0

    @property
    def changed(self) -> bool:
        return bool(self.translated or self.removed or self.fell_back)


def _instructions(language: str) -> str:
    name = LANGUAGE_NAMES[language]
    plural = ", ".join(PLURAL_FORMS[language])
    return f"""You translate the interface of a web application from English into {name}.
The application is a data catalog with an ontology, a semantic layer and a chat that
answers questions over the data; its users are business users, not engineers.

Rules:
- Translate each entry for a business user of a data catalog: plain, concise, in the
  register {name} business software uses, with the same terms for the same English
  words across entries (term, glossary, guide, document, passage, metric, dimension,
  tag, rule, source, job, semantic layer, ontology).
- Keep every placeholder in braces, such as {{count}} or {{name}}, exactly as written:
  untranslated, once each, moved where {name} word order puts it.
- Keep these names as they are: {", ".join(PRODUCT_NAMES)}.
- An entry whose English is an object is a plural chosen by {{count}}: answer an object
  with exactly the forms {plural}, each a whole text with the placeholders of its
  English form; a form the English does not have takes those of its "other".
- Add no HTML, markdown, quotes or notes the English does not have; keep its
  punctuation, such as a trailing colon or an ellipsis (…).
- Answer with one JSON object that maps every key below to its translation, and
  nothing else."""


def _prompt(
    language: str,
    batch: Mapping[str, Message],
    refused: Mapping[str, str] | None = None,
) -> str:
    parts = [_instructions(language)]
    if refused:
        reasons = "\n".join(f"- {key}: {reason}" for key, reason in refused.items())
        parts.append(f"Your last answer for these keys was refused:\n{reasons}")
    parts.append(
        "Entries (JSON):\n" + json.dumps(dict(batch), ensure_ascii=False, indent=1)
    )
    return "\n\n".join(parts)


def _answer(text: str) -> dict[str, object] | None:
    """The JSON object a model's answer holds, ``None`` when it holds none."""
    stripped = _FENCE.sub("", text.strip())
    start, end = stripped.find("{"), stripped.rfind("}")
    if start < 0 or end < start:
        return None
    try:
        found = json.loads(stripped[start : end + 1])
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def check(source: Message, answer: object, language: str) -> tuple[Message | None, str]:
    """``answer`` as the translation of ``source`` into ``language``, or
    ``None`` with what is wrong with it."""
    if isinstance(source, str):
        if not isinstance(answer, str):
            return None, "answer a text, not an object"
        translated: Message = answer
    else:
        needed = PLURAL_FORMS[language]
        if not isinstance(answer, dict) or not all(
            isinstance(answer.get(form), str) for form in needed
        ):
            return None, f"answer an object with the forms {', '.join(needed)}"
        translated = {form: answer[form] for form in needed}
    english_texts = forms(source)
    longest = max(len(text) for text in english_texts)
    names = placeholders(source)
    texts = translated.items() if isinstance(translated, dict) else [(None, translated)]
    for form, text in texts:
        if not text.strip() and longest:
            return None, "the text is empty"
        if any(
            unicodedata.category(char) == "Cc"
            and not any(char in english for english in english_texts)
            for char in text
        ):
            return None, "it holds a control character"
        if len(text) > max(3 * longest, longest + 40):
            return None, "it is far longer than the English"
        if any(
            marker in text and not any(marker in english for english in english_texts)
            for marker in _MARKUP
        ):
            return None, "it adds markup the English does not have"
        own = set(re.findall(r"\{(\w+)\}", text))
        if not own <= names or text.count("{") != text.count("}"):
            return None, _placeholders_reason(names)
        required = placeholders(_english_form(source, form))
        if not required <= own:
            return None, _placeholders_reason(required, form)
    return translated, ""


def _english_form(source: Message, form: str | None) -> Message:
    """The English a translated ``form`` stands for: the form of that name,
    or ``other`` for a form English does not have, such as ``many``."""
    if isinstance(source, str) or form is None:
        return source
    return source.get(form, source["other"])


def _placeholders_reason(names: set[str], form: str | None = None) -> str:
    if not names:
        return "it has no placeholders in braces: write none"
    kept = ", ".join(f"{{{name}}}" for name in sorted(names))
    if form is not None:
        return f"keep the placeholders {kept} in the form {form}"
    return f"keep the placeholders {kept} exactly"


def batches(entries: Mapping[str, Message]) -> list[dict[str, Message]]:
    """``entries`` in key order, cut at :data:`BATCH_KEYS` keys or
    :data:`BATCH_CHARACTERS` characters of English."""
    found: list[dict[str, Message]] = []
    current: dict[str, Message] = {}
    size = 0
    for key in sorted(entries):
        length = len(json.dumps(entries[key], ensure_ascii=False))
        if current and (len(current) >= BATCH_KEYS or size + length > BATCH_CHARACTERS):
            found.append(current)
            current, size = {}, 0
        current[key] = entries[key]
        size += length
    if current:
        found.append(current)
    return found


def _ask_batch(
    ask: Ask,
    language: str,
    batch: Mapping[str, Message],
    refused: Mapping[str, str] | None = None,
) -> tuple[dict[str, Message], dict[str, str]]:
    """The keys of ``batch`` the model translated, and why each other one
    was not."""
    try:
        answer = _answer(ask(_prompt(language, batch, refused)))
    except Exception as exc:
        logger.warning(
            "The model did not answer a batch of %d keys: %s", len(batch), exc
        )
        return {}, {key: "no answer" for key in batch}
    if answer is None:
        return {}, {key: "the answer was not one JSON object" for key in batch}
    done: dict[str, Message] = {}
    failed: dict[str, str] = {}
    for key, source in batch.items():
        if key not in answer:
            failed[key] = "the key was missing from the answer"
            continue
        translated, reason = check(source, answer[key], language)
        if translated is None:
            failed[key] = reason
        else:
            done[key] = translated
    return done, failed


def _ask_all(
    ask: Ask,
    language: str,
    groups: list[dict[str, Message]],
    refused: Mapping[str, str] | None = None,
) -> tuple[dict[str, Message], dict[str, str]]:
    done: dict[str, Message] = {}
    failed: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = pool.map(
            lambda group: _ask_batch(
                ask,
                language,
                group,
                {key: refused[key] for key in group} if refused else None,
            ),
            groups,
        )
        for got, missed in results:
            done.update(got)
            failed.update(missed)
    return done, failed


def translate(
    english_catalog: Mapping[str, Message],
    language: str,
    previous: Translation | None,
    ask: Ask,
) -> Outcome:
    """``english_catalog`` in ``language``: ``previous``'s translations of the
    English as it still is, and the model's of the rest."""
    kept_messages: dict[str, Message] = {}
    kept_sources: dict[str, str] = {}
    removed = 0
    if previous is not None and previous.language == language:
        for key, message in previous.messages.items():
            source = english_catalog.get(key)
            if source is None:
                removed += 1
            elif previous.sources.get(key) == message_hash(source):
                kept_messages[key] = message
                kept_sources[key] = previous.sources[key]
    needed = {
        key: message
        for key, message in english_catalog.items()
        if key not in kept_messages
    }
    first = batches(needed)
    done, failed = _ask_all(ask, language, first)
    requests = len(first)
    if failed:
        logger.info("Asking again for %d keys whose answers were refused", len(failed))
        again = batches({key: needed[key] for key in failed})
        retried, failed = _ask_all(ask, language, again, failed)
        requests += len(again)
        done.update(retried)
    for key, reason in sorted(failed.items()):
        logger.warning("%s stays in English: %s", key, reason)
    messages = {**kept_messages, **done}
    sources = {
        **kept_sources,
        **{key: message_hash(english_catalog[key]) for key in done},
    }
    return Outcome(
        translation=Translation(
            language=language, source="", messages=messages, sources=sources
        ),
        translated=len(done),
        kept=len(kept_messages),
        removed=removed,
        fell_back=tuple(sorted(failed)),
        requests=requests,
    )


def _previous(path: Path) -> Translation | None:
    try:
        return parse_translation(path.read_bytes(), path)
    except FileNotFoundError:
        return None
    except (OSError, CatalogError) as exc:
        logger.warning("Translating everything again: %s", exc)
        return None


def run(
    language: str,
    directory: Path,
    ask: Callable[[], Ask],
    english_path: Path = ENGLISH,
) -> int:
    """Translate the app's text into ``language`` in ``directory``; the
    process's exit code. ``ask`` makes the model's client, which English
    never needs."""
    if language == "en":
        logger.info("ui.language is en: the app shows the English it ships")
        return 0
    catalog = english(english_path)
    path = messages_path(directory, language)
    outcome = translate(catalog, language, _previous(path), ask())
    if outcome.changed:
        write_translation(path, catalog, outcome.translation)
    logger.info(
        "%s: %d of %d keys in %s, %d translated now, %d kept, %d removed, "
        "%d fell back to English, in %s to the model",
        path,
        len(outcome.translation.messages),
        len(catalog),
        LANGUAGE_NAMES[language],
        outcome.translated,
        outcome.kept,
        outcome.removed,
        len(outcome.fell_back),
        plural(outcome.requests, "request"),
    )
    if outcome.fell_back and not outcome.translated:
        logger.error(
            "No key could be translated: the app shows English for %d keys",
            len(outcome.fell_back),
        )
        return 1
    return 0


def _model() -> Ask:
    from auto_ontology.utils.llm_invoke import get_llm_client, safe_invoke_text

    client = get_llm_client()
    return lambda prompt: safe_invoke_text(client, prompt)


def main(argv: list[str]) -> int:
    argparse.ArgumentParser(prog="translate_ui").parse_args(argv)
    from auto_ontology.hopsworks.config import load, system_directory

    return run(load().ui_language, system_directory(), _model)
