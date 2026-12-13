# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""Applying a command's preview to the wwi order desk's handbook in the
session's store: each operation, what the documents job does after it,
and what an apply refuses."""

from __future__ import annotations

import dataclasses
import os
from collections.abc import Iterator
from typing import Any

import pytest
from pydantic import ValidationError

from auto_ontology.dal import commands as dal
from auto_ontology.dal import documents as graph
from auto_ontology.dal import terms as terms_dal
from auto_ontology.dal.tests.builders import Ontology, built
from auto_ontology.documents.items import Extraction, ProcessItem, StepItem
from auto_ontology.retrieval.semantic_chat import graph_queries
from auto_ontology.server.commands import apply, interpret
from auto_ontology.server.commands.operations import PROCESSES, TAXONOMY, Planned
from auto_ontology.server.commands.tests import desk
from auto_ontology.server.commands.tests.test_commands_interpret import (
    processes,
    taxonomy,
)
from auto_ontology.store import cypher

BY = "anna"


@pytest.fixture(autouse=True)
def require_store() -> None:
    if not os.environ.get("MYSQL_USER"):
        pytest.skip("MYSQL_* not set")


@pytest.fixture
def ontology() -> Iterator[Ontology]:
    yield from built()


@pytest.fixture
def ids(ontology: Ontology) -> dict[str, Any]:
    desk.write()
    return desk.ids()


def _plan(
    tab: str, *operations: dict[str, Any], selected: str | None = None
) -> list[Planned]:
    model = taxonomy(*operations) if tab == TAXONOMY else processes(*operations)
    plan = interpret.interpret(tab, "a command", selected=selected, ask=model)
    assert plan.operations, plan.answer
    return plan.operations


def _run(
    tab: str, *operations: dict[str, Any], command: str = "a command"
) -> apply.Outcome:
    return apply.apply(tab, command, _plan(tab, *operations), by=BY)


def _edges() -> dict[tuple[str, str, str], dict[str, Any]]:
    names = {
        row["id"]: row["name"]
        for row in cypher.read("MATCH (t:Term) RETURN t.id AS id, t.name AS name")
    }
    return {
        (names[e["source"]], e["kind"], names[e["target"]]): e for e in dal.hierarchy()
    }


def _picking() -> dict[str, Any]:
    (found,) = [p for p in dal.processes() if p["name"].startswith("Picking")]
    return found


def _steps() -> list[tuple[int, str, str]]:
    return [(s["position"], s["text"], s["state"]) for s in _picking()["steps"]]


# region Taxonomy


def test_an_edge_added_is_a_certified_statement_the_views_and_chat_read(
    ids: dict[str, Any],
) -> None:
    outcome = _run(
        TAXONOMY,
        {
            "op": "add_edge",
            "relation": "IS_A",
            "narrower": "Pick wave",
            "broader": "Order",
        },
        command="pick wave is a kind of order",
    )

    assert outcome.done == ["Add Pick wave IS_A Order"] and outcome.skipped == []
    edge = _edges()[("Pick wave", "IS_A", "Order")]
    assert (edge["state"], edge["document_id"]) == ("certified", None)
    (stamp,) = cypher.read(
        "MATCH ()-[r:IS_A]->() WHERE r.id = $id RETURN r.decided_by AS by, r.src AS src,"
        " r.src_ref AS ref",
        id=edge["id"],
    )
    assert stamp == {
        "by": BY,
        "src": "person",
        "ref": "command: pick wave is a kind of order",
    }
    drawn = {link["id"] for link in graph.document_graph()["links"]}
    assert edge["id"] in drawn
    said = graph.broader_and_narrower([ids["Pick wave"]])
    assert [row["id"] for row in said] == [edge["id"]]


def test_an_edge_stated_already_or_closing_a_cycle_is_skipped(
    ids: dict[str, Any],
) -> None:
    outcome = _run(
        TAXONOMY,
        {
            "op": "add_edge",
            "relation": "IS_A",
            "narrower": "Backorder",
            "broader": "Order line",
        },
        {
            "op": "add_edge",
            "relation": "IS_A",
            "narrower": "Order line",
            "broader": "Pick wave",
        },
        {
            "op": "add_edge",
            "relation": "IS_A",
            "narrower": "Pick wave",
            "broader": "Backorder",
        },
    )

    assert outcome.done == ["Add Order line IS_A Pick wave"]
    assert outcome.skipped == [
        {"summary": "Add Backorder IS_A Order line", "reason": "It is stated already."},
        {
            "summary": "Add Pick wave IS_A Backorder",
            "reason": "It would close a cycle of IS_A.",
        },
    ]
    assert ("Pick wave", "IS_A", "Backorder") not in _edges()


def test_certifying_a_rejected_edge_that_would_close_a_cycle_is_skipped(
    ids: dict[str, Any],
) -> None:
    _run(
        TAXONOMY,
        {
            "op": "reject",
            "target": "edge",
            "relation": "IS_A",
            "narrower": "Backorder",
            "broader": "Order line",
        },
    )
    _run(
        TAXONOMY,
        {
            "op": "add_edge",
            "relation": "IS_A",
            "narrower": "Order line",
            "broader": "Backorder",
        },
    )

    outcome = _run(
        TAXONOMY,
        {
            "op": "certify",
            "target": "edge",
            "relation": "IS_A",
            "narrower": "Backorder",
            "broader": "Order line",
        },
    )

    assert outcome.done == []
    assert outcome.skipped == [
        {
            "summary": "Certify Backorder IS_A Order line",
            "reason": "It would close a cycle of IS_A.",
        }
    ]
    edges = _edges()
    assert edges[("Backorder", "IS_A", "Order line")]["state"] == "rejected"
    assert edges[("Order line", "IS_A", "Backorder")]["state"] == "certified"
    again = _run(
        TAXONOMY,
        {
            "op": "add_edge",
            "relation": "IS_A",
            "narrower": "Backorder",
            "broader": "Order line",
        },
    )
    assert again.skipped[0]["reason"] == "It would close a cycle of IS_A."


def test_removing_a_documents_edge_rejects_it_for_good_and_a_persons_goes(
    ids: dict[str, Any],
) -> None:
    _run(
        TAXONOMY,
        {
            "op": "add_edge",
            "relation": "PART_OF",
            "narrower": "Order line",
            "broader": "Order",
        },
    )
    outcome = _run(
        TAXONOMY,
        {
            "op": "remove_edge",
            "relation": "IS_A",
            "narrower": "Backorder",
            "broader": "Order line",
        },
        {
            "op": "remove_edge",
            "relation": "PART_OF",
            "narrower": "Order line",
            "broader": "Order",
        },
    )

    assert len(outcome.done) == 2
    edges = _edges()
    assert edges[("Backorder", "IS_A", "Order line")]["state"] == "rejected"
    assert ("Order line", "PART_OF", "Order") not in edges
    desk.write()
    assert _edges()[("Backorder", "IS_A", "Order line")]["state"] == "rejected"


def _term(name: str) -> dict[str, Any] | None:
    found = cypher.read(
        "MATCH (t:Term) WHERE t.name = $name AND t.source = 'document'\n"
        "RETURN t.id AS id, t.description AS description, t.state AS state,\n"
        "  t.name_certified AS name_certified, t.decided_by AS decided_by",
        name=name,
    )
    return found[0] if found else None


def test_a_term_is_added_renamed_defined_and_removed(
    ontology: Ontology, ids: dict[str, Any]
) -> None:
    def refused(operation: dict[str, Any]) -> str:
        return interpret.interpret(
            TAXONOMY, "a command", ask=taxonomy(operation)
        ).answer

    added = _run(
        TAXONOMY,
        {"op": "add_term", "name": "Cross-dock", "text": "Goods moved dock to dock."},
        {"op": "add_term", "name": "Tote"},
    )
    linked = _run(
        TAXONOMY,
        {
            "op": "add_edge",
            "relation": "PART_OF",
            "narrower": "tote",
            "broader": "Pick wave",
        },
        {"op": "rename_term", "name": "Cross-dock", "text": "Cross-docking"},
        {"op": "define_term", "name": "Backorder", "text": "A line awaiting stock."},
    )

    assert added.done == [
        "Add the Term Cross-dock: 'Goods moved dock to dock.'",
        "Add the Term Tote",
    ]
    assert linked.done == [
        "Add Tote PART_OF Pick wave",
        "Rename the Term Cross-dock to Cross-docking",
        "Define Backorder as 'A line awaiting stock.'",
    ]
    assert linked.skipped == []
    cross = _term("Cross-docking")
    assert (
        cross["description"],
        cross["state"],
        cross["name_certified"],
        cross["decided_by"],
    ) == ("Goods moved dock to dock.", "certified", True, BY)
    assert _term("Backorder")["description"] == "A line awaiting stock."
    shown = {term["name"]: term["source"] for term in dal.terms()}
    assert shown["Tote"] == shown["Cross-docking"] == "document"
    assert refused({"op": "add_term", "name": "tote"}) == (
        "A Term named 'tote' exists already. Nothing was changed."
    )
    assert refused({"op": "rename_term", "name": "Tote", "text": "Backorder"}) == (
        "A Term named 'Backorder' exists already. Nothing was changed."
    )

    removed = _run(
        TAXONOMY,
        {"op": "remove_term", "name": "Tote"},
        {"op": "remove_term", "name": "Order line"},
    )
    # Reading the document again does not bring its Term back.
    desk.write()

    assert removed.done == ["Remove the Term Tote", "Remove the Term Order line"]
    # The person's Term is deleted with its edge, the document's rejected.
    assert _term("Tote") is None
    assert _term("Order line")["state"] == "rejected"
    assert "Order line" not in {term["name"] for term in dal.terms()}
    again = _run(TAXONOMY, {"op": "add_term", "name": "Order line"})
    assert again.done == ["Add the Term Order line"]
    assert _term("Order line")["state"] == "certified"

    schema = ontology.schema(ontology.database(f"wwi-{ontology.prefix}"))
    ontology.term("Shipment", represents=[ontology.table(schema, "shipments")])
    assert refused({"op": "remove_term", "name": "Shipment"}) == (
        "Shipment stands for a table, and compile makes it again: it cannot be "
        "removed. Nothing was changed."
    )


def test_terms_and_edges_are_certified_and_rejected(
    ids: dict[str, Any], ontology: Ontology
) -> None:
    schema = ontology.schema(ontology.database(f"wwi-data-{ontology.prefix}"))
    ontology.term("Shipment", represents=[ontology.table(schema, "shipments")])

    certified = _run(
        TAXONOMY,
        {"op": "certify", "target": "term", "name": "Pick wave"},
        {"op": "certify", "target": "term", "name": "Shipment"},
        {
            "op": "certify",
            "target": "edge",
            "relation": "IS_A",
            "narrower": "Backorder",
            "broader": "Order line",
        },
    )
    rejected = _run(TAXONOMY, {"op": "reject", "target": "term", "name": "Shipment"})

    assert len(certified.done) == 3
    terms = {term["name"]: term for term in dal.terms()}
    assert terms["Pick wave"]["state"] == "certified"
    (flags,) = cypher.read(
        "MATCH (t:Term {id: $id}) RETURN t.name_certified AS n, t.description_certified AS d",
        id=terms["Shipment"]["id"],
    )
    assert flags == {"n": True, "d": True}
    assert _edges()[("Backorder", "IS_A", "Order line")]["state"] == "certified"
    assert rejected.done == []
    assert rejected.skipped[0]["reason"].endswith(apply.FROM_DATA)


def test_certify_all_decides_what_nobody_decided(ids: dict[str, Any]) -> None:
    graph.reject("Term", ids["Order line"], by=BY)

    outcome = _run(TAXONOMY, {"op": "certify_all"})

    assert outcome.done == ["Certify 2 statements shown that nobody decided"]
    states = {term["name"]: term["state"] for term in dal.terms()}
    assert states["Backorder"] == "certified"
    assert "Order line" not in states
    assert _edges()[("Backorder", "IS_A", "Order line")]["state"] == "certified"


# endregion
# region Processes


def test_a_role_renamed_keeps_its_name_when_the_document_is_read_again(
    ids: dict[str, Any],
) -> None:
    outcome = _run(
        PROCESSES, {"op": "rename_role", "name": "Picker", "text": "Order picker"}
    )

    assert outcome.done == ["Rename the role Picker to Order picker"]
    desk.write()
    roles = {role["id"]: role for role in dal.roles()}
    assert (roles[ids["Picker"]]["name"], roles[ids["Picker"]]["state"]) == (
        "Order picker",
        "certified",
    )


def _performers() -> dict[int, list[tuple[str, str]]]:
    """Who the Processes view shows on each step of Picking: each role's
    name and the state of the statement that says so."""
    (picking,) = graph.process_view()["processes"]
    return {
        step["position"]: sorted(
            (role["name"], role["via"]["state"]) for role in step["roles"]
        )
        for step in picking["steps"]
    }


def test_a_role_is_put_on_a_step_added_when_new_and_taken_off(
    ids: dict[str, Any],
) -> None:
    outcome = _run(
        PROCESSES,
        {"op": "assign_role", "name": "packer", "process": "Picking", "position": 1},
        {"op": "assign_role", "name": "Checker", "process": "Picking", "position": 2},
        {"op": "unassign_role", "name": "Picker", "process": "Picking", "position": 2},
    )

    assert outcome.done == [
        "Have Packer perform step 1 of Picking",
        "Add the role Checker and have it perform step 2 of Picking",
        "Take Picker off step 2 of Picking",
    ]
    assert outcome.skipped == []
    assert _performers() == {
        1: [("Packer", "certified"), ("Picker", "extracted")],
        2: [("Checker", "certified")],
        3: [("Packer", "extracted")],
    }
    roles = {role["name"]: role["state"] for role in dal.roles()}
    assert roles["Checker"] == "certified"
    # The document's own statement is rejected, so reading it again keeps it off.
    desk.write()
    assert _performers()[2] == [("Checker", "certified")]
    steps = {step["position"]: step["roles"] for step in _picking()["steps"]}
    assert ids["Picker"] not in steps[2] and ids["Packer"] in steps[1]

    back = _run(
        PROCESSES,
        {"op": "assign_role", "name": "Picker", "process": "Picking", "position": 2},
        {"op": "unassign_role", "name": "Checker", "process": "Picking", "position": 2},
    )

    assert back.skipped == []
    assert _performers()[2] == [("Picker", "certified")]
    assert cypher.read(
        "MATCH (:Role {name: 'Checker'})-[r:PERFORMS]->(:Step) RETURN count(r) AS n"
    ) == [{"n": 0}]


def test_a_role_added_under_the_first_name_of_a_renamed_one_is_another_role(
    ids: dict[str, Any],
) -> None:
    _run(PROCESSES, {"op": "rename_role", "name": "Picker", "text": "Order picker"})

    outcome = _run(
        PROCESSES,
        {"op": "assign_role", "name": "Picker", "process": "Picking", "position": 3},
        {"op": "assign_role", "name": "picker", "process": "Picking", "position": 2},
    )

    assert outcome.done == [
        "Add the role Picker and have it perform step 3 of Picking",
        "Add the role picker and have it perform step 2 of Picking",
    ]
    # The second command finds the role the first one added.
    named = [role for role in dal.roles() if role["name"].lower() == "picker"]
    assert len(named) == 1 and named[0]["id"] != ids["Picker"]
    assert _performers() == {
        1: [("Order picker", "extracted")],
        2: [("Order picker", "extracted"), ("Picker", "certified")],
        3: [("Packer", "extracted"), ("Picker", "certified")],
    }


def _uses() -> dict[int, list[tuple[str, str]]]:
    """The systems the Processes view shows on each step of Picking: each
    one's name and the state of the statement that says so."""
    (picking,) = graph.process_view()["processes"]
    return {
        step["position"]: sorted(
            (system["name"], system["via"]["state"]) for system in step["systems"]
        )
        for step in picking["steps"]
    }


