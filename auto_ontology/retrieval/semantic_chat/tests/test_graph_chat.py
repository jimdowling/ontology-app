# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""A ``graph`` reply in chat (HWORKS-3744), against the fake gateway serving
the generated wwi project with a scripted plan: what the plan is told of
the graph queries, the answer from one with no query of the data, a reply
the check refuses repaired, a name that fits nothing, and a graph answer
as an earlier turn of a conversation."""

from __future__ import annotations

import json
from typing import Any

import pytest

from auto_ontology.retrieval.semantic_chat import earlier, graph_queries, plan
from auto_ontology.retrieval.semantic_chat.chat import GRAPH, REPAIRS
from auto_ontology.retrieval.semantic_chat.tests.support import (
    FakeAsk,
    chat,
    events,
    reply,
    result,
    wwi_system,
)


def graph(**fields: Any) -> plan.GraphAsked:
    values: dict[str, Any] = dict.fromkeys(plan.GraphAsked.model_fields)
    values.update(fields)
    return plan.GraphAsked(**values)


def queries() -> graph_queries.GraphQueries:
    return graph_queries.GraphQueries(hidden=set, search=lambda _t, _l: [])


def _gateway(fake: Any) -> list[Any]:
    return [call for call in fake.calls if call[0] in ("sql", "execute")]


def test_the_plan_is_told_when_to_ask_the_graph_and_how() -> None:
    fake, _ = wwi_system()
    ask = FakeAsk([reply("graph", graph=graph(query="count", type="Table"))])

    events(chat(fake, ask, graph=queries()), "How many tables are there?")

    system = str(ask.asked[0][0].content)
    assert "- graph: a question about the ontology's structure" in system
    assert "graph names one query: count, the items of type; list," in system
    assert "type is one of Term, Acronym, Process, Step, Role, System" in system
    assert '"How many processes are there?" is count of Process.' in system
    assert '"What does backorder mean?" is information.' in system
    assert "graph or information: information answers what a term means" in system
    assert '"the returns process" is name "returns"' in system


def test_a_graph_reply_is_answered_from_the_graph_with_no_query_of_the_data() -> None:
    fake, _ = wwi_system()
    ask = FakeAsk([reply("graph", graph=graph(query="list", type="Table"))])

    found = events(chat(fake, ask, graph=queries()), "List the tables")
    answer = result(found)

    assert answer["response"] == "There are 7 tables:"
    rows = json.loads(answer["sql_response_from_db"][0])
    assert [row["name"] for row in rows][:2] == ["sales_cities", "sales_crm_accounts"]
    assert answer["sql_columns"] == ["name", "type", "state", "id", "focus"]
    assert answer["as_table"] is True
    record = answer["semantic_query"]
    assert record["kind"] == "graph"
    assert (record["rows"], record["cut"]) == (7, False)
    assert record["graph"]["query"] == "list"
    assert record["graph"]["parameters"] == {
        "type": "Table",
        "offset": 0,
        "page_size": 50,
    }
    assert record["request"] is None
    steps = [(e["node"], e["phase"]) for e in found if e["type"] == "step"]
    assert (GRAPH, "start") in steps and (GRAPH, "end") in steps
    assert _gateway(fake) == []


def test_a_count_is_one_row_and_its_sentence() -> None:
    fake, _ = wwi_system()
    ask = FakeAsk([reply("graph", graph=graph(query="count", type="Term"))])

    answer = result(events(chat(fake, ask, graph=queries()), "How many Terms?"))

    assert json.loads(answer["sql_response_from_db"][0]) == [
        {"type": "Term", "count": 7}
    ]
    assert answer["response"] == "There are 7 Terms."


def test_a_graph_reply_the_check_refuses_is_repaired() -> None:
    fake, _ = wwi_system()
    ask = FakeAsk(
        [
            reply("graph", graph=graph(query="triangles", type="Table")),
            reply("graph", graph=None),
            reply("graph", graph=graph(query="count", type="Table")),
        ]
    )

    answer = result(events(chat(fake, ask, graph=queries()), "How many tables?"))

    assert answer["response"] == "There are 7 tables."
    told = str(ask.asked[1][-1].content)
    assert told.startswith(
        "The graph query cannot run: query 'triangles' is none of count, list, "
        "neighbours, process, path, gaps."
    )
    assert "graph, the query and its parameters" in str(ask.asked[2][-1].content)


def test_a_graph_reply_refused_after_every_repair_ends_in_words() -> None:
    fake, _ = wwi_system()
    ask = FakeAsk([reply("graph", graph=None)] * (REPAIRS + 1))

    answer = result(events(chat(fake, ask, graph=queries()), "How many tables?"))

    assert answer["semantic_query"]["kind"] == "refused"
    assert "a graph reply needs graph" in answer["response"]


def test_a_name_that_fits_nothing_is_said_and_runs_no_query() -> None:
    fake, _ = wwi_system()
    ask = FakeAsk([reply("graph", graph=graph(query="process", name="zebra"))])

    answer = result(
        events(chat(fake, ask, graph=queries()), "Steps of the zebra process?")
    )

    assert answer["response"] == (
        'No process of the ontology is named "zebra", so no query ran.'
    )
    assert answer["sql_response_from_db"] is None
    assert "as_table" not in answer
    record = answer["semantic_query"]
    assert record["graph"]["ran"] is False
    assert record["rows"] is None


def test_a_graph_query_past_its_time_ends_the_question_with_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake, _ = wwi_system()
    monkeypatch.setattr(graph_queries, "TIMEOUT_SECONDS", -1.0)
    ask = FakeAsk([reply("graph", graph=graph(query="count", type="Table"))])

    found = events(chat(fake, ask, graph=queries()), "How many tables?")

    assert found[-1]["type"] == "error"
    assert found[-1]["message"].startswith("The graph query ran past -1 s")


GRAPH_ROWS = [
    {"name": "sales_orders", "type": "Table", "state": None, "id": "t-1"},
    {"name": "sales_order_lines", "type": "Table", "state": None, "id": "t-2"},
]
GRAPH_RECORD = {
    "query": "list",
    "parameters": {"type": "Table", "offset": 0, "page_size": 50},
    "resolved": {},
    "rows": 2,
    "total": 2,
    "cut": False,
    "ran": True,
}
GRAPH_TURN = {
    "question": "List the tables",
    "response": "There are 2 tables:",
    "sql_code": None,
    "semantic_query": {"kind": "graph", "graph": GRAPH_RECORD},
    "message_id": "m-1",
    "shown": {
        "shown": "table",
        "columns": list(GRAPH_ROWS[0]),
        "rows": GRAPH_ROWS,
        "title": None,
    },
}


def test_an_earlier_graph_turn_is_shown_to_the_plan_with_its_query() -> None:
    fake, _ = wwi_system()
    ask = FakeAsk(
        [
            reply(
                "graph",
                refers_to=1,
                graph=graph(query="list", type="Table", offset=50),
            )
        ]
    )

    answer = result(
        events(
            chat(fake, ask, graph=queries()), "and the next page?", history=[GRAPH_TURN]
        )
    )

    prompt = ask.prompt()
    assert (
        'Graph query: {"query": "list", "type": "Table", "offset": 0, "page_size": 50}'
        in prompt
    )
    assert "Result shown as a table: 2 rows, columns name, type, state, id:" in prompt
    assert answer["semantic_query"]["refers_to"] == {
        "turn": 1,
        "message_id": "m-1",
        "question": "List the tables",
    }
    assert answer["semantic_query"]["graph"]["parameters"]["offset"] == 50


def test_a_graph_answer_is_drawn_again_from_its_rows_with_its_query() -> None:
    fake, _ = wwi_system()
    ask = FakeAsk(
        [
            reply(
                "redraw",
                refers_to=1,
                chart=plan.ChartAsked(type="table", x=None, y=None, hue=None),
            )
        ]
    )

    answer = result(
        events(chat(fake, ask, graph=queries()), "as a table", history=[GRAPH_TURN])
    )

    assert json.loads(answer["sql_response_from_db"][0]) == GRAPH_ROWS
    assert answer["semantic_query"]["kind"] == "redraw"
    assert answer["semantic_query"]["graph"] == GRAPH_RECORD
    assert _gateway(fake) == []


def test_a_question_about_a_graph_answer_is_answered_from_its_rows() -> None:
    fake, _ = wwi_system()
    asked: list[str] = []

    def write(prompt: str) -> str:
        asked.append(prompt)
        return "From the result shown: 2 tables, sales_orders first."

    ask = FakeAsk([reply("about_result", refers_to=1)])

    answer = result(
        events(
            chat(fake, ask, graph=queries(), write=write),
            "which one is first?",
            history=[GRAPH_TURN],
        )
    )

    assert answer["semantic_query"]["kind"] == "about_result"
    assert answer["response"].startswith("From the result shown")
    assert (
        'Its graph query: {"query": "list", "type": "Table", "offset": 0, '
        '"page_size": 50}' in asked[0]
    )


def test_earlier_reads_a_graph_turns_query() -> None:
    [turn] = earlier.turns([GRAPH_TURN])

    assert turn.graph == GRAPH_RECORD
    assert turn.request is None
    assert turn.rows == tuple(GRAPH_ROWS)
