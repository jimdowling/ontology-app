# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""``POST /api/commands/interpret`` and ``/apply`` through the app's
identity check, route permissions and graph binding, on a graph service of
the test's own."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from auto_ontology.dal import command_history
from auto_ontology.dal import custom_analyses as analyses
from auto_ontology.dal import commands as dal
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.hopsworks import identity
from auto_ontology.server import authz, graph_binding
from auto_ontology.server.commands import apply as applying
from auto_ontology.server.commands import interpret
from auto_ontology.server.commands import router as commands
from auto_ontology.server.commands.previews import TTL_SECONDS, Gone, Preview, Previews
from auto_ontology.server.commands.tests import desk
from auto_ontology.server.commands.tests.test_commands_interpret import (
    processes,
    taxonomy,
)
from auto_ontology.server.commands.tests.test_commands_pages import (
    analysis_page,
    terms_page,
)
from auto_ontology.server.entities.tests.test_router import KEY, _signed
from auto_ontology.store import context, history, serving
from auto_ontology.store import lease as leases
from auto_ontology.store.errors import LeaseLostError
from auto_ontology.store.installer import Installer
from auto_ontology.store.testing import AppGraph

EDITOR, OTHER, READER = "editor", "other", "reader"


@pytest.fixture
def client(app_graph: AppGraph, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv(identity.KEY_ENV, KEY)
    monkeypatch.delenv("ONTOLOGY_DEV_USER", raising=False)
    roles = {EDITOR: "editor", OTHER: "editor", READER: "reader"}
    monkeypatch.setattr(identity.member_roles, "role", roles.get)
    app = FastAPI(
        dependencies=[
            Depends(authz.authorize),
            Depends(graph_binding.bind_graph, scope="function"),
        ]
    )
    app.add_middleware(authz.IdentityMiddleware)
    graph_binding.register_handlers(app)
    graph_binding.install(
        app, app_graph.service, lease_name=app_graph.lease_name, holder="app"
    )
    app.include_router(commands.router, prefix="/api")
    with app_graph.seed():
        desk.write()
    store().query_write(s.command_history.delete())
    return TestClient(app)


@pytest.fixture
def answers(monkeypatch: pytest.MonkeyPatch) -> Callable[[Any], None]:
    def answer(model: Any) -> None:
        monkeypatch.setattr(interpret, "_strong_model", model)

    return answer


def _generation(app_graph: AppGraph) -> int:
    return history.head(app_graph.lineage.store).generation


def _preview(client: TestClient, tab: str, command: str, who: str = EDITOR) -> Any:
    return client.post(
        "/api/commands/interpret",
        json={"tab": tab, "command": command},
        headers=_signed(who),
    )


def _apply(client: TestClient, tab: str, preview: str, who: str = EDITOR) -> Any:
    return client.post(
        "/api/commands/apply",
        json={"tab": tab, "preview": preview},
        headers=_signed(who),
    )


def test_a_preview_applied_is_one_generation(
    client: TestClient, app_graph: AppGraph, answers: Callable[[Any], None]
) -> None:
    answers(
        processes(
            {"op": "rename_role", "name": "Picker", "text": "Order picker"},
            {"op": "add_step", "process": "Picking", "text": "Seal the box."},
            {"op": "certify_all", "scope": "tab"},
        )
    )
    before = _generation(app_graph)

    preview = _preview(client, "processes", "rename picker, add a step, certify all")
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert [op["op"] for op in body["operations"]] == [
        "rename_role",
        "add_step",
        "certify_all",
    ]
    assert "checks" not in body["operations"][0]
    every = {target["id"] for target in body["operations"][2]["targets"]}
    renamed = body["operations"][0]["targets"][0]["id"]
    assert renamed in every
    assert body["count"] == 1 + len(every)
    assert _generation(app_graph) == before

    applied = _apply(client, "processes", body["preview"])

    assert applied.status_code == 200, applied.text
    assert len(applied.json()["data"]["done"]) == 3
    assert _generation(app_graph) == before + 1
    with app_graph.service.reading() as view:
        (row,) = view.read(
            "MATCH (r:Role {name: 'Order picker'}) RETURN r.state AS state"
        )
    assert row["state"] == "certified"
    again = _apply(client, "processes", body["preview"])
    assert again.status_code == 409
    assert _generation(app_graph) == before + 1


def test_a_command_outside_the_set_answers_and_plans_nothing(
    client: TestClient, answers: Callable[[Any], None]
) -> None:
    answers(taxonomy(not_understood="deleting a Term"))

    body = _preview(client, "taxonomy", "delete the Term Order").json()

    assert {key: body[key] for key in ("preview", "operations", "count")} == {
        "preview": None,
        "operations": [],
        "count": 0,
    }
    assert body["answer"].startswith(
        "I cannot do that: deleting a Term. Nothing was changed. This view takes: "
    )
    assert body["entry"]["state"] == "refused"


def test_a_question_is_answered_and_kept_like_a_command_that_planned_nothing(
    client: TestClient, answers: Callable[[Any], None]
) -> None:
    answers(processes(question={"query": "count", "type": "Process"}))

    body = _preview(client, "processes", "how many processes are there").json()

    assert {key: body[key] for key in ("answer", "preview", "operations", "count")} == {
        "answer": "There is 1 process.",
        "preview": None,
        "operations": [],
        "count": 0,
    }
    assert body["entry"]["state"] == "refused"
    (kept,) = _thread(client, "processes")
    assert (kept["command"], kept["answer"]) == (
        "how many processes are there",
        "There is 1 process.",
    )


def test_a_command_is_read_with_the_callers_earlier_ones_in_the_view(
    client: TestClient, answers: Callable[[Any], None]
) -> None:
    applied = _certify(client, answers)
    assert _apply(client, "taxonomy", applied["preview"]).status_code == 200
    cancelled = _certify(client, answers, term="Order line")
    assert _cancel(client, "taxonomy", cancelled["preview"]).status_code == 200
    answers(taxonomy(question={"query": "count", "type": "Term"}))
    asked = _preview(client, "taxonomy", "how many Terms are there").json()
    _certify(client, answers, who=OTHER, term="Pick wave")
    answers(processes(question={"query": "count", "type": "Process"}))
    _preview(client, "processes", "how many processes are there")
    model = taxonomy({"op": "certify", "target": "term", "name": "Order"})
    answers(model)

    _preview(client, "taxonomy", "and the Term Order")

    (_, human) = model.asked[0]
    assert human.content.endswith(
        "The member's earlier commands in this view, oldest first:\n"
        "1. Command: certify Backorder\n"
        "   Answer: 1 change, 1 object: Apply to make them.\n"
        "   Changes shown: Certify the Term Backorder\n"
        "   Outcome: applied\n"
        "2. Command: certify Order line\n"
        "   Answer: 1 change, 1 object: Apply to make them.\n"
        "   Changes shown: Certify the Term Order line\n"
        "   Outcome: cancelled, not made\n"
        "3. Command: how many Terms are there\n"
        f"   Answer: {asked['answer']}\n"
        "\n"
        "The command: and the Term Order"
    )
    # Another member's commands, and the other view's, are not this thread.
    assert "Pick wave" not in human.content.split("earlier commands")[1]
    assert "how many processes" not in human.content
    assert client.delete(
        "/api/commands/history", params={"tab": "taxonomy"}, headers=_signed(EDITOR)
    ).is_success
    forgotten = taxonomy({"op": "certify", "target": "term", "name": "Order"})
    answers(forgotten)
    _preview(client, "taxonomy", "certify Order")
    assert "earlier commands in this view, oldest" not in forgotten.asked[0][1].content


def test_a_reader_may_neither_preview_nor_apply(
    client: TestClient, answers: Callable[[Any], None]
) -> None:
    answers(taxonomy({"op": "certify_all"}))
    preview = _preview(client, "taxonomy", "certify all").json()

    assert _preview(client, "taxonomy", "certify all", who=READER).status_code == 403
    refused = _apply(client, "taxonomy", preview["preview"], who=READER)
    assert refused.status_code == 403


def test_only_a_preview_the_app_holds_for_the_member_and_view_is_applied(
    client: TestClient, app_graph: AppGraph, answers: Callable[[Any], None]
) -> None:
    answers(taxonomy({"op": "certify", "target": "term", "name": "Backorder"}))
    preview = _preview(client, "taxonomy", "certify Backorder").json()
    before = _generation(app_graph)

    for tab, held, who in (
        ("taxonomy", "never-made-by-this-app", EDITOR),
        ("taxonomy", preview["preview"], OTHER),
        ("processes", preview["preview"], EDITOR),
    ):
        refused = _apply(client, tab, held, who=who)
        assert refused.status_code == 409, (tab, who)
        assert "ask again" in refused.json()["detail"]
    forged = client.post(
        "/api/commands/apply",
        json={
            "tab": "taxonomy",
            "preview": preview["preview"],
            "operations": preview["operations"],
        },
        headers=_signed(EDITOR),
    )
    assert forged.status_code == 422
    assert _generation(app_graph) == before

    assert _apply(client, "taxonomy", preview["preview"]).status_code == 200


def test_a_preview_expires(client: TestClient, answers: Callable[[Any], None]) -> None:
    now = [1000.0]
    client.app.state.command_previews = Previews(clock=lambda: now[0])
    answers(taxonomy({"op": "certify", "target": "term", "name": "Backorder"}))
    preview = _preview(client, "taxonomy", "certify Backorder").json()["preview"]

    now[0] += TTL_SECONDS

    expired = _apply(client, "taxonomy", preview)
    assert expired.status_code == 409
    assert "15 minutes" in expired.json()["detail"]


def test_a_stale_preview_is_refused_and_dropped(
    client: TestClient, app_graph: AppGraph, answers: Callable[[Any], None]
) -> None:
    answers(taxonomy({"op": "certify", "target": "term", "name": "Backorder"}))
    preview = _preview(client, "taxonomy", "certify Backorder").json()["preview"]
    with app_graph.seed("meanwhile"):
        backorder = next(t["id"] for t in dal.terms() if t["name"] == "Backorder")
        dal.decide_nodes(dal.TERM, [backorder], "rejected", by="olle")
    before = _generation(app_graph)

    stale = _apply(client, "taxonomy", preview)

    assert stale.status_code == 409
    assert "Backorder changed since the preview" in stale.json()["detail"]
    assert _generation(app_graph) == before
    assert "not held any more" in _apply(client, "taxonomy", preview).json()["detail"]


def test_a_jobs_lease_refuses_the_apply_and_keeps_the_preview(
    client: TestClient, app_graph: AppGraph, answers: Callable[[Any], None]
) -> None:
    answers(taxonomy({"op": "certify_all"}))
    preview = _preview(client, "taxonomy", "certify all").json()["preview"]
    before = _generation(app_graph)

    with leases.held(app_graph.lease_name, "documents#4@job", poll_seconds=0.05):
        refused = _apply(client, "taxonomy", preview)

    assert refused.status_code == 423
    assert _generation(app_graph) == before
    assert _apply(client, "taxonomy", preview).status_code == 200


def test_the_previews_held_are_bounded_oldest_first() -> None:
    previews = Previews(held=2)
    made = [
        previews.keep(Preview("anna", "wwi", "taxonomy", f"command {n}", ()))
        for n in range(3)
    ]

    with pytest.raises(Gone):
        previews.get(made[0], member="anna", system="wwi", tab="taxonomy")
    assert previews.get(made[2], member="anna", system="wwi", tab="taxonomy")
    with pytest.raises(Gone):
        previews.get(made[2], member="anna", system="other", tab="taxonomy")


# region History


def _history(client: TestClient, tab: str, who: str = EDITOR, **page: int) -> Any:
    return client.get(
        "/api/commands/history", params={"tab": tab, **page}, headers=_signed(who)
    )


def _thread(client: TestClient, tab: str, who: str = EDITOR) -> list[dict[str, Any]]:
    response = _history(client, tab, who)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _cancel(client: TestClient, tab: str, preview: str, who: str = EDITOR) -> Any:
    return client.post(
        "/api/commands/cancel",
        json={"tab": tab, "preview": preview},
        headers=_signed(who),
    )


def _certify(
    client: TestClient,
    answers: Callable[[Any], None],
    who: str = EDITOR,
    term: str = "Backorder",
) -> dict[str, Any]:
    answers(taxonomy({"op": "certify", "target": "term", "name": term}))
    preview = _preview(client, "taxonomy", f"certify {term}", who)
    assert preview.status_code == 200, preview.text
    return preview.json()


def test_a_command_is_kept_in_the_callers_history_with_its_answer(
    client: TestClient, answers: Callable[[Any], None]
) -> None:
    body = _certify(client, answers)
    answers(taxonomy(not_understood="deleting a Term"))
    _preview(client, "taxonomy", "delete the Term Order")

    assert body["entry"]["state"] == "proposed"
    assert body["entry"]["preview"] == body["preview"]
    newest, oldest = _thread(client, "taxonomy")
    assert (newest["command"], newest["state"], newest["preview"]) == (
        "delete the Term Order",
        "refused",
        None,
    )
    assert newest["answer"].startswith(
        "I cannot do that: deleting a Term. Nothing was changed."
    )
    assert oldest == body["entry"]
    assert oldest["operations"] == [
        {
            "op": "certify",
            "summary": "Certify the Term Backorder",
            "count": 1,
            "text": None,
        }
    ]
    assert oldest["count"] == 1
    assert _thread(client, "processes") == []


def test_an_applied_command_is_kept_with_the_generation_it_wrote(
    client: TestClient, app_graph: AppGraph, answers: Callable[[Any], None]
) -> None:
    body = _certify(client, answers)

    applied = _apply(client, "taxonomy", body["preview"])

    assert applied.status_code == 200, applied.text
    (entry,) = _thread(client, "taxonomy")
    assert entry["state"] == "applied"
    assert entry["generation"] == _generation(app_graph)
    assert (
        entry["done"]
        == applied.json()["data"]["done"]
        == ["Certify the Term Backorder"]
    )
    assert entry["skipped"] == []
    assert entry["preview"] is None
    assert entry["decided_at"] is not None


def test_a_stale_an_expired_and_a_refused_apply_are_kept_as_such(
    client: TestClient,
    app_graph: AppGraph,
    answers: Callable[[Any], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = [1000.0]
    client.app.state.command_previews = Previews(clock=lambda: now[0])
    stale = _certify(client, answers)["preview"]
    with app_graph.seed("meanwhile"):
        backorder = next(t["id"] for t in dal.terms() if t["name"] == "Backorder")
        dal.decide_nodes(dal.TERM, [backorder], "rejected", by="olle")
    assert _apply(client, "taxonomy", stale).status_code == 409

    expired = _certify(client, answers, term="Order line")["preview"]
    now[0] += TTL_SECONDS
    assert _apply(client, "taxonomy", expired).status_code == 409

    def refuse(*_: Any, **__: Any) -> None:
        raise applying.Refused("the operations change 201 objects, more than 200")

    monkeypatch.setattr(applying, "apply", refuse)
    refused = _certify(client, answers, term="Pick wave")["preview"]
    assert _apply(client, "taxonomy", refused).status_code == 422

    states = [(e["state"], e["reason"]) for e in _thread(client, "taxonomy")]
    assert states[0] == (
        "refused",
        "the operations change 201 objects, more than 200",
    )
    assert states[1][0] == "expired" and "15 minutes" in states[1][1]
    assert states[2][0] == "stale" and "Backorder changed" in states[2][1]
    assert [e["command"] for e in _thread(client, "taxonomy")] == [
        "certify Pick wave",
        "certify Order line",
        "certify Backorder",
    ]


def test_a_jobs_lease_leaves_the_command_proposed(
    client: TestClient, app_graph: AppGraph, answers: Callable[[Any], None]
) -> None:
    body = _certify(client, answers)

    with leases.held(app_graph.lease_name, "documents#4@job", poll_seconds=0.05):
        assert _apply(client, "taxonomy", body["preview"]).status_code == 423

    (entry,) = _thread(client, "taxonomy")
    assert (entry["state"], entry["preview"]) == ("proposed", body["preview"])


def test_a_cancelled_preview_is_kept_cancelled_and_cannot_be_applied(
    client: TestClient, app_graph: AppGraph, answers: Callable[[Any], None]
) -> None:
    body = _certify(client, answers)
    before = _generation(app_graph)

    assert _cancel(client, "taxonomy", body["preview"], who=OTHER).status_code == 409
    cancelled = _cancel(client, "taxonomy", body["preview"])

    assert cancelled.status_code == 200, cancelled.text
    assert _apply(client, "taxonomy", body["preview"]).status_code == 409
    (entry,) = _thread(client, "taxonomy")
    assert (entry["state"], entry["preview"]) == ("cancelled", None)
    assert _generation(app_graph) == before


def test_a_proposed_command_whose_preview_is_not_held_reads_expired(
    client: TestClient, answers: Callable[[Any], None]
) -> None:
    _certify(client, answers)

    client.app.state.command_previews = Previews()

    (entry,) = _thread(client, "taxonomy")
    assert (entry["state"], entry["preview"]) == ("expired", None)
    assert "not held any more" in entry["reason"]


def test_a_member_reads_and_clears_only_their_own_history(
    client: TestClient, answers: Callable[[Any], None]
) -> None:
    mine = _certify(client, answers)
    theirs = _certify(client, answers, who=OTHER)

    assert [e["id"] for e in _thread(client, "taxonomy")] == [mine["entry"]["id"]]
    assert [e["id"] for e in _thread(client, "taxonomy", OTHER)] == [
        theirs["entry"]["id"]
    ]
    cleared = client.delete(
        "/api/commands/history", params={"tab": "taxonomy"}, headers=_signed(EDITOR)
    )

    assert cleared.status_code == 200, cleared.text
    assert cleared.json() == {"data": {"deleted": 1}}
    assert _thread(client, "taxonomy") == []
    assert _apply(client, "taxonomy", mine["preview"]).status_code == 409
    assert [e["state"] for e in _thread(client, "taxonomy", OTHER)] == ["proposed"]
    assert _apply(client, "taxonomy", theirs["preview"], who=OTHER).status_code == 200


def test_a_reader_has_no_history(
    client: TestClient, answers: Callable[[Any], None]
) -> None:
    body = _certify(client, answers)

    assert _history(client, "taxonomy", READER).status_code == 403
    assert (
        client.delete(
            "/api/commands/history",
            params={"tab": "taxonomy"},
            headers=_signed(READER),
        ).status_code
        == 403
    )
    assert _cancel(client, "taxonomy", body["preview"], who=READER).status_code == 403
    assert [e["state"] for e in _thread(client, "taxonomy")] == ["proposed"]


def test_the_history_is_read_by_pages_per_system(
    client: TestClient, app_graph: AppGraph, answers: Callable[[Any], None]
) -> None:
    answers(taxonomy(not_understood="deleting a Term"))
    for n in range(3):
        _preview(client, "taxonomy", f"delete the Term {n}")

    page = _history(client, "taxonomy", skip=1, limit=1).json()

    assert [e["command"] for e in page["data"]] == ["delete the Term 1"]
    assert (page["count"], page["total"]) == (1, 3)
    system = app_graph.service.lineage.system
    assert command_history.count_entries(EDITOR, system, "taxonomy") == 3


# endregion


# region Apply and Cancel at once


def _in_another_tab(request: Callable[[], Any]) -> tuple[threading.Thread, list[Any]]:
    answered: list[Any] = []
    thread = threading.Thread(target=lambda: answered.append(request()))
    thread.start()
    return thread, answered


def test_an_apply_holds_its_preview_against_a_second_apply_and_a_cancel(
    client: TestClient,
    app_graph: AppGraph,
    answers: Callable[[Any], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The wwi desk's editor applies a command in one tab and, while it is
    written, applies it again and cancels it in another: both answer 409,
    saying it is being applied, and the history reads it applying, then
    applied once."""
    body = _certify(client, answers)
    before = _generation(app_graph)
    marked, go = threading.Event(), threading.Event()
    begin = command_history.begin_applying

    def held_open(*args: Any, **kwargs: Any) -> bool:
        marked_now = begin(*args, **kwargs)
        marked.set()
        assert go.wait(timeout=30)
        return marked_now

    monkeypatch.setattr(command_history, "begin_applying", held_open)
    first, answered = _in_another_tab(
        lambda: _apply(client, "taxonomy", body["preview"])
    )
    assert marked.wait(timeout=30)

    again = _apply(client, "taxonomy", body["preview"])
    cancelled = _cancel(client, "taxonomy", body["preview"])
    (entry,) = _thread(client, "taxonomy")
    go.set()
    first.join(timeout=30)

    for refused in (again, cancelled):
        assert refused.status_code == 409, refused.text
        assert "being applied" in refused.json()["detail"]
    assert (entry["state"], entry["preview"]) == ("applying", None)
    assert answered[0].status_code == 200, answered[0].text
    (entry,) = _thread(client, "taxonomy")
    assert (entry["state"], entry["generation"]) == ("applied", before + 1)
    assert _generation(app_graph) == before + 1
    assert _cancel(client, "taxonomy", body["preview"]).status_code == 409


def test_a_cancel_takes_the_preview_from_a_later_apply(
    client: TestClient, app_graph: AppGraph, answers: Callable[[Any], None]
) -> None:
    body = _certify(client, answers)
    before = _generation(app_graph)

    assert _cancel(client, "taxonomy", body["preview"]).status_code == 200
    late = _apply(client, "taxonomy", body["preview"])

    assert late.status_code == 409
    assert "not held any more" in late.json()["detail"]
    (entry,) = _thread(client, "taxonomy")
    assert entry["state"] == "cancelled"
    assert _generation(app_graph) == before


def test_a_write_that_fails_to_publish_holds_the_preview_again(
    client: TestClient,
    app_graph: AppGraph,
    answers: Callable[[Any], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The history of the graph refuses the wwi desk's write: nothing is
    written, the command is proposed again with its preview, and a second
    Apply writes it."""
    body = _certify(client, answers)
    before = _generation(app_graph)
    publish = serving.publish

    def refused(lease: leases.Lease, *args: Any, **kwargs: Any) -> Any:
        raise LeaseLostError("the lease was taken by documents#4@job")

    monkeypatch.setattr(serving, "publish", refused)
    failed = _apply(client, "taxonomy", body["preview"])

    assert failed.status_code == 503, failed.text
    (entry,) = _thread(client, "taxonomy")
    assert (entry["state"], entry["preview"]) == ("proposed", body["preview"])
    assert _generation(app_graph) == before

    monkeypatch.setattr(serving, "publish", publish)
    assert _apply(client, "taxonomy", body["preview"]).status_code == 200
    (entry,) = _thread(client, "taxonomy")
    assert (entry["state"], entry["generation"]) == ("applied", before + 1)


# endregion
# region What became of an apply


def test_a_write_accepted_before_its_publish_failed_reads_applied(
    client: TestClient,
    app_graph: AppGraph,
    answers: Callable[[Any], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The history of the graph accepts the wwi desk's write and the
    publish then fails: the command is applied in the generation the
    history accepted, and its preview is not held again."""
    body = _certify(client, answers)
    before = _generation(app_graph)
    publish = serving.publish

    def accepted_then_lost(*args: Any, **kwargs: Any) -> Any:
        publish(*args, **kwargs)
        raise LeaseLostError("the lease expired after the acceptance")

    monkeypatch.setattr(serving, "publish", accepted_then_lost)
    failed = _apply(client, "taxonomy", body["preview"])

    assert failed.status_code == 503, failed.text
    assert _generation(app_graph) == before + 1
    (entry,) = _thread(client, "taxonomy")
    assert (entry["state"], entry["generation"], entry["done"]) == (
        "applied",
        before + 1,
        ["Certify the Term Backorder"],
    )
    assert _apply(client, "taxonomy", body["preview"]).status_code == 409


def test_an_apply_whose_outcome_was_not_recorded_is_never_expired(
    client: TestClient,
    app_graph: AppGraph,
    answers: Callable[[Any], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The wwi desk's command is written and the app fails to record it:
    the history reads it applied, in the generation the graph's history
    accepted its write as. One whose write the graph's history does not
    hold, the app having stopped before the write was published, reads
    unknown, never expired."""
    written = _certify(client, answers)
    before = _generation(app_graph)
    settle = command_history.settle

    def unrecorded(*args: Any, **kwargs: Any) -> bool:
        if kwargs["state"] == command_history.APPLIED:
            raise RuntimeError("RonDB went away")
        return settle(*args, **kwargs)

    monkeypatch.setattr(command_history, "settle", unrecorded)
    assert _apply(client, "taxonomy", written["preview"]).status_code == 200
    monkeypatch.setattr(command_history, "settle", settle)
    stopped = _certify(client, answers, term="Order line")
    system = app_graph.service.lineage.system
    command_history.begin_applying(
        stopped["preview"],
        username=EDITOR,
        system=system,
        tab="taxonomy",
        operation_id="a-write-never-published",
        outcome={"done": ["Certify the Term Order line"], "skipped": []},
    )
    client.app.state.command_previews = Previews()

    unknown, applied = _thread(client, "taxonomy")

    assert (applied["state"], applied["generation"], applied["done"]) == (
        "applied",
        before + 1,
        ["Certify the Term Backorder"],
    )
    assert (unknown["state"], unknown["preview"]) == ("unknown", None)
    assert unknown["reason"] == commands.UNKNOWN_REASON
    assert "look at the view before asking again" in unknown["reason"]


def test_an_apply_names_the_generation_its_write_was_accepted_as_not_yet_served(
    client: TestClient,
    app_graph: AppGraph,
    answers: Callable[[Any], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The wwi desk's write is accepted and its install fails, so the app
    serves the generation before it until its head check: the command is
    applied in the generation accepted."""
    body = _certify(client, answers)
    before = _generation(app_graph)

    def broken(*args: Any, **kwargs: Any) -> Any:
        raise OSError("no space left on the app's disk")

    monkeypatch.setattr(Installer, "install_local", broken)
    applied = _apply(client, "taxonomy", body["preview"])

    assert applied.status_code == 200, applied.text
    with app_graph.service.reading() as view:
        assert view.head.generation == before
    (entry,) = _thread(client, "taxonomy")
    assert (entry["state"], entry["generation"]) == ("applied", before + 1)


def test_an_apply_names_its_own_generation_when_a_later_write_is_served_first(
    client: TestClient,
    app_graph: AppGraph,
    answers: Callable[[Any], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Another write of the wwi desk is published between the command's
    write and what runs after it: the command is applied in its own
    generation."""
    body = _certify(client, answers)
    before = _generation(app_graph)
    run = context.Effects.run
    later: list[int] = []

    def after_a_later_write(effects: context.Effects, service: Any) -> None:
        if not later:
            later.append(1)
            with app_graph.seed("later"):
                dal.decide_nodes(
                    dal.TERM,
                    [next(t["id"] for t in dal.terms() if t["name"] == "Order line")],
                    "rejected",
                    by="olle",
                )
        run(effects, service)

    monkeypatch.setattr(context.Effects, "run", after_a_later_write)
    assert _apply(client, "taxonomy", body["preview"]).status_code == 200

    assert _generation(app_graph) == before + 2
    (entry,) = _thread(client, "taxonomy")
    assert (entry["state"], entry["generation"]) == ("applied", before + 1)


# endregion


# endregion
# region Stop while a command is read


def _reading(
    client: TestClient,
    answers: Callable[[Any], None],
    model: Any,
    request_id: str = "read-1",
) -> tuple[threading.Thread, list[Any], threading.Event, threading.Event]:
    """Give ``certify all`` with ``request_id`` in another tab, to a model
    that waits once asked until the test lets it answer as ``model`` does;
    returns the tab, its answers, and the asked and answer events."""
    asked, answer = threading.Event(), threading.Event()

    def waiting(*args: Any) -> Any:
        asked.set()
        assert answer.wait(timeout=30)
        return model(*args)

    answers(waiting)
    tab, answered = _in_another_tab(
        lambda: client.post(
            "/api/commands/interpret",
            json={
                "tab": "taxonomy",
                "command": "certify all",
                "request_id": request_id,
            },
            headers=_signed(EDITOR),
        )
    )
    assert asked.wait(timeout=30)
    return tab, answered, asked, answer


def _stop(client: TestClient, request_id: str = "read-1", who: str = EDITOR) -> Any:
    return client.post(
        "/api/commands/stop",
        json={"tab": "taxonomy", "request_id": request_id},
        headers=_signed(who),
    )


def test_a_command_stopped_while_it_is_read_keeps_no_preview(
    client: TestClient, answers: Callable[[Any], None]
) -> None:
    model = taxonomy({"op": "certify_all"})
    tab, answered, _, answer = _reading(client, answers, model)

    stopped = _stop(client)
    answer.set()
    tab.join(timeout=30)

    assert stopped.status_code == 200, stopped.text
    assert stopped.json() == {"data": {"stopped": True}}
    assert answered[0].status_code == 409
    assert answered[0].json()["detail"] == commands.STOPPED
    (entry,) = _thread(client, "taxonomy")
    assert (entry["command"], entry["state"], entry["preview"], entry["answer"]) == (
        "certify all",
        "cancelled",
        None,
        "",
    )
    assert entry["reason"] == commands.STOPPED
    assert len(model.asked) == 1

    answers(model)
    again = _preview(client, "taxonomy", "certify all")
    assert again.status_code == 200, again.text
    assert again.json()["entry"]["state"] == "proposed"


def test_a_stop_after_the_answer_changes_nothing(
    client: TestClient, answers: Callable[[Any], None]
) -> None:
    answers(taxonomy({"op": "certify_all"}))
    answered = client.post(
        "/api/commands/interpret",
        json={"tab": "taxonomy", "command": "certify all", "request_id": "read-2"},
        headers=_signed(EDITOR),
    )
    assert answered.status_code == 200, answered.text

    late = _stop(client, "read-2")

    assert late.json() == {"data": {"stopped": False}}
    (entry,) = _thread(client, "taxonomy")
    assert (entry["state"], entry["preview"]) == (
        "proposed",
        answered.json()["preview"],
    )


def test_only_the_member_who_gave_a_command_stops_it(
    client: TestClient, answers: Callable[[Any], None]
) -> None:
    tab, answered, _, answer = _reading(
        client, answers, taxonomy({"op": "certify_all"})
    )

    refused = _stop(client, who=OTHER)
    reader = _stop(client, who=READER)
    answer.set()
    tab.join(timeout=30)

    assert refused.status_code == 403, refused.text
    assert reader.status_code == 403
    assert answered[0].status_code == 200, answered[0].text
    (entry,) = _thread(client, "taxonomy")
    assert entry["state"] == "proposed"
    assert _thread(client, "taxonomy", who=OTHER) == []


# endregion


def test_a_history_operation_carries_the_whole_text_its_summary_cuts(
    client: TestClient, answers: Callable[[Any], None]
) -> None:
    definition = (
        "An order line that waits for stock, which the picker picks before "
        "every other line of the wave."
    )
    answers(terms_page({"op": "define_term", "name": "Backorder", "text": definition}))

    body = _preview(client, "terms", "define Backorder").json()

    (operation,) = body["entry"]["operations"]
    assert operation["text"] == definition
    assert definition not in operation["summary"]
    assert operation["summary"].startswith("Define Backorder as 'An order line")
    (kept,) = _thread(client, "terms")
    assert kept["operations"] == [operation]
    assert _thread(client, "taxonomy") == []


def test_a_term_is_explained_on_the_terms_page_and_nothing_is_previewed(
    client: TestClient, answers: Callable[[Any], None]
) -> None:
    answers(terms_page(explain={"name": "restorder"}))

    body = _preview(client, "terms", "explain restorder to me").json()

    assert body["answer"].startswith(
        "Backorder is a Term of the glossary, waiting for review. Definition: "
        "An order line that waits for stock. Also called: restorder."
    )
    assert "Order line" in body["answer"]
    assert (body["preview"], body["operations"], body["count"]) == (None, [], 0)


def test_a_suggested_question_is_decided_from_the_analysis_page(
    client: TestClient,
    app_graph: AppGraph,
    answers: Callable[[Any], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    decided: list[list[str]] = []
    monkeypatch.setattr(applying, "_suggestions_decided", decided.append)
    with app_graph.seed():
        stock = analyses.insert_suggestion(
            "Stock on hand", None, {"database": "wwi", "metrics": ["stock"]}
        )
    answers(analysis_page({"op": "certify", "name": "stock"}))

    preview = _preview(client, "analysis", "certify stock").json()
    applied = _apply(client, "analysis", preview["preview"])

    assert preview["answer"] == "1 change, 1 object: Apply to make them."
    assert applied.status_code == 200, applied.text
    assert applied.json()["data"]["done"] == ["Certify the question Stock on hand"]
    assert decided == [[stock["id"]]]
    (kept,) = _thread(client, "analysis")
    assert (kept["state"], kept["done"]) == (
        "applied",
        ["Certify the question Stock on hand"],
    )
    answers(analysis_page(question={"query": "list", "state": "certified"}))
    asked = _preview(client, "analysis", "which are certified?").json()
    assert asked["answer"] == (
        'There is 1 suggested question certified: "Stock on hand".'
    )
    assert _preview(client, "analysis", "certify stock", who=READER).status_code == 403


def test_a_command_of_the_analysis_page_takes_the_pages_permission(
    client: TestClient,
    answers: Callable[[Any], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    held = commands.has_permission
    # A role that edits the catalog and may not decide a suggested question.
    monkeypatch.setattr(
        commands,
        "has_permission",
        lambda caller, permission: (
            permission != commands.ANALYSIS_PERMISSION and held(caller, permission)
        ),
    )
    answers(analysis_page(question={"query": "count"}))

    refused = _preview(client, "analysis", "how many are there")

    assert refused.status_code == 403
    assert refused.json()["detail"] == "Missing permission: analysis:manage"
    assert _history(client, "analysis").status_code == 403
    assert _apply(client, "analysis", "no-preview").status_code == 403
    assert _cancel(client, "analysis", "no-preview").status_code == 403
    answers(terms_page(question={"query": "count", "type": "Term"}))
    assert _preview(client, "terms", "how many terms are there").status_code == 200


def test_a_database_that_cannot_be_reached_answers_503_and_says_to_ask_again(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unreachable(*args: Any, **kwargs: Any) -> Any:
        raise OperationalError(
            "SELECT 1", {}, Exception("(2003, \"Can't connect to 'mysql.local'\")")
        )

    monkeypatch.setattr(command_history, "entries", unreachable)

    refused = _history(client, "taxonomy")

    assert refused.status_code == 503
    assert refused.headers["Retry-After"] == "5"
    # The driver's message, which names the host, is logged and not answered.
    assert refused.json() == {
        "detail": "The app's database cannot be reached right now: try again in 5 s"
    }