def test_a_steps_systems_are_put_on_it_renamed_and_removed(
    ontology: Ontology,
) -> None:
    handbook = desk.handbook()
    (picking,) = handbook.processes
    scanned = dataclasses.replace(picking.steps[1], systems=("Scanner",))
    steps = (picking.steps[0], scanned, picking.steps[2])
    stated = dataclasses.replace(
        handbook, processes=[dataclasses.replace(picking, steps=steps)]
    )
    desk.write(stated)

    outcome = _run(
        PROCESSES,
        {"op": "assign_system", "system": "WMS", "process": "Picking", "position": 1},
        {
            "op": "assign_system",
            "system": "scanner",
            "process": "Picking",
            "position": 3,
        },
        {"op": "unassign_system", "process": "Picking", "position": 2},
        {
            "op": "add_step",
            "process": "Picking",
            "text": "The carrier collects the order.",
            "name": "Driver",
            "system": "wms",
        },
    )

    assert outcome.done == [
        "Add the system WMS and have step 1 of Picking use it",
        "Have step 3 of Picking use Scanner",
        "Have step 2 of Picking no longer use Scanner",
        "Add step 4 to Picking: 'The carrier collects the order.', performed by "
        "Driver, using wms",
    ]
    assert outcome.skipped == []
    assert _uses() == {
        1: [("WMS", "certified")],
        2: [],
        3: [("Scanner", "certified")],
        4: [("WMS", "certified")],
    }
    # The document's statement is rejected: reading it again keeps it off step 2.
    desk.write(stated)
    assert _uses()[2] == []
    assert _answer(
        {"op": "assign_system", "system": "WMS", "process": "Picking", "position": 1}
    ) == ("WMS is used by step 1 of Picking already. Nothing was changed.")
    assert _answer({"op": "unassign_system", "process": "Picking", "position": 2}) == (
        "No system is used by step 2 of Picking. Nothing was changed."
    )

    changed = _run(
        PROCESSES,
        {"op": "rename_system", "system": "WMS", "text": "Warehouse system"},
        {"op": "certify", "target": "system", "system": "Scanner"},
    )
    removed = _run(
        PROCESSES,
        {"op": "remove_system", "system": "Warehouse system"},
        {"op": "remove_system", "system": "Scanner"},
    )

    assert changed.done == [
        "Rename the system WMS to Warehouse system",
        "Certify the system Scanner",
    ]
    assert removed.done == [
        "Remove the system Warehouse system",
        "Remove the system Scanner",
    ]
    # The person's system is deleted, the document's rejected.
    assert {system["name"]: system["state"] for system in dal.systems()} == {
        "Scanner": "rejected"
    }
    assert _uses() == {1: [], 2: [], 3: [], 4: []}


