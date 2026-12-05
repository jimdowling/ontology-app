# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""A member's text commands in the Taxonomy and Processes views: proposed,
then applied on confirmation (HWORKS-3744)."""

from __future__ import annotations

import threading
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from auto_ontology.server.commands import apply as applying
from auto_ontology.server.commands import interpret as interpreting
from auto_ontology.server.commands.operations import Tab
from auto_ontology.server.commands.previews import Gone, Preview, Previews
from auto_ontology.server.identity import resolve_internal_user

router = APIRouter()
_previews_made = threading.Lock()


class CommandRequest(BaseModel):
    tab: Tab
    command: str = Field(min_length=1, max_length=2000)
    process_id: str | None = Field(
        default=None, description="The process open in the Processes view."
    )


class ApplyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab: Tab
    preview: str = Field(
        min_length=1,
        max_length=64,
        description="The id of the preview, from POST /api/commands/interpret.",
    )


def _previews(request: Request) -> Previews:
    state = request.app.state
    with _previews_made:
        previews = getattr(state, "command_previews", None)
        if previews is None:
            previews = state.command_previews = Previews()
    return previews


def _system(request: Request) -> str:
    service = getattr(request.app.state, "graph", None)
    return service.lineage.system if service is not None else ""


@router.post("/commands/interpret")
def interpret_command(request: Request, body: CommandRequest) -> dict[str, Any]:
    """Propose what a command asks of the Taxonomy or the Processes view,
    without writing anything.

    The system's strong model maps ``command`` to operations of the view's
    closed set, given the names and states of what the view shows; the
    names are resolved to ids against the graph. ``answer`` is the chat's
    reply; ``operations`` the preview, each with its ``summary``, what it
    changes (``targets``) and ``count``, empty when the command asks for
    something outside the set, the model did not answer, or a name matches
    nothing or several objects, which ``answer`` says with the candidates.
    ``count`` is the objects changed in all, each once, a step whose number
    changes among them, at most 200. ``preview`` is the id that
    ``POST /api/commands/apply`` takes, ``null`` without operations: the
    app holds the preview for the caller and the view for 15 minutes.

    Taxonomy: add_edge, remove_edge (IS_A or PART_OF between two Terms),
    certify and reject a Term or an edge, certify_all and reject_all the
    statements shown that nobody decided. Processes: rename_role,
    edit_text of a process or a step, certify and reject a process, step,
    role or rule, certify_all and reject_all in a process or everywhere,
    add_step, remove_step, move_step, link_steps and unlink_steps (a NEXT
    from one step to another), add_rule, edit_rule and remove_rule.
    """
    plan = interpreting.interpret(body.tab, body.command, selected=body.process_id)
    preview = None
    if plan.operations:
        preview = _previews(request).keep(
            Preview(
                member=resolve_internal_user(request, required=False),
                system=_system(request),
                tab=body.tab,
                command=body.command,
                operations=tuple(plan.operations),
            )
        )
    return {
        "answer": plan.answer,
        "preview": preview,
        "operations": [
            operation.model_dump(exclude={"checks"}) for operation in plan.operations
        ],
        "count": plan.count,
    }


@router.post("/commands/apply")
def apply_command(request: Request, body: ApplyRequest) -> dict[str, Any]:
    """Write the operations of the preview ``preview`` of
    ``POST /api/commands/interpret`` as the caller, in one write of the
    ontology, published once.

    Only a preview the app holds is written, one made for the caller in
    the view ``tab``: 409 for any other id, an expired one (after 15
    minutes) or one made before the app restarted, and the answer says to
    ask again. Each object the preview read is checked first, a process's
    steps in their order among them: 409 when one changed since, and
    nothing is written. An operation the graph no longer allows, such as
    an IS_A or a PART_OF that would close a cycle, added or certified
    again after a rejection, is skipped with its reason. ``done`` lists the
    summaries of the operations written, ``skipped`` the others with the
    reason. What a command adds, renames or rewrites is certified as the
    caller's; removing what a document states rejects it, so the document
    does not state it again; removing what a person added deletes it. A
    preview is written once. 422 above 200 objects changed; 423 while a
    job holds the ontology, and the preview can be applied again later.
    """
    previews = _previews(request)
    member = resolve_internal_user(request, required=False)
    try:
        preview = previews.get(
            body.preview, member=member, system=_system(request), tab=body.tab
        )
    except Gone as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    try:
        outcome = applying.apply(
            preview.tab, preview.command, preview.operations, by=member
        )
    except applying.Refused as exc:
        previews.drop(body.preview)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except applying.Stale as exc:
        previews.drop(body.preview)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    previews.drop(body.preview)
    return {"data": {"done": outcome.done, "skipped": outcome.skipped}}
