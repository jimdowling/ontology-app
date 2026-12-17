# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The agent's own tools, for one turn of one member.

Each asks the app for the member who is chatting (:mod:`.engine`), so what it
may do is what the app lets them do. A tool the app refuses answers the model
with the app's reason, which it can act on.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool, ToolException

from auto_ontology.agent import turn as turns
from auto_ontology.agent.engine import Engine, EngineError
from auto_ontology.agent.sources import Sources

#: Asks the app's planner one question and returns its whole reply.
Plan = Callable[[str], Awaitable[turns.Reply]]

#: Characters of a planned answer's rows the model is shown.
_ROWS_CHARS = 20_000
_LIMIT = 200


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def build(chat: Engine, member: str, sources: Sources, *, plan: Plan) -> list[BaseTool]:
    """The tools of a turn of ``member``, recording in ``sources`` what the
    planner's answers drew on."""
    # The app takes one question of a conversation at a time.
    asking = asyncio.Lock()

    async def call(method: str, path: str, body: Any) -> Any:
        try:
            return await chat.call(method, path, member=member, body=body)
        except EngineError as error:
            raise ToolException(str(error)) from error

    async def ask_data(question: str) -> str:
        async with asking:
            reply = await plan(question)
        if reply.failed:
            raise ToolException(reply.text)
        link = turns.REFERENCE.search(reply.text)
        text = reply.text[: link.start()] if link else reply.text
        if link:
            sources.links.append(link.group(0).strip())
        kept = reply.metadata.get("ontology", {})
        text = sources.planned(kept, reply.citations, text)
        found = {
            "answer": text,
            **{
                key: kept[key]
                for key in ("kind", "metrics", "group_by", "sql", "draft", "state")
                if key in kept
            },
        }
        if reply.rows:
            found["rows"] = reply.rows[:_ROWS_CHARS]
            found["rows_cut"] = len(reply.rows) > _ROWS_CHARS
        return _json(found)

    async def cypher(
        query: str, parameters: dict[str, Any] | None = None, limit: int = _LIMIT
    ) -> str:
        found = await call(
            "POST",
            "/api/graph/query",
            {
                "query": query,
                "parameters": parameters or {},
                "store": "graph",
                "limit": limit,
            },
        )
        return _json({key: found[key] for key in ("columns", "rows", "truncated")})

    async def search_ontology(words: str) -> str:
        found = await call(
            "POST",
            "/api/search/global-search",
            {"search_term": words, "filters": {"description": True}},
        )
        return _json(found)

    def tool(function: Callable[..., Awaitable[str]], description: str) -> BaseTool:
        return StructuredTool.from_function(
            coroutine=function,
            name=function.__name__,
            description=description,
            handle_tool_error=True,
        )

    return [
        tool(
            ask_data,
            "Answer one question from the organisation's data or documents: a "
            "number, a ranking, a trend, a chart, a list of records, or what a "
            "document says. It picks the metrics and runs the query. Pass the "
            "member's question word for word when it is complete by itself; "
            "otherwise ask one complete question, naming the period and "
            "filters. Copy a citation mark such as [1] from its answer with "
            "what it cites, and never write one that its answer does not have.",
        ),
        tool(
            cypher,
            "Run one read-only Cypher statement on the ontology graph: terms, "
            "tables, columns, metrics, processes, business rules and how they "
            "relate. Not for the rows of the data.",
        ),
        tool(
            search_ontology,
            "Find terms, tables, columns and suggested questions by words in "
            "their name, synonyms or description. It does not look at metrics, "
            "processes, steps, roles, systems or business rules: use cypher "
            "for those.",
        ),
    ]