def _answer(*operations: dict[str, Any], **more: Any) -> str:
    return interpret.interpret(
        PROCESSES, "a command", ask=processes(*operations, **more)
    ).answer


def test_a_process_is_added_built_and_a_persons_one_is_deleted_with_its_steps(
    ids: dict[str, Any],
) -> None:
    added = _run(PROCESSES, {"op": "add_process", "text": "Returns"})
    built = _run(
        PROCESSES,
        {
            "op": "add_step",
            "process": "Returns",
            "text": "The agent registers the return.",
            "name": "Agent",
        },
        {
            "op": "add_step",
            "process": "Returns",
            "text": "The packer restocks the goods.",
            "name": "packer",
        },
    )

    assert added.done == ["Add the process Returns"]
    assert built.done == [
        "Add step 1 to Returns: 'The agent registers the return.', performed by Agent",
        "Add step 2 to Returns: 'The packer restocks the goods.', performed by packer",
    ]
    shown = {p["name"]: p for p in graph.process_view()["processes"]}
    assert (shown["Returns"]["state"], shown["Returns"]["documents"]) == (
        "certified",
        [],
    )
    assert [
        (step["position"], step["text"], [role["name"] for role in step["roles"]])
        for step in shown["Returns"]["steps"]
    ] == [
        (1, "The agent registers the return.", ["Agent"]),
        (2, "The packer restocks the goods.", ["Packer"]),
    ]
    assert _answer({"op": "add_process", "text": "returns"}) == (
        "A process named 'returns' exists already. Nothing was changed."
    )
    assert _answer({"op": "add_rule", "process": "Returns", "text": "A rule."}) == (
        "Returns was added here and belongs to no document, so it takes no "
        "business rule. Nothing was changed."
    )

    removed = _run(PROCESSES, {"op": "remove_process", "process": "Returns"})

    assert removed.done == ["Remove the process Returns and its 2 steps"]
    assert [p["name"] for p in dal.processes()] == ["Picking"]
    assert cypher.read(
        "MATCH (s:Step) WHERE s.text STARTS WITH 'The agent' RETURN count(s) AS n"
    ) == [{"n": 0}]
    assert "Agent" in {role["name"] for role in dal.roles()}


