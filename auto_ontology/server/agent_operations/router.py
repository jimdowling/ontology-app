# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""What the system's chat agent changes in the ontology for a member.

The operations are those of the Taxonomy and Processes views' commands
(:mod:`auto_ontology.server.commands.operations`), named by the agent as a
command's model names them, and resolved and written by the same code. A
command is previewed for a person to apply; the agent's are written at once.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, model_validator

from auto_ontology.dal import commands as commands_dal
from auto_ontology.dal import settings as settings_dal
from auto_ontology.dal import terms as terms_dal
from auto_ontology.server import graph_binding
from auto_ontology.server.commands import apply as applying
from auto_ontology.server.commands import interpret as interpreting
from auto_ontology.server.commands.operations import (
    MAX_OBJECTS,
    MAX_OPERATIONS,
    PROCESSES,
    TAXONOMY,
    ProcessOperation,
    TaxonomyOperation,
)
from auto_ontology.server.authz import current_caller, has_permission
from auto_ontology.server.identity import resolve_internal_user
from auto_ontology.store.graph_schema import name_key

logger = logging.getLogger(__name__)

router = APIRouter()


class Synonyms(BaseModel):
    term: str = Field(min_length=1, max_length=200, description="The Term's name.")
    add: list[str] = Field(
        default_factory=list,
        max_length=50,
        description="Other names to give the Term, beside those it has.",
    )
    remove: list[str] = Field(
        default_factory=list,
        max_length=50,
        description="Other names of the Term to take away.",
    )

    @model_validator(mode="after")
    def _changes_something(self) -> Synonyms:
        if not (self.add or self.remove):
            raise ValueError("give the other names to add or to remove")
        return self

    def applied(self, synonyms: list[str]) -> list[str]:
        """``synonyms`` with those of :attr:`add` it lacks after them, and
        without those of :attr:`remove`, names compared as a command's are."""
        gone = {name_key(name) for name in self.remove}
        kept = [name for name in synonyms if name_key(name) not in gone]
        known = {name_key(name) for name in kept}
        for name in self.add:
            if name.strip() and name_key(name) not in known | gone:
                kept.append(name.strip())
                known.add(name_key(name))
        return kept


