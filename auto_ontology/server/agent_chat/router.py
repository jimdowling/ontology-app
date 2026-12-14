# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""Whether the system's agent serves the chat, and where."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from auto_ontology.server.agent_chat import service

router = APIRouter()


class AgentChatStatus(BaseModel):
    """Whether the chat of the system's agent deployment is served, and where."""

    enabled: bool
    #: The agent's chat app, relative to this app; ``None`` when it is off.
    page: str | None = None


@router.get("/agent-chat", response_model=AgentChatStatus)
def agent_chat_status() -> AgentChatStatus:
    """Whether the system's agent deployment has a chat app that serves, and
    its address relative to this app: a Hopsworks app beside this one. The
    app's Chat page frames it. Without one, the app's own chat page answers
    through ``POST /api/chat/completions``."""
    app = service.chat_app()
    if app is None or not app.serving:
        return AgentChatStatus(enabled=False)
    return AgentChatStatus(enabled=True, page=f"../{app.name}/")