def test_a_documents_process_removed_is_rejected_and_shown_nowhere(
    ids: dict[str, Any],
) -> None:
    outcome = _run(PROCESSES, {"op": "remove_process", "name": "Picking"})
    # Reading the document again does not bring it back.
    desk.write()

    assert outcome.done == ["Remove the process Picking and its 3 steps"]
    assert graph.process_view()["processes"] == []
    assert [(p["name"], p["state"]) for p in dal.processes()] == [
        ("Picking", "rejected")
    ]
    queries = graph_queries.GraphQueries(hidden=set, search=lambda _text, _labels: [])
    counted = interpret.interpret(
        PROCESSES,
        "how many steps are there",
        ask=processes(question={"query": "count", "type": "Step"}),
        answering=queries.answer,
    )
    assert counted.answer == "There are no steps."
    assert _answer({"op": "add_process", "text": "Picking"}) == (
        "The process Picking was rejected: certify it to bring it back. "
        "Nothing was changed."
    )


def test_a_role_removed_is_rejected_or_deleted_and_performs_nothing(
    ids: dict[str, Any],
) -> None:
    _run(
        PROCESSES,
        {"op": "assign_role", "name": "Checker", "process": "Picking", "position": 1},
    )

    removed = _run(
        PROCESSES,
        {"op": "remove_role", "name": "Checker"},
        {"op": "remove_role", "name": "Packer"},
    )

    assert removed.done == ["Remove the role Checker", "Remove the role Packer"]
    roles = {role["name"]: role["state"] for role in dal.roles()}
    assert roles == {"Packer": "rejected", "Picker": "extracted"}
    assert _performers() == {
        1: [("Picker", "extracted")],
        2: [("Picker", "extracted")],
        3: [],
    }


