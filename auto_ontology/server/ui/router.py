# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""``GET /api/ui/messages``: the catalog the UI reads before it renders."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request

from auto_ontology.infra import ui_messages
from auto_ontology.server.models import ApiModel

logger = logging.getLogger(__name__)

router = APIRouter()


class UiMessagesResponse(ApiModel):
    language: str
    configured: str
    messages: dict[str, str | dict[str, str]]


def read_at_start() -> ui_messages.UiMessages:
    """The catalog of ``ui.language`` in the system directory, which the app
    serves until it stops; English without an ``ontology.yaml``."""
    from auto_ontology.hopsworks.config import ConfigError, load, system_directory

    try:
        configured = load().ui_language
    except ConfigError as exc:
        logger.info("The app's text is in English: %s", exc)
        return ui_messages.UiMessages()
    return ui_messages.load(configured, system_directory())


@router.get("/ui/messages", response_model=UiMessagesResponse)
def get_ui_messages(request: Request) -> UiMessagesResponse:
    """The app's own text in its language: the keys translated into
    ``language``, which the UI shows in place of the English it ships, and
    none for English. ``configured`` is ``ui.language`` in
    ``ontology.yaml``; ``language`` is ``en`` while that language has no
    catalog. Read as the app started, so a new translation is served from
    the app's next start."""
    found = getattr(request.app.state, "ui_messages", None) or ui_messages.UiMessages()
    return UiMessagesResponse(
        language=found.language, configured=found.configured, messages=found.messages
    )