class Acronym(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    description: str = Field(min_length=1, max_length=500)


class AgentOperations(BaseModel):
    reason: str = Field(
        min_length=1,
        max_length=500,
        description="Why, in one sentence: kept with each change in the graph.",
    )
    terms: list[TaxonomyOperation] = Field(
        default_factory=list, max_length=MAX_OPERATIONS
    )
    processes: list[ProcessOperation] = Field(
        default_factory=list, max_length=MAX_OPERATIONS
    )
    synonyms: list[Synonyms] = Field(default_factory=list, max_length=MAX_OPERATIONS)
    acronyms: list[Acronym] = Field(default_factory=list, max_length=MAX_OPERATIONS)

    @model_validator(mode="after")
    def _asks_something(self) -> AgentOperations:
        if not (self.terms or self.processes or self.synonyms or self.acronyms):
            raise ValueError("no change was given")
        return self


def _term(name: str, terms: list[dict[str, Any]]) -> dict[str, Any]:
    """The Term the Terms list shows as ``name``, or else the one that has it
    as a synonym, as a command's names are found."""
    key = name_key(name)
    found = [term for term in terms if name_key(term["name"]) == key] or [
        term
        for term in terms
        if key in {name_key(synonym) for synonym in term["synonyms"]}
    ]
    if len(found) != 1:
        raise HTTPException(
            status_code=422,
            detail=f"{len(found) or 'No'} Terms are named {name!r}. Nothing was changed.",
        )
    return found[0]


def _refresh_vectors(terms: list[str], acronyms: list[str]) -> None:
    from auto_ontology.vectors import bound as bound_vectors
    from auto_ontology.vectors import render

    try:
        bound_vectors.refresh(
            {render.TERM: terms, render.ACRONYM: acronyms}, dependents=True
        )
    except Exception:
        # The change stands without its vectors, as an edit on the pages does:
        # a search by meaning drops a vector older than its object.
        logger.warning("Could not refresh the vectors the agent changed", exc_info=True)


@router.post("/agent/operations")
def write_operations(request: Request, body: AgentOperations) -> dict[str, Any]:
    """Make the changes the body names, as the caller, in one write of the
    ontology, published once: ``terms`` (Terms and their IS_A and PART_OF)
    and ``processes`` (processes, steps, roles, systems and business rules)
    as the operations of ``POST /api/commands/interpret``, ``synonyms`` (other
    names added to a Term or taken from it) and new ``acronyms``.

    Names are resolved before anything is written, so a change cannot name
    what another of the same call adds. 422 with every name that matches
    nothing or several objects, for an acronym that exists, and above 200
    objects changed in all, or an acronym named twice; 403 for acronyms
    from a member who may not create them; nothing is written then.
    ``done`` lists what was written and ``skipped`` what the graph does not
    allow, with the reason, as ``POST /api/commands/apply`` does;
    ``generation`` is the one that holds the changes, ``null`` when none
    was made.
    """
    if body.acronyms and not has_permission(current_caller(request), "acronym:create"):
        raise HTTPException(
            status_code=403,
            detail="Your role does not let you add acronyms. Nothing was changed.",
        )
    member = resolve_internal_user(request, required=False)
    why = f"chat agent: {body.reason}"
    done: list[str] = []
    skipped: list[dict[str, str]] = []
    with graph_binding.writing(request) as write:
        plans = []
        for tab, operations in ((TAXONOMY, body.terms), (PROCESSES, body.processes)):
            if not operations:
                continue
            plan = interpreting.interpret(
                tab,
                why,
                ask=lambda _, schema, named=operations: schema(operations=named),
            )
            plans.append((tab, plan))
        problems = [plan.answer for _, plan in plans if not plan.operations]
        if problems:
            raise HTTPException(status_code=422, detail=" ".join(problems))
        shown = commands_dal.terms() if body.synonyms else []
        # Edits of one Term apply in order to what the one before left.
        renamed: dict[str, tuple[str, list[str]]] = {}
        for edit in body.synonyms:
            term = _term(edit.term, shown)
            _, current = renamed.get(term["id"], (edit.term, term["synonyms"]))
            renamed[term["id"]] = (edit.term, edit.applied(current))
        names = [a.name.strip() for a in body.acronyms]
        twice = sorted({name for name in names if names.count(name) > 1})
        taken = [name for name in names if settings_dal.find_acronym(name)]
        if twice or taken:
            said = [f"Acronyms named twice: {', '.join(twice)}." if twice else ""]
            said += [f"Acronyms exist already: {', '.join(taken)}." if taken else ""]
            raise HTTPException(
                status_code=422,
                detail=f"{' '.join(filter(None, said))} Nothing was changed.",
            )
        total = sum(plan.count for _, plan in plans) + len(renamed) + len(names)
        if total > MAX_OBJECTS:
            raise HTTPException(
                status_code=422,
                detail=f"That changes {total} objects, more than {MAX_OBJECTS} at a "
                "time: ask for less. Nothing was changed.",
            )
        for tab, plan in plans:
            try:
                outcome = applying.apply(
                    tab,
                    why,
                    plan.operations,
                    by=member,
                    owner=current_caller(request).role == "admin",
                )
            except applying.NotOwner as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
            except (applying.Refused, applying.Stale) as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            done += outcome.done
            skipped += outcome.skipped
        terms = []
        for term_id, (name, synonyms) in renamed.items():
            summary = f"Changed the other names of {name}"
            if terms_dal.update_term(
                term_id, synonyms=synonyms, modified_by=member, touch=True
            ):
                terms.append(term_id)
                done.append(summary)
            else:
                skipped.append({"summary": summary, "reason": "the Term is gone"})
        added = [
            settings_dal.create_acronym(name, a.description)["id"]
            for name, a in zip(names, body.acronyms, strict=True)
        ]
        done += [f"Added the acronym {name}" for name in names]
        if terms or added:
            graph_binding.after_commit(lambda: _refresh_vectors(terms, added))
    generation = write.head.generation if write is not None and done else None
    return {"data": {"done": done, "skipped": skipped, "generation": generation}}