def test_a_role_that_performs_the_step_already_or_does_not_plans_nothing(
    ids: dict[str, Any],
) -> None:
    def answer(op: str, name: str | None, position: int, process: str) -> str:
        return interpret.interpret(
            PROCESSES,
            "a command",
            ask=processes(
                {"op": op, "name": name, "process": process, "position": position}
            ),
        ).answer

    dal.decide_nodes(dal.ROLE, [ids["Packer"]], "rejected", by=BY)

    assert answer("assign_role", "Picker", 1, "Picking") == (
        "Picker performs step 1 of Picking already. Nothing was changed."
    )
    assert answer("unassign_role", "Picker", 3, "Picking") == (
        "Picker does not perform step 3 of Picking. Nothing was changed."
    )
    assert answer("unassign_role", "Checker", 1, "Picking") == (
        "I found no role 'Checker'. Nothing was changed."
    )
    assert answer("assign_role", "Packer", 1, "Picking") == (
        "The role Packer was rejected: certify it first. Nothing was changed."
    )
    # Taken off with no name, the step's one role is meant, and the process
    # may be named as the view's line reads.
    (unnamed,) = _plan(
        PROCESSES,
        {"op": "unassign_role", "process": "Process Picking", "position": 1},
    )
    assert unnamed.summary == "Take Picker off step 1 of Picking"
    _run(
        PROCESSES,
        {"op": "assign_role", "name": "Checker", "process": "Picking", "position": 1},
    )
    assert answer("unassign_role", None, 1, "the picking process") == (
        "2 roles perform step 1 of Picking: Checker, Picker. Say which. "
        "Nothing was changed."
    )


def test_texts_are_rewritten_and_certified(ids: dict[str, Any]) -> None:
    _run(
        PROCESSES,
        {
            "op": "edit_text",
            "target": "step",
            "process": "Picking",
            "position": 2,
            "text": "Pick the goods by wave.",
        },
        {
            "op": "edit_text",
            "target": "process",
            "process": "Picking",
            "text": "Picking orders",
        },
    )
    desk.write()

    assert _picking()["name"] == "Picking orders"
    assert _steps()[1] == (2, "Pick the goods by wave.", "certified")


def test_steps_are_added_moved_and_removed_in_order(ids: dict[str, Any]) -> None:
    _run(
        PROCESSES,
        {
            "op": "add_step",
            "process": "Picking",
            "position": 2,
            "text": "Check the stock.",
        },
    )
    assert _steps() == [
        (1, "The picker prints the pick list.", "extracted"),
        (2, "Check the stock.", "certified"),
        (3, "The picker picks the goods.", "extracted"),
        (4, "The packer packs the order.", "extracted"),
    ]
    view = graph.process_view()
    (picking,) = view["processes"]
    assert [step["text"] for step in picking["steps"]][1] == "Check the stock."

    _run(
        PROCESSES,
        {"op": "move_step", "process": "Picking", "position": 4, "to_position": 1},
    )
    assert [text for _, text, _ in _steps()] == [
        "The packer packs the order.",
        "The picker prints the pick list.",
        "Check the stock.",
        "The picker picks the goods.",
    ]
    assert _steps()[0][2] == "certified"

    _run(PROCESSES, {"op": "remove_step", "process": "Picking", "position": 3})
    assert [text for _, text, _ in _steps()] == [
        "The packer packs the order.",
        "The picker prints the pick list.",
        "The picker picks the goods.",
    ]
    _run(PROCESSES, {"op": "remove_step", "process": "Picking", "position": 2})
    assert _steps()[1] == (2, "The picker prints the pick list.", "rejected")
    (picking,) = graph.process_view()["processes"]
    assert "The picker prints the pick list." not in [
        s["text"] for s in picking["steps"]
    ]


