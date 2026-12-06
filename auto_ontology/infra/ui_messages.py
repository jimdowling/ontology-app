# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The app's own text in the system's UI language.

The English catalog is ``server/static/i18n/en.json``, which the frontend's
build exports beside the UI from ``frontend/lib/i18n/en/``: a key, named by
place and meaning, to a text with ``{name}`` placeholders, or to the forms
of a plural, ``one`` and ``other`` in English, chosen by ``count`` as
``Intl.PluralRules`` names the forms.

The translate job (:mod:`auto_ontology.jobs.translate_ui`) writes a
language's catalog as ``ui/messages.<language>.json`` in the system
directory::

    {"language": "fr", "source": "<hash of the English catalog>",
     "messages": {"<key>": "<text>" | {"<form>": "<text>"}},
     "sources": {"<key>": "<hash of the key's English>"}}

The app reads it as it starts (:func:`load`) and serves only the keys whose
English is still the one they were translated from: the UI shows English
for any other key until the job runs again.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

ENGLISH = Path(__file__).resolve().parents[1] / "server" / "static" / "i18n" / "en.json"

#: The forms of a plural each language's ``Intl.PluralRules`` chooses
#: among for a whole number, which a translated plural must all give.
PLURAL_FORMS: dict[str, tuple[str, ...]] = {
    "en": ("one", "other"),
    "fr": ("one", "many", "other"),
    "es": ("one", "many", "other"),
    "de": ("one", "other"),
    "it": ("one", "many", "other"),
}

PLACEHOLDER = re.compile(r"\{(\w+)\}")

#: A catalog entry: a text, or the forms of a plural.
Message = str | dict[str, str]


class CatalogError(ValueError):
    """A catalog file that is missing or does not hold a catalog."""


def is_message(value: Any) -> bool:
    return isinstance(value, str) or (
        isinstance(value, dict)
        and isinstance(value.get("other"), str)
        and all(isinstance(k, str) and isinstance(v, str) for k, v in value.items())
    )


def english(path: Path = ENGLISH) -> dict[str, Message]:
    """The English catalog the app ships. Raises :class:`CatalogError` when
    the package has none or it is not a catalog."""
    try:
        catalog = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CatalogError(f"cannot read the English catalog {path}: {exc}") from exc
    if not isinstance(catalog, dict) or not all(
        is_message(value) for value in catalog.values()
    ):
        raise CatalogError(f"{path} does not hold a catalog")
    return catalog


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")


def catalog_hash(catalog: Mapping[str, Message]) -> str:
    return hashlib.sha256(_canonical(catalog)).hexdigest()


def message_hash(message: Message) -> str:
    """What a key's translation records of its English: a change to the
    English gives another."""
    return hashlib.sha256(_canonical(message)).hexdigest()[:16]


def forms(message: Message) -> list[str]:
    return [message] if isinstance(message, str) else list(message.values())


def placeholders(message: Message) -> set[str]:
    return {name for text in forms(message) for name in PLACEHOLDER.findall(text)}


def messages_path(directory: Path, language: str) -> Path:
    return directory / "ui" / f"messages.{language}.json"


@dataclass(frozen=True)
class Translation:
    """A language's catalog as the translate job wrote it."""

    language: str
    source: str
    messages: dict[str, Message] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)


def parse_translation(data: bytes, where: object) -> Translation:
    """Raises :class:`CatalogError` for bytes that are not a translation."""
    try:
        document = json.loads(data.decode("utf-8"))
    except ValueError as exc:
        raise CatalogError(f"{where} is not JSON: {exc}") from exc
    if (
        not isinstance(document, dict)
        or not isinstance(document.get("language"), str)
        or not isinstance(document.get("messages"), dict)
        or not isinstance(document.get("sources"), dict)
    ):
        raise CatalogError(f"{where} does not hold a translation")
    return Translation(
        language=document["language"],
        source=str(document.get("source", "")),
        messages={
            key: value
            for key, value in document["messages"].items()
            if is_message(value)
        },
        sources={
            key: value
            for key, value in document["sources"].items()
            if isinstance(value, str)
        },
    )


def write_translation(
    path: Path, english_catalog: Mapping[str, Message], translation: Translation
) -> None:
    """Write ``translation`` to ``path`` whole: under a temporary name in its
    directory, renamed into place, so a reader sees the old file or the new
    one. ``source`` is set to ``english_catalog``'s hash."""
    path.parent.mkdir(parents=True, exist_ok=True)
    document = {
        "language": translation.language,
        "source": catalog_hash(english_catalog),
        "messages": dict(sorted(translation.messages.items())),
        "sources": dict(sorted(translation.sources.items())),
    }
    handle, temporary = tempfile.mkstemp(
        dir=path.parent, prefix=".tmp-", suffix=".json"
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(document, out, ensure_ascii=False, indent=1)
            out.write("\n")
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def same_shape(english_message: Message, translated: Message, language: str) -> bool:
    """Whether ``translated`` is a text where the English is one, or gives
    every plural form ``language`` needs where the English is a plural."""
    if isinstance(english_message, str):
        return isinstance(translated, str)
    return isinstance(translated, dict) and all(
        isinstance(translated.get(form), str) for form in PLURAL_FORMS[language]
    )


def served(
    english_catalog: Mapping[str, Message], translation: Translation
) -> dict[str, Message]:
    """The keys of ``translation`` translated from the English the app ships
    now; a key whose English changed or is gone, or whose shape is not its
    English's, is left out."""
    language = translation.language
    if language not in PLURAL_FORMS:
        return {}
    return {
        key: message
        for key, message in translation.messages.items()
        if key in english_catalog
        and translation.sources.get(key) == message_hash(english_catalog[key])
        and same_shape(english_catalog[key], message, language)
    }


@dataclass(frozen=True)
class UiMessages:
    """What ``GET /api/ui/messages`` answers: the language the app's text is
    in, ``configured`` (``ui.language``) and the translated keys, empty for
    English."""

    language: str = "en"
    configured: str = "en"
    messages: dict[str, Message] = field(default_factory=dict)


def load(configured: str, directory: Path, english_path: Path = ENGLISH) -> UiMessages:
    """The app's text in ``configured``, from ``directory``'s catalog;
    English, said in the log, when there is none to read.

    Read through the mount: the app reads it as it starts, in a new pod,
    and the job writes it while the app is stopped or before a restart.
    """
    if configured == "en":
        return UiMessages()
    path = messages_path(directory, configured)
    try:
        translation = parse_translation(path.read_bytes(), path)
        messages = served(english(english_path), translation)
    except FileNotFoundError:
        logger.warning(
            "ui.language is %s but %s does not exist: the app shows English "
            "until the translate job writes it",
            configured,
            path,
        )
        return UiMessages(configured=configured)
    except (OSError, CatalogError) as exc:
        logger.warning(
            "ui.language is %s but its catalog cannot be read (%s): the app "
            "shows English",
            configured,
            exc,
        )
        return UiMessages(configured=configured)
    if translation.language != configured or not messages:
        logger.warning(
            "%s holds no text the app can show in %s: the app shows English",
            path,
            configured,
        )
        return UiMessages(configured=configured)
    logger.info(
        "The app's text is in %s: %d of its %d keys translated",
        configured,
        len(messages),
        len(english(english_path)),
    )
    return UiMessages(language=configured, configured=configured, messages=messages)
