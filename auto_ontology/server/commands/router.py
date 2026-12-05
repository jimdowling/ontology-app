# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""A member's text commands in the Taxonomy and Processes views: proposed,
then applied on confirmation (HWORKS-3744)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from auto_ontology.server.commands import apply as applying
from auto_ontology.server.commands import interpret as interpreting
from auto_ontology.server.commands.operations import MAX_OPERATIONS, Planned, Tab
from auto_ontology.server.identity import resolve_internal_user

router = APIRouter()


class CommandRequest(BaseModel):
    tab: Tab
    command: str = Field(min_length=1, max_length=2000)
    process_id: str | None = Field(
        default=None, description="The process open in the Processes view."
    )


class ApplyRequest(BaseModel):
    tab: Tab
    command: str = Field(min_length=1, max_length=2000)
    operations: list[Planned] = Field(min_length=1, max_length=MAX_OPERATIONS)


@router.post("/commands/interpret")
def interpret_command(body: CommandRequest) -> dict[str, Any]:
    """Propose what a command asks of the Taxonomy or the Processes view,
    without writing anything.

    The system's strong model maps ``command`` to operations of the view's
    closed set, given the names and states of what the view shows; the
    names are resolved to ids against the graph. ``answer`` is the chat's
    reply; ``operations`` the preview, each with its ``summary``, what it
    changes (``targets``) and ``count``, empty when the command asks for
    something outside the set, the model did not answer, or a name matches
    nothing or several objects, which ``answer`` says with the candidates.
    ``count`` is the objects changed in all, at most 200.

    Taxonomy: add_edge, remove_edge (IS_A or PART_OF between two Terms),
    certify and reject a Term or an edge, certify_all and reject_all the
    statements shown that nobody decided. Processes: rename_role,
    edit_text of a process or a step, certify and reject a process, step,
    role or rule, certify_all and reject_all in a process or everywhere,
    add_step, remove_step, move_step, link_steps and unlink_steps (a NEXT
    from one step to another), add_rule, edit_rule and remove_rule.
    """
    plan = interpreting.interpret(body.tab, body.command, selected=body.process_id)
    return {
        "answer": plan.answer,
        "operations": [operation.model_dump() for operation in plan.operations],
        "count": plan.count,
    }


@router.post("/commands/apply")
def apply_command(request: Request, body: ApplyRequest) -> dict[str, Any]:
    """Write the operations of a preview of ``POST /api/commands/interpret``
    as the caller, in one write of the ontology, published once.

    Each object the preview read is checked first: 409 when one changed
    since, and nothing is written. An operation the graph no longer allows,
    such as an IS_A that would close a cycle, is skipped with its reason.
    ``done`` lists the summaries of the operations written, ``skipped`` the
    others with the reason. What a command adds, renames or rewrites is
    certified as the caller's; removing what a document states rejects it,
    so the document does not state it again; removing what a person added
    deletes it. 422 for an operation outside the view's set or one a preview
    does not make, and above 200 objects; 423 while a job holds the
    ontology.
    """
    try:
        outcome = applying.apply(
            body.tab,
            body.command,
            body.operations,
            by=resolve_internal_user(request, required=False),
        )
    except applying.Refused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except applying.Stale as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"data": {"done": outcome.done, "skipped": outcome.skipped}}