def test_steps_are_linked_and_unlinked_with_next(ids: dict[str, Any]) -> None:
    outcome = _run(
        PROCESSES,
        {"op": "link_steps", "process": "Picking", "position": 3, "to_position": 1},
        {"op": "unlink_steps", "process": "Picking", "position": 1, "to_position": 2},
    )
    desk.write()

    assert outcome.done == [
        "Link step 3 to step 1 of Picking",
        "Unlink step 1 to step 2 of Picking",
    ]
    loop = dal.links_between(
        dal.NEXT, (dal.STEP, ids["step 3"]), (dal.STEP, ids["step 1"])
    )
    assert [(link["state"], link["document_id"]) for link in loop] == [
        ("certified", None)
    ]
    (picking,) = graph.process_view()["processes"]
    following = {step["position"]: step["next"] for step in picking["steps"]}
    assert following == {1: [], 2: [ids["step 3"]], 3: [ids["step 1"]]}
    cut = dal.links_between(
        dal.NEXT, (dal.STEP, ids["step 1"]), (dal.STEP, ids["step 2"])
    )
    assert [link["state"] for link in cut] == ["rejected"]
    again = _run(
        PROCESSES,
        {"op": "unlink_steps", "process": "Picking", "position": 1, "to_position": 2},
    )
    assert again.skipped == [
        {"summary": "Unlink step 1 to step 2 of Picking", "reason": "It is not stated."}
    ]


def test_rules_are_added_rewritten_and_removed(ids: dict[str, Any]) -> None:
    _run(
        PROCESSES,
        {
            "op": "add_rule",
            "process": "Picking",
            "text": "A backorder is picked first.",
        },
        {
            "op": "edit_rule",
            "rule": "credit hold",
            "text": "An order on credit hold waits.",
        },
    )
    (picking_rules,) = [graph.process_view()["rules"]]
    texts = {rule["name"]: rule["state"] for rule in picking_rules}
    assert texts == {
        "A backorder is picked first.": "certified",
        "An order on credit hold waits.": "certified",
    }
    desk.write()
    assert {rule["name"] for rule in graph.process_view()["rules"]} == set(texts)

    _run(
        PROCESSES,
        {"op": "remove_rule", "rule": "picked first"},
        {"op": "remove_rule", "rule": "credit hold"},
    )
    rules = {rule["text"]: rule["state"] for rule in dal.rules()}
    assert rules == {"An order on credit hold waits.": "rejected"}


def test_certify_all_in_a_process(ids: dict[str, Any]) -> None:
    plan = _plan(
        PROCESSES, {"op": "certify_all", "scope": "process"}, selected=ids["Picking"]
    )
    outcome = apply.apply(PROCESSES, "certify all", plan, by=BY)

    assert outcome.done and outcome.skipped == []
    assert {s for _, _, s in _steps()} == {"certified"}
    assert {role["state"] for role in dal.roles()} == {"certified"}


# endregion
# region Refusals


def test_a_preview_of_what_changed_since_is_refused_and_nothing_written(
    ids: dict[str, Any],
) -> None:
    plan = _plan(
        PROCESSES,
        {"op": "rename_role", "name": "Packer", "text": "Order packer"},
        {
            "op": "edit_text",
            "target": "step",
            "process": "Picking",
            "position": 1,
            "text": "Print it.",
        },
    )
    graph.certify("Step", ids["step 1"], by="olle")

    with pytest.raises(
        apply.Stale, match="step 1 of Picking changed since the preview"
    ):
        apply.apply(PROCESSES, "a command", plan, by=BY)
    assert {role["name"] for role in dal.roles()} == {"Picker", "Packer"}


def test_an_operation_no_preview_makes_is_refused(ids: dict[str, Any]) -> None:
    (planned,) = _plan(
        TAXONOMY, {"op": "certify", "target": "term", "name": "Backorder"}
    )
    (edge,) = _plan(
        TAXONOMY,
        {
            "op": "add_edge",
            "relation": "IS_A",
            "narrower": "Pick wave",
            "broader": "Order",
        },
    )
    (added,) = _plan(
        PROCESSES, {"op": "add_step", "process": "Picking", "text": "Seal the box."}
    )

    with pytest.raises(apply.Refused, match="not an operation of the processes view"):
        apply.check(PROCESSES, [edge])
    with pytest.raises(apply.Refused, match="does not name what certify acts on"):
        apply.check(PROCESSES, [planned])
    forged = planned.model_copy(update={"checks": []})
    with pytest.raises(apply.Refused, match="was not made by a preview"):
        apply.check(TAXONOMY, [forged])
    renamed = planned.model_copy(update={"op": "rename_role"})
    with pytest.raises(apply.Refused):
        apply.check(TAXONOMY, [renamed])
    unread = added.model_copy(
        update={"checks": [c for c in added.checks if c.label != dal.PROCESS]}
    )
    with pytest.raises(apply.Refused, match="did not read its process"):
        apply.check(PROCESSES, [unread])
    unordered = added.model_copy(
        update={"checks": [c for c in added.checks if c.label != dal.HAS_STEP]}
    )
    with pytest.raises(apply.Refused, match="did not read the process's steps"):
        apply.check(PROCESSES, [unordered])
    (named,) = _plan(PROCESSES, {"op": "add_process", "text": "Returns"})
    with pytest.raises(apply.Refused, match="has no text"):
        apply.check(PROCESSES, [named.model_copy(update={"text": " "})])
    (term,) = _plan(TAXONOMY, {"op": "add_term", "name": "Tote"})
    with pytest.raises(apply.Refused, match="names no Term"):
        apply.check(TAXONOMY, [term.model_copy(update={"name": None})])
    with pytest.raises(apply.Refused, match="not an operation of the processes"):
        apply.check(PROCESSES, [term])
    (performer,) = _plan(
        PROCESSES,
        {"op": "assign_role", "name": "Packer", "process": "Picking", "position": 1},
    )
    # A step alone is a role the apply adds, which the text has to name.
    unnamed = performer.model_copy(update={"targets": performer.targets[1:]})
    with pytest.raises(apply.Refused, match="names no role and step"):
        apply.check(PROCESSES, [unnamed])
    with pytest.raises(apply.Refused, match="does not name what unassign_role"):
        apply.check(
            PROCESSES, [unnamed.model_copy(update={"op": "unassign_role", "text": "x"})]
        )


