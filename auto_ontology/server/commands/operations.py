# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The closed sets of operations a command can be in the Taxonomy and
Processes views and on the Terms and Analysis pages: what the model answers,
by names, and what a preview holds and an apply takes, by ids; and the
question a command can ask instead."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from auto_ontology.utils.llm_invoke import StrictLLMOutputModel

TAXONOMY = "taxonomy"
PROCESSES = "processes"
TERMS = "terms"
ANALYSIS = "analysis"
Tab = Literal["taxonomy", "processes", "terms", "analysis"]

TaxonomyOp = Literal[
    "add_edge",
    "remove_edge",
    "certify",
    "reject",
    "certify_all",
    "reject_all",
    "add_term",
    "rename_term",
    "define_term",
    "remove_term",
]
ProcessOp = Literal[
    "rename_role",
    "edit_text",
    "certify",
    "reject",
    "certify_all",
    "reject_all",
    "add_step",
    "remove_step",
    "move_step",
    "link_steps",
    "unlink_steps",
    "add_rule",
    "edit_rule",
    "remove_rule",
    "assign_role",
    "unassign_role",
    "remove_role",
    "add_process",
    "remove_process",
    "assign_system",
    "unassign_system",
    "rename_system",
    "remove_system",
]
TermsOp = Literal[
    "certify",
    "reject",
    "certify_all",
    "reject_all",
    "add_term",
    "rename_term",
    "define_term",
    "remove_term",
]
AnalysisOp = Literal["certify", "reject", "certify_all", "reject_all"]
#: Every operation a preview can hold; the Terms and Analysis pages take
#: some of the views' by the same names.
Op = Literal[TaxonomyOp, ProcessOp]
OPERATIONS: dict[str, frozenset[str]] = {
    TAXONOMY: frozenset(TaxonomyOp.__args__),
    PROCESSES: frozenset(ProcessOp.__args__),
    TERMS: frozenset(TermsOp.__args__),
    ANALYSIS: frozenset(AnalysisOp.__args__),
}

#: The labels and relationship types a preview names, the graph's own
#: (:mod:`auto_ontology.dal.commands`): every label and type a statement
#: of a command names comes from these.
NodeLabel = Literal[
    "Term", "Process", "Step", "Role", "System", "BusinessRule", "CustomAnalysis"
]
LinkKind = Literal["IS_A", "PART_OF", "NEXT", "PERFORMS", "USES"]

#: Objects one apply changes at most.
MAX_OBJECTS = 200
#: Operations one command makes at most.
MAX_OPERATIONS = 50


class _Named(StrictLLMOutputModel):
    target: (
        Literal["term", "edge", "process", "step", "role", "system", "rule"] | None
    ) = Field(
        default=None,
        description="What certify or reject acts on, and what edit_text rewrites.",
    )
    relation: Literal["IS_A", "PART_OF"] | None = Field(
        default=None, description="The kind of an edge."
    )
    name: str | None = Field(
        default=None,
        description="A Term's, role's or process's name, as the member wrote it.",
    )
    narrower: str | None = Field(
        default=None,
        description="An edge's narrower Term: the kind or the part.",
    )
    broader: str | None = Field(
        default=None,
        description="An edge's broader Term: what it is a kind or a part of.",
    )
    process: str | None = Field(default=None, description="A process's name.")
    system: str | None = Field(
        default=None,
        description="A system's name, as the member wrote it: the system a "
        "step uses, or the one renamed, removed, certified or rejected.",
    )
    position: int | None = Field(
        default=None,
        description="A step's number; for add_step where the new step goes.",
    )
    to_position: int | None = Field(
        default=None,
        description="move_step: the step's new number; link_steps and "
        "unlink_steps: the number of the step the link goes to.",
    )
    rule: str | None = Field(
        default=None, description="Words of the business rule meant, as shown."
    )
    text: str | None = Field(
        default=None, description="The new name or text, word for word."
    )
    scope: Literal["tab", "process"] | None = Field(
        default=None,
        description="certify_all and reject_all: everything shown, or one process.",
    )


class Question(StrictLLMOutputModel):
    """A question about what the ontology holds, as one of the graph queries
    that count and list
    (:mod:`auto_ontology.retrieval.semantic_chat.graph_queries`). It has no
    field of free text: a model fills one the command gave nothing for, with
    a word of the command or the word null, and the answer would then be of
    other items than those asked about."""

    query: Literal["count", "list", "gaps"] = Field(
        description="count: how many items of the type there are; list: which; "
        "gaps: the items of the type that lack what missing names, also for "
        "how many lack it."
    )
    type: str = Field(
        description="The items asked about: Term, Acronym, Process, Step, Role, "
        "System, BusinessRule, Table, Column, Metric or Document."
    )
    state: Literal["extracted", "certified"] | None = Field(
        default=None,
        description="Only the items waiting for review (extracted) or "
        "certified, when the question says so.",
    )
    missing: Literal["definition", "source", "source_lost", "role"] | None = Field(
        default=None,
        description="gaps: what the items lack. role: a Step no role performs, "
        "a Process with such a step. source_lost: the source was lost.",
    )


