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


def build(
    chat: Engine, member: str, session: str, sources: Sources, *, plan: Plan
) -> list[BaseTool]:
    """The tools of a turn ``member`` asked with ``session``, recording in
    ``sources`` what the planner's answers drew on.

    The semantic layer's are the app's and not the agent SDK's, which read as
    the user the deployment runs as: the app asks with the member's token."""
    # The app takes one question of a conversation at a time.
    asking = asyncio.Lock()

    async def call(
        method: str,
        path: str,
        body: Any = None,
        params: dict[str, str] | None = None,
        changes: bool = False,
    ) -> Any:
        try:
            return await chat.call(
                method,
                path,
                member=member,
                session=session,
                body=body,
                params=params,
                changes=changes,
            )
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
                for key in (
                    "kind",
                    "table",
                    "metrics",
                    "group_by",
                    "statement",
                    "sql",
                    "draft",
                    "state",
                )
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

    async def change_ontology(**change: Any) -> str:
        found = await call(
            "POST",
            "/api/agent/operations",
            Change.model_validate(change).model_dump(mode="json", exclude_none=True),
            changes=True,
        )
        return _json(found["data"])

    async def write_context(path: str, body: str) -> str:
        await call(
            "POST", "/api/context/file", {"path": path, "body": body}, changes=True
        )
        return _json({"done": [f"Wrote the context file {path}"]})

    async def delete_context(path: str) -> str:
        await call("DELETE", "/api/context/file", params={"path": path}, changes=True)
        return _json({"done": [f"Deleted the context file {path}"]})

    async def search_ontology(words: str) -> str:
        found = await call(
            "POST",
            "/api/search/global-search",
            {"search_term": words, "filters": {"description": True}},
        )
        return _json(found)

    async def semantic(**asked: Any) -> str:
        return _json(await call("POST", "/api/agent/semantic", asked))

    async def list_tables() -> str:
        return await semantic(read="tables")

    async def list_metrics() -> str:
        return await semantic(read="metrics")

    async def get_semantic_catalog(table: str) -> str:
        return await semantic(read="table", table=table)

    async def query_semantic_layer(sql: str, limit: int = _LIMIT) -> str:
        return await semantic(read="rows", sql=sql, limit=limit)

    # Imported here: the operations' models load the model settings, which
    # Brain.load sets before the first turn.
    from auto_ontology.server.agent_operations.router import AgentOperations as Change
    from auto_ontology.server.commands.interpret import fields
    from auto_ontology.server.commands.operations import PROCESSES, TAXONOMY

    def tool(
        function: Callable[..., Awaitable[str]],
        description: str,
        schema: type[Any] | None = None,
    ) -> BaseTool:
        return StructuredTool.from_function(
            coroutine=function,
            name=function.__name__,
            description=description,
            args_schema=schema,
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
            list_tables,
            "List the ontology's tables that the member may read: each one's "
            "name and description.",
        ),
        tool(
            list_metrics,
            "List the metrics of the semantic layer: each one's name, "
            "<table>.<metric>, its label and description, and what a query "
            "of it must group by.",
        ),
        tool(
            get_semantic_catalog,
            "List what a query of one table of the semantic layer can read: "
            "its metrics, and the fields it can select, group and filter by, "
            "a related table's by its path, as customer.country.",
        ),
        tool(
            query_semantic_layer,
            "Run one MetricFlow SQL statement and return its rows, those the "
            "member may read. It is SQL over one table of "
            "get_semantic_catalog: read a metric with AGG(<metric>) and a "
            "related table's field by its path, with no JOIN, as SELECT "
            "customer.country, DATE_TRUNC('month', ordered_at) AS month, "
            "AGG(revenue) AS revenue FROM orders GROUP BY 1, 2 ORDER BY 3 "
            "DESC LIMIT 20. To look at a table's rows, name its fields: SELECT "
            "order_id, status FROM orders LIMIT 10. A count, a total or an "
            "average is a metric, read with AGG: never count or add up listed "
            "rows, which stop at the limit. ask_data comes first: its answer "
            "is kept for the member to open.",
        ),
        tool(
            cypher,
            "Run one read-only Cypher statement on the ontology graph: terms, "
            "tables, columns, metrics, processes, business rules and how they "
            "relate. Not for the rows of the data.",
        ),
        tool(
            change_ontology,
            "Change the ontology for the member, at once and in one change "
            "that can be undone: add, rename, define or remove Terms, IS_A "
            "and PART_OF between them, certify or reject what documents "
            "stated (terms); processes, their steps, roles, systems and "
            "business rules (processes); other names added to a Term or taken "
            "from it (synonyms), which keeps the rest; new "
            "acronyms. Name things as the ontology names them; a change cannot "
            "name what another change of the same call adds. Say what you "
            "changed in your answer.\n\nThe operations of terms, and their "
            f"fields:\n{fields(TAXONOMY)}\n\nThe operations of processes, and "
            f"their fields:\n{fields(PROCESSES)}",
            Change,
        ),
        tool(
            write_context,
            "Write a context file, replacing the one at the path: AGENTS.md "
            "(read on every turn), skills/<name>/SKILL.md and its "
            "skills/<name>/references/<file>.md (procedures for kinds of "
            "questions), policies/<file>.md (rules every answer follows; a "
            "Data owner's alone) or guides/<file>.md (how the organisation "
            "works). Paths are lower case. A SKILL.md starts with front matter "
            "between --- lines: name: <the skill's directory> and description: "
            "when to use it. /context/ shows the change once the next copy of "
            "the ontology is built, in about a minute. Write the whole file.",
        ),
        tool(delete_context, "Delete the context file at the path."),
        tool(
            search_ontology,
            "Find terms, tables, columns and suggested questions by words in "
            "their name, synonyms or description. It does not look at metrics, "
            "processes, steps, roles, systems or business rules: use cypher "
            "for those.",
        ),
    ]