def test_a_label_or_type_outside_the_closed_sets_never_reaches_a_statement(
    ids: dict[str, Any],
) -> None:
    (edge,) = _plan(
        TAXONOMY,
        {
            "op": "certify",
            "target": "edge",
            "relation": "IS_A",
            "narrower": "Backorder",
            "broader": "Order line",
        },
    )
    injected = "IS_A]->() DETACH DELETE r //"
    for field, value in (
        ("relation", injected),
        ("targets", [{"label": injected, "id": ids["IS_A"], "name": "x"}]),
        (
            "checks",
            [
                {
                    "label": "Term`) DETACH DELETE n //",
                    "id": "x",
                    "name": "x",
                    "fingerprint": "",
                }
            ],
        ),
    ):
        with pytest.raises(ValidationError):
            Planned.model_validate({**edge.model_dump(), field: value})

    for call in (
        lambda: dal.fingerprints([(injected, ids["IS_A"])]),
        lambda: dal.decide_links(injected, [ids["IS_A"]], "certified", by=BY),
        lambda: dal.decide_nodes("Term) DETACH DELETE n //", ["x"], "certified", by=BY),
        lambda: dal.remove_links(injected, [ids["IS_A"]], by=BY),
        lambda: dal.links_between(
            dal.IS_A, (dal.TERM, ids["Backorder"]), ("Term) DETACH DELETE a //", "x")
        ),
        lambda: dal.add_link(
            injected, (dal.TERM, ids["Backorder"]), (dal.TERM, ids["Order"]), by=BY
        ),
        lambda: dal.rewrite("Term) DETACH DELETE n //", "x", {}, by=BY),
        lambda: dal.remove_node("Term) DETACH DELETE n //", "x", by=BY),
    ):
        with pytest.raises(ValueError, match="is not one of"):
            call()
    assert ("Backorder", "IS_A", "Order line") in _edges()


def _long_process(steps: int) -> None:
    desk.write(
        Extraction(
            processes=[
                ProcessItem(
                    "Picking",
                    tuple(
                        StepItem(n, f"The picker checks shelf {n}.", desk.CITED)
                        for n in range(1, steps + 1)
                    ),
                    desk.CITED,
                )
            ]
        )
    )


@pytest.mark.parametrize("steps", [200, 201])
def test_a_reorder_counts_every_step_it_renumbers(
    ontology: Ontology, steps: int
) -> None:
    _long_process(steps)
    move = {
        "op": "move_step",
        "process": "Picking",
        "position": steps,
        "to_position": 1,
    }

    plan = interpret.interpret(PROCESSES, "last first", ask=processes(move))

    if steps == 200:
        (planned,) = plan.operations
        assert (plan.count, planned.count) == (200, 200)
        apply.apply(PROCESSES, "last first", plan.operations, by=BY)
        assert _steps()[0][1] == "The picker checks shelf 200."
    else:
        assert plan.operations == []
        assert "That changes 201 objects, more than 200" in plan.answer
        with pytest.raises(apply.Refused, match="201 objects, more than 200"):
            apply.apply(PROCESSES, "last first", _planned_move(steps), by=BY)
        assert _steps()[0][1] == "The picker checks shelf 1."


def _planned_move(steps: int) -> list[Planned]:
    """The move of the last of ``steps`` steps to the first, as a preview
    would hold it, made without the preview's cap."""
    picking = _picking()
    last = picking["steps"][-1]
    rows = [(dal.PROCESS, picking, "Picking"), (dal.HAS_STEP, picking, "its steps")]
    rows += [(dal.STEP, step, "a step") for step in picking["steps"]]
    return [
        Planned(
            op="move_step",
            summary=f"Move step {steps} of Picking to 1",
            targets=[{"label": dal.STEP, "id": last["id"], "name": "last"}],
            process=picking["id"],
            position=1,
            checks=interpret._checks(rows),
        )
    ]