class TaxonomyOperation(_Named):
    op: TaxonomyOp


class ProcessOperation(_Named):
    op: ProcessOp


_QUESTION = Field(
    default=None,
    description="The question, when the command asks what the ontology holds "
    "and no change; null otherwise.",
)
_NOT_UNDERSTOOD = Field(
    default=None,
    description="What of the command neither the operations nor a question "
    "can do, in one sentence; null when they do all of it.",
)


class TaxonomyAnswer(StrictLLMOutputModel):
    operations: list[TaxonomyOperation] = Field(max_length=MAX_OPERATIONS)
    question: Question | None = _QUESTION
    not_understood: str | None = _NOT_UNDERSTOOD


class ProcessAnswer(StrictLLMOutputModel):
    operations: list[ProcessOperation] = Field(max_length=MAX_OPERATIONS)
    question: Question | None = _QUESTION
    not_understood: str | None = _NOT_UNDERSTOOD


class TermsOperation(StrictLLMOutputModel):
    op: TermsOp
    name: str | None = Field(
        default=None, description="The Term's name, as the member wrote it."
    )
    text: str | None = Field(
        default=None,
        description="rename_term: the new name; add_term and define_term: the "
        "definition, word for word.",
    )
    view: Literal["glossary", "data"] | None = Field(
        default=None,
        description="certify_all and reject_all: only the Terms of the glossary "
        "or only the Terms from data, when the command says so.",
    )


class AnalysisOperation(StrictLLMOutputModel):
    op: AnalysisOp
    name: str | None = Field(
        default=None,
        description="The suggested question's name, as the member wrote it.",
    )


class Explain(StrictLLMOutputModel):
    """One item of the page a command asks to have explained. The name is the
    whole of it and is required: the object is there only for a command that
    names what to explain."""

    name: str = Field(
        description="The name of the item to explain, as the member wrote it."
    )


class AnalysisQuestion(StrictLLMOutputModel):
    """A question about the suggested questions the Analysis page lists."""

    query: Literal["count", "list"] = Field(
        description="count: how many suggested questions there are; list: which."
    )
    state: Literal["suggested", "certified", "rejected"] | None = Field(
        default=None,
        description="Only those waiting for a decision (suggested), certified "
        "or rejected, when the question says so.",
    )


_EXPLAIN = Field(
    default=None,
    description="The item to explain, when the command asks what one item is "
    "or means and no change; null otherwise.",
)


class TermsAnswer(StrictLLMOutputModel):
    operations: list[TermsOperation] = Field(max_length=MAX_OPERATIONS)
    question: Question | None = _QUESTION
    explain: Explain | None = _EXPLAIN
    not_understood: str | None = _NOT_UNDERSTOOD


class AnalysisAnswer(StrictLLMOutputModel):
    operations: list[AnalysisOperation] = Field(max_length=MAX_OPERATIONS)
    question: AnalysisQuestion | None = _QUESTION
    explain: Explain | None = _EXPLAIN
    not_understood: str | None = _NOT_UNDERSTOOD


class Target(BaseModel):
    """An object an operation acts on: a node by its label, or a
    relationship by its type."""

    label: NodeLabel | LinkKind
    id: str
    name: str


class Check(BaseModel):
    """What an object was when the preview was made
    (:func:`auto_ontology.dal.commands.fingerprints`); a ``HAS_STEP``
    check is the steps of the process ``id``, in their order."""

    label: NodeLabel | LinkKind | Literal["HAS_STEP"]
    id: str
    name: str
    fingerprint: str


class Planned(BaseModel):
    """One operation of a preview, by ids. ``targets`` are what it changes:
    for ``add_edge`` and ``link_steps`` the two ends, narrower or first
    step first; for ``assign_role``, ``unassign_role``, ``assign_system``
    and ``unassign_system`` the role or the system, then the step, and the
    step alone for a role or a system the apply adds, named by ``text``. ``process`` is the process of a step or rule operation,
    ``position`` where ``add_step`` and ``move_step`` put the step, ``text``
    the new name or text. ``count`` is how many objects it changes, each
    step whose number it changes among them."""

    op: Op
    summary: str
    relation: LinkKind | None = None
    targets: list[Target] = Field(default_factory=list)
    process: str | None = None
    position: int | None = None
    text: str | None = Field(default=None, max_length=2000)
    #: The role an added step is performed by, added when no role has the name.
    role: str | None = Field(default=None, max_length=200)
    #: The system an added step uses, added when no system has the name.
    system: str | None = Field(default=None, max_length=200)
    #: The name of a Term the operation adds; ``text`` is then its definition.
    name: str | None = Field(default=None, max_length=200)
    count: int = 1
    checks: list[Check] = Field(default_factory=list)