def test_counts_take_each_object_once_and_only_the_steps_that_move(
    ids: dict[str, Any],
) -> None:
    (moved,) = _plan(
        PROCESSES,
        {"op": "move_step", "process": "Picking", "position": 2, "to_position": 3},
    )
    (appended,) = _plan(
        PROCESSES, {"op": "add_step", "process": "Picking", "text": "Seal the box."}
    )
    (inserted,) = _plan(
        PROCESSES,
        {"op": "add_step", "process": "Picking", "position": 1, "text": "Read it."},
    )
    (rejected,) = _plan(
        PROCESSES, {"op": "remove_step", "process": "Picking", "position": 1}
    )
    plan = interpret.interpret(
        PROCESSES,
        "certify Picker twice",
        ask=processes(
            {"op": "certify", "target": "role", "name": "Picker"},
            {"op": "rename_role", "name": "Picker", "text": "Order picker"},
        ),
    )

    assert (moved.count, appended.count, inserted.count) == (2, 1, 4)
    assert rejected.count == 1
    assert [op.count for op in plan.operations] == [1, 1] and plan.count == 1


def test_a_step_appended_since_the_preview_makes_it_stale(
    ids: dict[str, Any],
) -> None:
    plan = _plan(
        PROCESSES,
        {"op": "add_step", "process": "Picking", "position": 2, "text": "Weigh it."},
    )
    dal.add_step(_picking(), "Seal the box.", by="olle")

    with pytest.raises(apply.Stale, match="the steps of Picking changed"):
        apply.apply(PROCESSES, "a command", plan, by=BY)
    assert [text for _, text, _ in _steps()][-1] == "Seal the box."
    assert "Weigh it." not in [text for _, text, _ in _steps()]


# endregion


def test_a_term_added_under_the_first_name_of_a_renamed_one_is_another_term(
    ids: dict[str, Any],
) -> None:
    _run(TAXONOMY, {"op": "rename_term", "name": "Backorder", "text": "Late order"})

    outcome = _run(
        TAXONOMY, {"op": "add_term", "name": "Backorder", "text": "A second meaning."}
    )

    assert outcome.done == ["Add the Term Backorder: 'A second meaning.'"]
    renamed, added = _term("Late order"), _term("Backorder")
    # The renamed Term keeps the id of its first name, and its definition.
    assert (renamed["id"], renamed["description"]) == (
        ids["Backorder"],
        "An order line that waits for stock.",
    )
    assert added["id"] != ids["Backorder"]
    assert (added["description"], added["state"]) == (
        "A second meaning.",
        "certified",
    )


def test_an_added_step_ties_a_role_as_it_stands_and_never_a_rejected_one(
    ids: dict[str, Any],
) -> None:
    def states() -> dict[str, str]:
        return {role["name"]: role["state"] for role in dal.roles()}

    def step(text: str, role: str) -> dict[str, Any]:
        return {"op": "add_step", "process": "Picking", "text": text, "name": role}

    tied = _run(PROCESSES, step("The packer labels the order.", "packer"))

    assert tied.skipped == []
    # The step does not decide the document's role, which nobody reviewed.
    assert states()["Packer"] == "extracted"
    assert _performers()[4] == [("Packer", "certified")]

    seal = _plan(PROCESSES, step("The packer seals the box.", "Packer"))
    dal.decide_nodes(dal.ROLE, [ids["Packer"]], "rejected", by="olle")

    with pytest.raises(apply.Stale, match="Packer changed since the preview"):
        apply.apply(PROCESSES, "a command", seal, by=BY)
    refused = interpret.interpret(
        PROCESSES, "a command", ask=processes(step("The packer weighs it.", "packer"))
    )
    assert refused.operations == []
    assert "The role Packer was rejected: certify it first." in refused.answer
    assert states()["Packer"] == "rejected"


def test_a_role_rejected_and_named_by_a_step_of_the_same_command_is_not_tied(
    ids: dict[str, Any],
) -> None:
    outcome = _run(
        PROCESSES,
        {"op": "reject", "target": "role", "name": "Packer"},
        {
            "op": "add_step",
            "process": "Picking",
            "text": "The packer seals the box.",
            "name": "Packer",
        },
    )

    assert len(outcome.done) == 2
    assert [skipped["reason"] for skipped in outcome.skipped] == [
        "Packer was rejected: it is not tied."
    ]
    assert _performers()[4] == []
    assert {role["name"]: role["state"] for role in dal.roles()}["Packer"] == (
        "rejected"
    )


def test_a_role_is_not_added_for_a_step_the_same_command_removed(
    ids: dict[str, Any],
) -> None:
    outcome = _run(
        PROCESSES,
        {"op": "remove_step", "process": "Picking", "position": 3},
        {"op": "assign_role", "name": "Checker", "process": "Picking", "position": 3},
    )

    assert len(outcome.done) == 1
    assert [skipped["reason"] for skipped in outcome.skipped] == [
        "What it ties is gone."
    ]
    assert "Checker" not in {role["name"] for role in dal.roles()}


def test_a_definition_changed_since_the_preview_makes_it_stale(
    ids: dict[str, Any],
) -> None:
    plan = _plan(
        TAXONOMY,
        {"op": "define_term", "name": "Backorder", "text": "A line awaiting stock."},
    )
    terms_dal.update_term(
        ids["Backorder"], description="Another member's words.", modified_by="olle"
    )

    with pytest.raises(apply.Stale, match="Backorder changed since the preview"):
        apply.apply(TAXONOMY, "a command", plan, by=BY)
    assert _term("Backorder")["description"] == "Another member's words."
