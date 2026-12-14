# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""A ``graph`` answer (HWORKS-3744): one of a fixed set of read-only queries
of the ontology graph, which the plan picks with its parameters, never
Cypher of the model's own.

* ``count``: the items of a type, or of each of several types, in a review
  state or from a document;
* ``list``: the items of a type, and whose name holds some words, by name,
  a page of at most :data:`ROW_CAP` from an offset;
* ``neighbours``: what an item is related to, one or two steps away, by one
  relationship type or all;
* ``process``: a process's steps in order, with the roles that perform each
  and the systems it uses, and the business rules stated in the same
  documents, which the extraction ties to no process;
* ``path``: how two items are related: through the table two Terms share
  as the Terms page relates them, else the shortest path of at most
  :data:`MAX_PATH` steps;
* ``gaps``: the items of a type with no definition, no source, or whose
  source was lost; the steps no role performs, and the processes with such
  a step.

A Term reaches a table as the Terms page's "Related" reads it
(:func:`auto_ontology.dal.terms.fetch_term_table_pairs`): the table
represents it, or a column of the table has an attribute of the Term or
refers to one. ``neighbours`` and ``path`` read those links as one step
between the table and the Term, and two Terms that share a table as related
through it.

Each is Cypher of this module: its labels, relationship types and
properties are written here, and every value of the reply is a parameter.
An item a reply names is resolved first (:meth:`GraphQueries.resolve`): by
its exact name or a synonym, then by the words of its name, then by meaning
through the vectors; a name nothing fits runs no query.

The statements of one question run as the Cypher tab runs a member's
(:mod:`auto_ontology.server.graph.query`): within its
:data:`TIMEOUT_SECONDS` in all, each stopping at the rows asked for, at most
:data:`ROW_CAP`, and a count one row. They read the generation the chat was
pinned to and show what the Terms, Processes and Documents views show a
member: a statement a person rejected never, nor what hangs on it, nor an
item only documents the path guard refuses now state, and only the labels
and relationship types the project's copy holds for every role
(:mod:`auto_ontology.store.allowlist`), without the quotes, passages and
column values some roles may not read.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from auto_ontology.retrieval.entity_coverage.state import DEFAULT_MAX_DISTANCE
from auto_ontology.retrieval.semantic_chat.retrieve import words
from auto_ontology.server.graph import query as cypher_tab
from auto_ontology.store import graph_schema as gs
from auto_ontology.store.context import graph
from auto_ontology.utils.plural import plural

logger = logging.getLogger(__name__)

COUNT = "count"
LIST = "list"
NEIGHBOURS = "neighbours"
PROCESS = "process"
PATH = "path"
GAPS = "gaps"
QUERIES = (COUNT, LIST, NEIGHBOURS, PROCESS, PATH, GAPS)

TIMEOUT_SECONDS = cypher_tab.TIMEOUT_SECONDS
#: Rows an answer holds, at most; a count is one. Read at call time, so a
#: test can lower it.
ROW_CAP = cypher_tab.DEFAULT_LIMIT
#: Rows of a list or of the gaps when the reply asks for no page size.
PAGE_SIZE = 50
MAX_DEPTH = 2
MAX_PATH = 4
#: The columns of a graph answer's rows that hold a quantity, which a chart
#: draws. A step's position and a neighbour's depth are places, not
#: quantities.
NUMBERS = ("count",)

EXTRACTED = "extracted"
CERTIFIED = "certified"
REJECTED = "rejected"
STATES = (EXTRACTED, CERTIFIED)
DEFINITION = "definition"
SOURCE = "source"
SOURCE_LOST = "source_lost"
ROLE = "role"
MISSING = (DEFINITION, SOURCE, SOURCE_LOST, ROLE)
#: What a list cut at its page tells its reader, which a caller that holds
#: no earlier turn words its own way.
NEXT_PAGE = "ask for the next page for more"

#: Items a resolution names beside the one it took, at most.
OTHERS = 5
#: Hits by meaning within this much of the best one's distance fit about as
#: well as it does.
MEANING_MARGIN = 0.05
#: Candidates one lookup of a name reads per label, at most.
_CANDIDATES = 10
_TIMED_OUT = "StatementTimeout"

V = Callable[[str], str]


# -- what a member is shown --------------------------------------------------


def _documents_of(v: str) -> str:
    """The ids of the documents that state ``v``: those it cites and the one
    it names."""
    return (
        f"([({v})-[:CITES]->(_d:Document) | _d.id]"
        f" + CASE WHEN {v}.document_id IS NULL THEN [] ELSE [{v}.document_id] END)"
    )


def _not_only_hidden(v: str) -> str:
    """``v`` is stated by no document, or by one the path guard lets the app
    read now (``$hidden`` are those it refuses)."""
    found = _documents_of(v)
    return f"(size({found}) = 0 OR any(_h IN {found} WHERE NOT _h IN $hidden))"


def _reviewed(v: str) -> str:
    """A statement of a document a member sees: not rejected, and stated by
    a document the path guard lets the app read."""
    return (
        f"coalesce({v}.state, '{EXTRACTED}') <> '{REJECTED}' AND {_not_only_hidden(v)}"
    )


def _step(v: str) -> str:
    """A step a member sees: its process too, since a step hangs on it."""
    return (
        f"{_reviewed(v)} AND EXISTS {{ MATCH (_p:{gs.PROCESS})-[:{gs.HAS_STEP}]->({v})"
        f" WHERE {_reviewed('_p')} }}"
    )


def _term(v: str) -> str:
    """A Term as the Terms view counts one (``dal.terms``): one compile made
    that a table represents, or one a document made that nobody rejected,
    stated by a document the path guard lets the app read."""
    return (
        f"(({v}.source = '{gs.SEMANTIC_SOURCE}'"
        f" AND EXISTS {{ MATCH (:{gs.TABLE})-[:{gs.REPRESENTS}]->({v}) }})"
        f" OR ({v}.source = '{gs.DOCUMENT_SOURCE}'"
        f" AND coalesce({v}.state, '') <> '{REJECTED}' AND {_not_only_hidden(v)}))"
    )


def _always(v: str) -> str:
    return "true"


def _document(v: str) -> str:
    return f"NOT {v}.id IN $hidden"


def _both_certified(v: str) -> str:
    return (
        f"(coalesce({v}.name_certified, false)"
        f" AND coalesce({v}.description_certified, false))"
    )


def _state_is(state: str) -> V:
    return lambda v: f"{v}.state = '{state}'"


def _description_certified(v: str) -> str:
    return f"coalesce({v}.description_certified, false)"


def _no_definition(v: str) -> str:
    return f"trim(coalesce({v}.description, '')) = ''"


def _no_citation(v: str) -> str:
    return f"size({_documents_of(v)}) = 0"


def _term_no_source(v: str) -> str:
    return (
        f"{_no_citation(v)}"
        f" AND NOT EXISTS {{ MATCH (:{gs.TABLE})-[:{gs.REPRESENTS}]->({v}) }}"
    )


def _source_lost(v: str) -> str:
    return f"coalesce({v}.source_lost, false)"


def _step_no_role(v: str) -> str:
    """No role a member sees performs the step ``v``."""
    return (
        f"size([(_r:{gs.ROLE})-[_x:{gs.PERFORMS}]->({v}) WHERE {_reviewed('_r')}"
        f" AND {_related('_x')} | _r.id]) = 0"
    )


def _process_no_role(v: str) -> str:
    """A step of the process ``v`` that a member sees has no role."""
    return (
        f"EXISTS {{ MATCH ({v})-[:{gs.HAS_STEP}]->(_s:{gs.PROCESS_STEP})"
        f" WHERE {_reviewed('_s')} AND {_step_no_role('_s')} }}"
    )


def _name(v: str) -> str:
    return f"{v}.name"


def _text(v: str) -> str:
    return f"{v}.text"


def _document_name(v: str) -> str:
    return f"coalesce({v}.name, {v}.path)"


@dataclass(frozen=True)
class ItemType:
    """A type of item a graph query reads: its label, how it is named in a
    sentence, and the Cypher, of a node bound to the variable given, of
    whether a member sees it, its name, its state, and each filter it takes
    (``None`` for one it does not)."""

    label: str
    one: str
    many: str
    visible: V
    name: V = _name
    state: V | None = None
    certified: V | None = None
    extracted: V | None = None
    no_definition: V | None = None
    no_source: V | None = None
    source_lost: V | None = None
    no_role: V | None = None
    synonyms: bool = False
    #: Whether the ontology's vectors hold it, so that it is found by meaning.
    vectors: bool = False
    #: The catalog's path to it, from its database, names its page.
    catalog: bool = False

    def filter(self, name: str) -> V | None:
        return getattr(self, name)


def _review_state(v: str) -> str:
    return f"coalesce({v}.state, '{EXTRACTED}')"


def _term_state(v: str) -> str:
    return f"coalesce({v}.state, CASE WHEN {_both_certified(v)} THEN '{CERTIFIED}' END)"


def _catalog_state(v: str) -> str:
    return f"CASE WHEN {_description_certified(v)} THEN '{CERTIFIED}' END"


def _reviewed_type(label: str, one: str, many: str, **options: Any) -> ItemType:
    values: dict[str, Any] = {
        "visible": _reviewed,
        "state": _review_state,
        "certified": _state_is(CERTIFIED),
        "extracted": _state_is(EXTRACTED),
        "no_source": _no_citation,
        "source_lost": _source_lost,
    }
    values.update(options)
    return ItemType(label, one, many, **values)


def _catalog_type(label: str, one: str, many: str) -> ItemType:
    return ItemType(
        label,
        one,
        many,
        _always,
        state=_catalog_state,
        certified=_description_certified,
        no_definition=_no_definition,
        vectors=label in (gs.TABLE, gs.COLUMN),
        catalog=True,
    )


#: The types of item, by label, in the order a name is looked up across them.
TYPES: dict[str, ItemType] = {
    t.label: t
    for t in (
        ItemType(
            gs.TERM,
            "Term",
            "Terms",
            _term,
            state=_term_state,
            certified=_both_certified,
            extracted=_state_is(EXTRACTED),
            no_definition=_no_definition,
            no_source=_term_no_source,
            source_lost=_source_lost,
            synonyms=True,
            vectors=True,
        ),
        _reviewed_type(gs.PROCESS, "process", "processes", no_role=_process_no_role),
        _reviewed_type(
            gs.PROCESS_STEP,
            "step",
            "steps",
            visible=_step,
            name=_text,
            no_role=_step_no_role,
        ),
        _reviewed_type(gs.ROLE, "role", "roles"),
        _reviewed_type(gs.SYSTEM, "system", "systems"),
        _reviewed_type(gs.BUSINESS_RULE, "business rule", "business rules", name=_text),
        _reviewed_type(
            gs.ACRONYM,
            "acronym",
            "acronyms",
            no_definition=_no_definition,
            vectors=True,
        ),
        _catalog_type(gs.TABLE, "table", "tables"),
        _catalog_type(gs.COLUMN, "column", "columns"),
        ItemType(
            gs.METRIC,
            "metric",
            "metrics",
            _always,
            no_definition=_no_definition,
            vectors=True,
        ),
        ItemType(gs.DOCUMENT, "document", "documents", _document, name=_document_name),
        _catalog_type(gs.DATABASE, "database", "databases"),
        _catalog_type(gs.SCHEMA, "schema", "schemas"),
        ItemType(gs.TAG, "tag", "tags", _always),
    )
}


#: The relationship types the queries walk, each with how a sentence reads
#: it from its start to its end. A relationship that names itself
#: (``RELATED_TO {name: 'places'}``) reads as its name.
RELATIONSHIPS: dict[str, str] = {
    gs.IS_A: "is a kind of",
    gs.PART_OF: "is part of",
    gs.RELATED_TO: "is related to",
    gs.HAS_STEP: "has the step",
    gs.NEXT: "is followed by",
    gs.PERFORMS: "performs",
    gs.USES: "uses",
    gs.ABOUT: "is about",
    gs.SAME_AS: "is the same as",
    gs.REPRESENTS: "represents",
    gs.CONTAINS: "contains",
    gs.READS: "reads",
    gs.TAGGED: "is tagged",
    gs.FOREIGN_KEY: "refers to",
    gs.CITES: "is stated in",
}
_WALKED = "[" + ", ".join(f"'{kind}'" for kind in RELATIONSHIPS) + "]"


def _related(r: str) -> str:
    """A relationship a member sees: one of :data:`RELATIONSHIPS`, not
    rejected, and not one only a document the path guard refuses states."""
    return (
        f"type({r}) IN {_WALKED}"
        f" AND coalesce({r}.state, '{EXTRACTED}') <> '{REJECTED}'"
        f" AND NOT coalesce({r}.document_id, '') IN $hidden"
    )


#: Labels an item is joined to many others through, not related by: a path
#: and the second step of the neighbours go through none of them.
HUBS = (gs.DOCUMENT, gs.TAG)


def _not_hub(v: str) -> str:
    return " AND ".join(f"NOT {v}:{label}" for label in HUBS)


def _seen(v: str) -> str:
    """A node of any of :data:`TYPES` that a member sees."""
    return (
        "("
        + " OR ".join(f"({v}:{t.label} AND {t.visible(v)})" for t in TYPES.values())
        + ")"
    )


def _any_name(v: str) -> str:
    """The name of a node of any of :data:`TYPES`."""
    named = {label: t.name(v) for label, t in TYPES.items() if t.name(v) != _name(v)}
    cases = " ".join(f"WHEN {v}:{label} THEN {text}" for label, text in named.items())
    return f"CASE {cases} ELSE {v}.name END"


# -- the reply and its check ---------------------------------------------------


def _gap(missing: str) -> str:
    """The :class:`ItemType` filter of the gap ``missing``."""
    return missing if missing == SOURCE_LOST else f"no_{missing}"


class TimedOut(cypher_tab.TimedOut):
    """The statements of one question ran past :data:`TIMEOUT_SECONDS`."""


@dataclass(frozen=True)
class Asked:
    """A graph query as checked: what :class:`~.plan.GraphAsked` asked, its
    names trimmed, its type a label of :data:`TYPES` and its bounds kept."""

    query: str
    type: str | None = None
    name: str | None = None
    to: str | None = None
    to_type: str | None = None
    state: str | None = None
    document: str | None = None
    contains: str | None = None
    depth: int = 1
    relationship: str | None = None
    missing: str | None = None
    offset: int = 0
    page_size: int = PAGE_SIZE
    #: Whether the page size asked for was above :data:`ROW_CAP`.
    capped: bool = False
    #: The labels a count of several types counts, ``type`` first; empty
    #: for one type.
    types: tuple[str, ...] = ()

    @property
    def counted(self) -> tuple[str, ...]:
        """The labels a count counts, one row each."""
        return self.types or ((str(self.type),) if self.type else ())

    def parameters(self) -> dict[str, Any]:
        """What the query was asked, without what it does not take."""
        found: dict[str, Any] = {
            "type": self.type,
            "types": list(self.types) or None,
            "name": self.name,
            "to": self.to,
            "to_type": self.to_type,
            "state": self.state,
            "document": self.document,
            "contains": self.contains,
            "relationship": self.relationship,
            "missing": self.missing,
        }
        if self.query == NEIGHBOURS:
            found["depth"] = self.depth
        if self.query in (LIST, GAPS):
            found["offset"] = self.offset
            found["page_size"] = self.page_size
        return {key: value for key, value in found.items() if value is not None}


_ARTICLE = re.compile(r"^(?:the|a|an)\s+", re.IGNORECASE)


def type_of(text: str | None) -> str | None:
    """The label of :data:`TYPES` that ``text`` names, as a label, its words
    or their plural (``BusinessRule``, ``business rules``); ``None`` for
    none."""
    if not text:
        return None
    key = re.sub(r"[^a-z]", "", text.casefold())
    for label, t in TYPES.items():
        names = {re.sub(r"[^a-z]", "", w.casefold()) for w in (label, t.one, t.many)}
        if key in names:
            return label
    return None


def _named(text: str | None) -> str | None:
    """A name as a reply gives it, without a leading article."""
    text = _ARTICLE.sub("", " ".join(str(text or "").split()))
    return text or None


def check(asked: Any) -> Asked | str:
    """``asked``, a :class:`~.plan.GraphAsked`, as :class:`Asked`, or why it
    cannot be run, worded to end a sentence, which the model is told."""
    if asked is None:
        return "a graph reply needs graph, the query and its parameters"
    query = str(asked.query or "").strip().lower()
    if query not in QUERIES:
        return f"query {asked.query!r} is none of {', '.join(QUERIES)}"
    label = gs.PROCESS if query == PROCESS else type_of(asked.type)
    if asked.type and label is None:
        return f"type {asked.type!r} is none of {', '.join(TYPES)}"
    several = [str(text) for text in asked.types or () if text]
    if several and query != COUNT:
        return "only a count query takes types"
    counted: list[str] = [label] if label is not None and query == COUNT else []
    for text in several:
        found = type_of(text)
        if found is None:
            return f"type {text!r} is none of {', '.join(TYPES)}"
        counted.append(found)
    counted = list(dict.fromkeys(counted))
    if query == COUNT and counted:
        label = counted[0]
    to_type = type_of(asked.to_type) if query == PATH else None
    if query == PATH and asked.to_type and to_type is None:
        return f"to_type {asked.to_type!r} is none of {', '.join(TYPES)}"
    if query in (COUNT, LIST, GAPS) and label is None:
        return f"a {query} query needs the type of the items"
    name = _named(asked.name) if query in (NEIGHBOURS, PROCESS, PATH) else None
    to = _named(asked.to) if query == PATH else None
    if query in (NEIGHBOURS, PROCESS, PATH) and name is None:
        return f"a {query} query needs name, the item it starts from"
    if query == PATH and to is None:
        return "a path query needs to, the item the path ends at"
    state = str(asked.state or "").strip().lower() or None
    if state is not None:
        if state not in STATES:
            return f"state {asked.state!r} is none of {', '.join(STATES)}"
        if query not in (COUNT, LIST, GAPS):
            return f"a {query} query takes no state"
        for each in counted or [str(label)]:
            if TYPES[each].filter(state) is None:
                return f"{TYPES[each].many} are never {state}"
    missing = str(asked.missing or "").strip().lower() or None
    if query == GAPS:
        if missing not in MISSING:
            return f"a gaps query needs missing, one of {', '.join(MISSING)}"
        if TYPES[str(label)].filter(_gap(str(missing))) is None:
            return f"{TYPES[str(label)].many} have no {str(missing).replace('_', ' ')} to miss"
    elif missing is not None:
        return "only a gaps query takes missing"
    relationship = str(asked.relationship or "").strip().upper().replace(" ", "_")
    if relationship and relationship not in RELATIONSHIPS:
        return (
            f"relationship {asked.relationship!r} is none of {', '.join(RELATIONSHIPS)}"
        )
    if relationship and query != NEIGHBOURS:
        return "only a neighbours query takes relationship"
    depth = asked.depth if asked.depth is not None else 1
    if query == NEIGHBOURS and depth not in range(1, MAX_DEPTH + 1):
        return f"depth is 1 or {MAX_DEPTH}, not {depth}"
    document = _named(asked.document)
    if document is not None and query not in (COUNT, LIST, GAPS):
        return f"a {query} query takes no document"
    if document is not None and gs.DOCUMENT in (*counted, label):
        return "documents come from no document"
    asked_size = asked.page_size if asked.page_size and asked.page_size > 0 else None
    cap = ROW_CAP
    paged = query in (LIST, GAPS)
    return Asked(
        query=query,
        type=label,
        name=name,
        to=to,
        to_type=to_type,
        state=state,
        document=document,
        contains=(" ".join(str(asked.contains or "").split()) or None)
        if query in (COUNT, LIST, GAPS)
        else None,
        depth=depth if query == NEIGHBOURS else 1,
        relationship=relationship or None,
        missing=missing,
        offset=max(asked.offset or 0, 0) if paged else 0,
        page_size=min(asked_size or PAGE_SIZE, cap),
        capped=paged and (asked_size or 0) > cap,
        types=tuple(counted) if len(counted) > 1 else (),
    )


# -- names -------------------------------------------------------------------


@dataclass(frozen=True)
class Item:
    id: str
    type: str
    name: str

    def record(self) -> dict[str, str]:
        return {"id": self.id, "type": self.type, "name": self.name}

    def said(self) -> str:
        return f'the {TYPES[self.type].one} "{self.name}"'


@dataclass(frozen=True)
class Resolution:
    """What a name in a reply was taken for: ``item``, found ``how``
    (``exact``, ``words`` or ``meaning``), and the ``others`` that fit about
    as well; no item when nothing fits."""

    asked: str
    item: Item | None
    how: str | None = None
    others: tuple[Item, ...] = ()

    def record(self) -> dict[str, Any]:
        return {
            "asked": self.asked,
            "item": self.item.record() if self.item else None,
            "how": self.how,
            "others": [other.record() for other in self.others],
        }


#: ``(text, labels) -> hits``: the vectors searched by meaning, each hit with
#: ``id``, ``label`` and ``score``, its distance, best first.
Search = Callable[[str, Sequence[str]], Sequence[Mapping[str, Any]]]


def default_search(text: str, labels: Sequence[str]) -> list[Mapping[str, Any]]:
    from auto_ontology.retrieval.data_access.semantic_search import (
        search_semantic_index,
    )
    from auto_ontology.utils import get_semantic_objects_retriever

    return search_semantic_index(
        get_semantic_objects_retriever(),
        text,
        label_filter=list(labels),
        per_label_k=OTHERS + 1,
    )


def refused_documents() -> set[str]:
    """The ids of the documents the graph holds that the path guard refuses
    now, or whose entry it refuses."""
    from auto_ontology.dal.documents import document_paths
    from auto_ontology.documents.sources import refused_now

    return set(refused_now(document_paths()))


# -- an answer -----------------------------------------------------------------


@dataclass
class Answer:
    """A graph query's answer: the sentence above its rows, which the app
    composes, the rows, and whether they were cut."""

    asked: Asked
    text: str
    columns: list[str] = field(default_factory=list)
    rows: list[dict[str, Any]] = field(default_factory=list)
    cut: bool = False
    total: int | None = None
    #: The names of the reply as they were resolved, by parameter.
    resolved: dict[str, Resolution] = field(default_factory=dict)
    #: False when a name of the reply fit nothing, and no query ran.
    ran: bool = True

    def record(self) -> dict[str, Any]:
        """What the answer's ``semantic_query`` keeps of it: the query, its
        parameters, what each name was taken for, the rows' count, whether
        they were cut, and the total of a list or of a process's steps and
        rules."""
        return {
            "query": self.asked.query,
            "parameters": self.asked.parameters(),
            "resolved": {key: r.record() for key, r in self.resolved.items()},
            "rows": len(self.rows),
            "total": self.total,
            "cut": self.cut,
            "ran": self.ran,
        }


def _quoted(items: Sequence[Item]) -> str:
    names = [f'"{item.name}" ({TYPES[item.type].one})' for item in items]
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def _choice(resolution: Resolution) -> str:
    """What an answer says of a name for which several items fit about
    equally: which it took and which others fit."""
    if resolution.item is None or not resolution.others:
        return ""
    fit = "fits" if len(resolution.others) == 1 else "fit"
    return (
        f'For "{resolution.asked}" I took {resolution.item.said()}; '
        f"{_quoted(resolution.others)} {fit} as well. "
    )


@dataclass
class GraphQueries:
    """The graph queries of one system, on the bound graph. ``hidden`` gives
    the documents the path guard refuses now, ``search`` the vectors by
    meaning."""

    hidden: Callable[[], set[str]] = refused_documents
    search: Search = default_search

    def answer(self, asked: Asked) -> Answer:
        """The answer to ``asked``. Raises :class:`TimedOut` when its
        statements run past :data:`TIMEOUT_SECONDS` together, and what relate
        raises for one that fails."""
        run = _Run(time.monotonic() + TIMEOUT_SECONDS, sorted(self.hidden()))
        every = list(TYPES)
        lookups = [
            ("name", asked.name, [asked.type] if asked.type else every),
            ("to", asked.to, [asked.to_type] if asked.to_type else every),
            ("document", asked.document, [gs.DOCUMENT]),
        ]
        resolved: dict[str, Resolution] = {}
        for key, text, labels in lookups:
            if text is None:
                continue
            found = self.resolve(text, labels, run)
            resolved[key] = found
            if found.item is None:
                return Answer(
                    asked, _nothing(text, labels), resolved=resolved, ran=False
                )
        answer = _QUERY_RUNNERS[asked.query](asked, resolved, run)
        answer.resolved = resolved
        answer.text = "".join(_choice(r) for r in resolved.values()) + answer.text
        return answer

    def process_named(self, text: str) -> Item | None:
        """The process ``text`` names, by its exact name or the words of it
        as a reply's name is resolved; ``None`` when none does. Raises
        :class:`TimedOut` past :data:`TIMEOUT_SECONDS`."""
        name = _named(text)
        if name is None:
            return None
        run = _Run(time.monotonic() + TIMEOUT_SECONDS, sorted(self.hidden()))
        return self.resolve(name, [gs.PROCESS], run).item

    def resolve(self, text: str, labels: Sequence[str], run: _Run) -> Resolution:
        """The item of one of ``labels`` that ``text`` names: by its exact
        name or a synonym, then by the words of its name, then by meaning;
        none when nothing fits."""
        wanted = " ".join(text.casefold().split())
        exact: list[Item] = []
        for label in labels:
            t = TYPES[label]
            match = [f"toLower({t.name('n')}) = $name"]
            if t.synonyms:
                match.append(
                    "any(_s IN coalesce(n.synonyms, []) WHERE toLower(_s) = $name)"
                )
            if label == gs.DOCUMENT:
                match.append("toLower(n.path) = $name")
            exact += _items(
                label,
                run.read(
                    f"MATCH (n:{label})\nWHERE {t.visible('n')} AND ({' OR '.join(match)})\n"
                    f"RETURN n.id AS id, {t.name('n')} AS name\n"
                    f"ORDER BY toLower(name), id LIMIT {_CANDIDATES}",
                    name=wanted,
                ),
            )
        if exact:
            return Resolution(text, exact[0], "exact", tuple(exact[1 : OTHERS + 1]))
        found = words(wanted)
        named: list[Item] = []
        for label in labels:
            t = TYPES[label]
            # "returns process" names the process by "returns".
            own = [w for w in found if w not in words(f"{t.one} {t.many}")]
            if not own:
                continue
            holds = [f"toLower({t.name('n')}) CONTAINS _w"]
            if t.synonyms:
                holds.append(
                    "any(_s IN coalesce(n.synonyms, []) WHERE toLower(_s) CONTAINS _w)"
                )
            named += _items(
                label,
                run.read(
                    f"MATCH (n:{label})\nWHERE {t.visible('n')}"
                    f" AND all(_w IN $words WHERE {' OR '.join(holds)})\n"
                    f"RETURN n.id AS id, {t.name('n')} AS name\n"
                    f"ORDER BY size(name), toLower(name), id LIMIT {_CANDIDATES}",
                    words=own,
                ),
            )
        if named:
            named.sort(key=lambda item: (len(item.name), item.name.casefold(), item.id))
            return Resolution(text, named[0], "words", tuple(named[1 : OTHERS + 1]))
        return self._by_meaning(
            text, [label for label in labels if TYPES[label].vectors], run
        )

    def _by_meaning(self, text: str, labels: list[str], run: _Run) -> Resolution:
        """The item of ``labels`` the vectors find nearest ``text`` within
        :data:`DEFAULT_MAX_DISTANCE`, of those a member sees, and the others
        within :data:`MEANING_MARGIN` of it."""
        if not labels:
            return Resolution(text, None)
        try:
            hits = list(self.search(text, labels))
        except Exception:
            logger.warning("Searching a name by meaning failed", exc_info=True)
            return Resolution(text, None)
        scores: dict[str, float] = {}
        by_label: dict[str, list[str]] = {}
        for hit in hits:
            label, score = hit.get("label"), hit.get("score")
            if label not in labels or score is None or hit.get("id") is None:
                continue
            if float(score) > DEFAULT_MAX_DISTANCE:
                continue
            found = str(hit["id"])
            scores[found] = min(float(score), scores.get(found, float(score)))
            by_label.setdefault(str(label), []).append(found)
        seen: list[Item] = []
        for label, ids in by_label.items():
            t = TYPES[label]
            seen += _items(
                label,
                run.read(
                    f"MATCH (n:{label})\nWHERE n.id IN $ids AND {t.visible('n')}\n"
                    f"RETURN n.id AS id, {t.name('n')} AS name",
                    ids=ids,
                ),
            )
        if not seen:
            return Resolution(text, None)
        seen.sort(key=lambda item: (scores[item.id], item.name.casefold(), item.id))
        best = scores[seen[0].id]
        others = [i for i in seen[1:] if scores[i.id] - best <= MEANING_MARGIN]
        return Resolution(text, seen[0], "meaning", tuple(others[:OTHERS]))


def _items(label: str, rows: Sequence[Mapping[str, Any]]) -> list[Item]:
    return [Item(str(r["id"]), label, str(r["name"] or "")) for r in rows]


def _nothing(text: str, labels: Sequence[str]) -> str:
    if len(labels) == 1:
        return f'No {TYPES[labels[0]].one} of the ontology is named "{text}", so no query ran.'
    return f'Nothing in the ontology is named "{text}", so no query ran.'


# -- running -------------------------------------------------------------------


@dataclass
class _Run:
    """The statements of one question: one deadline, and the documents the
    path guard refuses."""

    deadline: float
    hidden: list[str]

    def read(self, statement: str, **parameters: Any) -> list[dict[str, Any]]:
        """Run ``statement`` on the bound graph within what is left of the
        deadline, with ``$hidden`` among its parameters."""
        values = {"hidden": self.hidden, **parameters}

        def work(db: Any) -> list[dict[str, Any]]:
            previous = db.statement_timeout
            try:
                db.statement_timeout = self._left()
                return [dict(row) for row in db.execute(statement, values)]
            except Exception as error:
                if getattr(error, "kind", None) == _TIMED_OUT:
                    raise TimedOut(str(error)) from error
                raise
            finally:
                db.statement_timeout = previous

        found = graph().call(work)
        if time.monotonic() > self.deadline:
            raise TimedOut("the time limit passed while its rows were read")
        return found

    def _left(self) -> float:
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise TimedOut("the time limit passed")
        return left


def _conditions(
    t: ItemType, asked: Asked, resolved: Mapping[str, Resolution]
) -> tuple[list[str], dict[str, Any]]:
    """The conditions on ``n`` of a count, a list or the gaps, and their
    parameters."""
    conditions = [t.visible("n")]
    parameters: dict[str, Any] = {}
    if asked.state:
        state = t.filter(asked.state)
        assert state is not None
        conditions.append(state("n"))
    if "document" in resolved and resolved["document"].item is not None:
        conditions.append(
            "(n.document_id = $document OR EXISTS { MATCH (n)-[_c:CITES]->(:Document {id: $document})"
            f" WHERE coalesce(_c.state, '{EXTRACTED}') <> '{REJECTED}' }})"
        )
        parameters["document"] = resolved["document"].item.id
    if asked.contains:
        conditions.append(f"toLower({t.name('n')}) CONTAINS toLower($contains)")
        parameters["contains"] = asked.contains
    if asked.query == GAPS and asked.missing:
        test = t.filter(_gap(asked.missing))
        assert test is not None
        conditions.append(test("n"))
    return conditions, parameters


def _noun(t: ItemType, asked: Asked, count: int) -> str:
    """``count`` items of ``t`` in the state asked for: ``3 certified
    processes``, ``no roles``."""
    noun = plural(count, t.one, t.many)
    if asked.state:
        number, _, word = noun.partition(" ")
        noun = f"{number} {asked.state} {word}"
    return f"no {noun[2:]}" if count == 0 else noun


def _filtered(asked: Asked, resolved: Mapping[str, Resolution]) -> str:
    """The name and document filters of a count, a list or the gaps, in
    words: `` from "wwi_order_guide.docx"``."""
    said = ""
    if asked.contains:
        said += f' whose name holds "{asked.contains}"'
    document = resolved.get("document")
    if document is not None and document.item is not None:
        said += f' from "{document.item.name}"'
    return said


def _which(
    t: ItemType, asked: Asked, resolved: Mapping[str, Resolution], count: int
) -> str:
    """The items a count, a list or the gaps read, in words: ``3 certified
    processes from "wwi_order_guide.docx"``."""
    noun = plural(count, t.one, t.many)
    if asked.state:
        number, _, word = noun.partition(" ")
        noun = f"{number} {asked.state} {word}"
    return noun + _filtered(asked, resolved)


def _count(asked: Asked, resolved: Mapping[str, Resolution], run: _Run) -> Answer:
    rows = []
    for label in asked.counted:
        t = TYPES[label]
        conditions, parameters = _conditions(t, asked, resolved)
        [row] = run.read(
            f"MATCH (n:{t.label})\nWHERE {' AND '.join(conditions)}\nRETURN count(n) AS count",
            **parameters,
        )
        rows.append({"type": t.label, "count": int(row["count"])})
    nouns = [_noun(TYPES[row["type"]], asked, row["count"]) for row in rows]
    listed = nouns[0] if len(nouns) == 1 else f"{', '.join(nouns[:-1])} and {nouns[-1]}"
    are = "is" if rows[0]["count"] == 1 else "are"
    text = f"There {are} {listed}{_filtered(asked, resolved)}."
    return Answer(asked, text, ["type", "count"], rows)


def _page(asked: Asked, resolved: Mapping[str, Resolution], run: _Run) -> Answer:
    """A list, or the gaps: the total, and the page asked for by name."""
    t = TYPES[str(asked.type)]
    conditions, parameters = _conditions(t, asked, resolved)
    where = " AND ".join(conditions)
    [row] = run.read(
        f"MATCH (n:{t.label})\nWHERE {where}\nRETURN count(n) AS count", **parameters
    )
    total = int(row["count"])
    state = t.state("n") if t.state else "null"
    found = run.read(
        f"MATCH (n:{t.label})\nWHERE {where}\n"
        f"WITH n, {t.name('n')} AS name, {state} AS state\n"
        "RETURN n.id AS id, name, state\n"
        "ORDER BY toLower(name), id\nSKIP $offset LIMIT $limit",
        offset=asked.offset,
        limit=asked.page_size,
        **parameters,
    )
    rows = [
        {
            "name": r["name"],
            "type": t.label,
            **({"state": r["state"]} if t.state else {}),
            **(
                {"missing": asked.missing.replace("_", " ")}
                if asked.query == GAPS and asked.missing
                else {}
            ),
            "id": r["id"],
        }
        for r in found
    ]
    _with_catalog_paths(rows, run)
    cut = asked.offset + len(rows) < total
    if asked.query == GAPS:
        head = _gaps_head(t, asked, resolved, total)
    else:
        are = "is" if total == 1 else "are"
        head = f"There {are} {_which(t, asked, resolved, total)}".replace(
            f"There {are} 0 ", "There are no ", 1
        )
    if not rows:
        text = (
            f"{head}."
            if asked.offset == 0 or total == 0
            else (f"{head}, and none after the first {asked.offset:,}.")
        )
    elif asked.offset == 0 and not cut:
        text = f"{head}:"
    else:
        first, last = asked.offset + 1, asked.offset + len(rows)
        text = f"{head}. Here are {first:,} to {last:,}, by name"
        if asked.capped:
            text += f", the most an answer shows ({ROW_CAP:,})"
        if cut:
            text += f"; the list is cut there, {NEXT_PAGE}"
        text += ":"
    columns = list(rows[0]) if rows else ["name", "type", "id"]
    return Answer(asked, text, columns, rows, cut, total)


def _gaps_head(
    t: ItemType, asked: Asked, resolved: Mapping[str, Resolution], total: int
) -> str:
    # A sentence about none of the items still says which were asked about.
    one = f"{asked.state} {t.one}" if asked.state else t.one
    one += _filtered(asked, resolved)
    if asked.missing == ROLE:
        # A process lacks a role where one of its steps does.
        of_process = t.label == gs.PROCESS
        if total == 0:
            steps = f"step of every {one}" if of_process else one
            return f"Every {steps} has a role"
        have = "has" if total == 1 else "have"
        what = "a step with no role" if of_process else "no role"
        return f"{_which(t, asked, resolved, total)} {have} {what}"
    what = {
        DEFINITION: "no definition",
        SOURCE: "no source",
        SOURCE_LOST: "lost their source",
    }[str(asked.missing)]
    if total == 0:
        if asked.missing == SOURCE_LOST:
            return f"No {one} has lost its source"
        return f"Every {one} has a {str(asked.missing)}"
    have = "has" if total == 1 else "have"
    if asked.missing == SOURCE_LOST and total == 1:
        what = "lost its source"
    return f"{_which(t, asked, resolved, total)} {have} {what}"


def _with_catalog_paths(rows: list[dict[str, Any]], run: _Run) -> None:
    """Give each row of a table, column, schema or database ``focus``, the
    catalog's path to it from its database, which names its page, and every
    other row ``focus`` null, when any row has one."""
    paths = {
        gs.DATABASE: "MATCH (n:Database) WHERE n.id IN $ids RETURN n.id AS id, [n.id] AS path",
        gs.SCHEMA: (
            "MATCH (_db:Database)-[:CONTAINS]->(n:Schema) WHERE n.id IN $ids\n"
            "RETURN n.id AS id, [_db.id, n.id] AS path"
        ),
        gs.TABLE: (
            "MATCH (_db:Database)-[:CONTAINS]->(_s:Schema)-[:CONTAINS]->(n:Table)\n"
            "WHERE n.id IN $ids RETURN n.id AS id, [_db.id, _s.id, n.id] AS path"
        ),
        gs.COLUMN: (
            "MATCH (_db:Database)-[:CONTAINS]->(_s:Schema)-[:CONTAINS]->(_t:Table)"
            "-[:CONTAINS]->(n:Column)\n"
            "WHERE n.id IN $ids RETURN n.id AS id, [_db.id, _s.id, _t.id, n.id] AS path"
        ),
    }
    found: dict[str, str] = {}
    for label, statement in paths.items():
        ids = [row["id"] for row in rows if row.get("type") == label]
        if ids:
            found |= {
                str(r["id"]): "|".join(str(part) for part in r["path"])
                for r in run.read(statement, ids=ids)
            }
    if found:
        # Every row has the column, so that a table of the rows has it.
        for row in rows:
            row["focus"] = found.get(row.get("id"))


def _reading(start: str, kind: str, called: Any, end: str) -> str:
    """A relationship from ``start`` to ``end`` as a clause."""
    words_ = (
        str(called).strip() if kind == gs.RELATED_TO and called else RELATIONSHIPS[kind]
    )
    return f"{start} {words_} {end}"


#: How a table reaches a Term as the Terms page reads it, the preferred
#: first: it represents the Term, or a column of it has an attribute of the
#: Term, or refers to one.
_LINKS = (gs.REPRESENTS, gs.HAS_ATTRIBUTE, gs.SEMANTIC_FK)


@dataclass(frozen=True)
class _Link:
    """A table's link to a Term, ``how`` one of :data:`_LINKS`, through
    ``column`` for the last two."""

    term: Item
    table: Item
    how: str
    column: str | None

    def statement(self) -> str:
        if self.how == gs.REPRESENTS:
            return f"{self.table.name} represents {self.term.name}"
        if self.how == gs.SEMANTIC_FK:
            return (
                f"{self.table.name} has the column {self.column}, which refers to "
                f"{self.term.name}"
            )
        return (
            f"{self.table.name} has the column {self.column}, an attribute of "
            f"{self.term.name}"
        )


def _links(
    run: _Run, *, terms: Sequence[str] = (), tables: Sequence[str] = ()
) -> list[_Link]:
    """The links between tables and the Terms a member sees, as the Terms
    page's "Related" reads them (:data:`_LINKS`), of the Terms ``terms`` or
    of the tables ``tables`` (ids), each Term's and table's preferred link
    first."""
    if not terms and not tables:
        return []
    if terms:
        start = f"MATCH (t:{gs.TERM})\nWHERE t.id IN $ids AND {_term('t')}\n"
        represents = f"{start}MATCH (x:{gs.TABLE})-[:{gs.REPRESENTS}]->(t)\n"
        through = (
            f"{start}MATCH (a:{gs.COLUMN_ATTRIBUTE})-[:{gs.PROPERTY_OF}]->(t)\n"
            f"WHERE a.source = '{gs.SEMANTIC_SOURCE}'\n"
            f"MATCH (c:{gs.COLUMN})-[r:{gs.HAS_ATTRIBUTE}|{gs.SEMANTIC_FK}]->(a)\n"
            f"MATCH (x:{gs.TABLE})-[:{gs.CONTAINS}]->(c)\n"
        )
    else:
        start = f"MATCH (x:{gs.TABLE})\nWHERE x.id IN $ids\n"
        represents = (
            f"{start}MATCH (x)-[:{gs.REPRESENTS}]->(t:{gs.TERM})\nWHERE {_term('t')}\n"
        )
        through = (
            f"{start}MATCH (x)-[:{gs.CONTAINS}]->(c:{gs.COLUMN})"
            f"-[r:{gs.HAS_ATTRIBUTE}|{gs.SEMANTIC_FK}]->(a:{gs.COLUMN_ATTRIBUTE})\n"
            f"WHERE a.source = '{gs.SEMANTIC_SOURCE}'\n"
            f"MATCH (a)-[:{gs.PROPERTY_OF}]->(t:{gs.TERM})\nWHERE {_term('t')}\n"
        )
    ids = list(terms or tables)
    found = [
        *run.read(
            f"{represents}RETURN DISTINCT t.id AS term, t.name AS term_name,"
            f" x.id AS table, x.name AS table_name, '{gs.REPRESENTS}' AS how,"
            " null AS column",
            ids=ids,
        ),
        *run.read(
            f"{through}RETURN DISTINCT t.id AS term, t.name AS term_name,"
            " x.id AS table, x.name AS table_name, type(r) AS how, c.name AS column",
            ids=ids,
        ),
    ]
    links = [
        _Link(
            Item(str(r["term"]), gs.TERM, str(r["term_name"] or "")),
            Item(str(r["table"]), gs.TABLE, str(r["table_name"] or "")),
            str(r["how"]),
            r["column"],
        )
        for r in found
    ]
    links.sort(
        key=lambda link: (
            _LINKS.index(link.how),
            link.table.name.casefold(),
            str(link.column or "").casefold(),
            link.table.id,
            link.term.id,
        )
    )
    return links


def _linked_rows(item: Item, run: _Run) -> list[dict[str, Any]]:
    """What the Terms page relates ``item`` to that no relationship of its
    own does: a Term's tables through their columns and the Terms it shares
    a table with, a table's Terms through its columns; one row each, by its
    preferred link."""
    if item.type not in (gs.TERM, gs.TABLE):
        return []
    rows: dict[str, dict[str, Any]] = {}

    def add(other: Item, statement: str) -> None:
        rows.setdefault(
            other.id,
            {
                "name": other.name,
                "type": other.type,
                "depth": 1,
                "statement": statement,
                "via": None,
                "id": other.id,
            },
        )

    if item.type == gs.TABLE:
        for link in _links(run, tables=[item.id]):
            if link.how != gs.REPRESENTS:
                add(link.term, link.statement())
        return list(rows.values())
    own = _links(run, terms=[item.id])
    for link in own:
        if link.how != gs.REPRESENTS:
            add(link.table, link.statement())
    tables: dict[str, _Link] = {}
    for link in own:
        tables.setdefault(link.table.id, link)
    for link in _links(run, tables=list(tables)):
        if link.term.id != item.id:
            add(
                link.term,
                f"{item.name} and {link.term.name} share the table {link.table.name}",
            )
    return list(rows.values())


def _linked_path(
    start: Item, end: Item, run: _Run
) -> tuple[list[Item], list[str]] | None:
    """The path the Terms page relates ``start`` and ``end`` by, its nodes
    and its clauses: one step between a Term and a table that reaches it, two
    through a table two Terms share; ``None`` when it relates them by
    none."""
    types = {start.type, end.type}
    if types == {gs.TERM, gs.TABLE}:
        term, table = (start, end) if start.type == gs.TERM else (end, start)
        reaching = [
            link for link in _links(run, terms=[term.id]) if link.table.id == table.id
        ]
        return ([start, end], [reaching[0].statement()]) if reaching else None
    if types != {gs.TERM} or start.id == end.id:
        return None
    first: dict[str, _Link] = {}
    last: dict[str, _Link] = {}
    for link in _links(run, terms=[start.id, end.id]):
        (first if link.term.id == start.id else last).setdefault(link.table.id, link)
    shared = sorted(
        set(first) & set(last),
        key=lambda table: (
            _LINKS.index(first[table].how) + _LINKS.index(last[table].how),
            first[table].table.name.casefold(),
            table,
        ),
    )
    if not shared:
        return None
    a, b = first[shared[0]], last[shared[0]]
    return [start, a.table, end], [a.statement(), b.statement()]


def _neighbours(asked: Asked, resolved: Mapping[str, Resolution], run: _Run) -> Answer:
    item = resolved["name"].item
    assert item is not None
    kind = "AND type(r) = $relationship " if asked.relationship else ""
    near = run.read(
        f"MATCH (a:{item.type} {{id: $id}})-[r]-(m)\n"
        f"WHERE {_related('r')} {kind}AND {_seen('m')}\n"
        f"WITH DISTINCT m, r, startNode(r) = a AS outgoing\n"
        f"RETURN m.id AS id, labels(m)[0] AS type, {_any_name('m')} AS name,\n"
        "  type(r) AS relationship, r.name AS called, outgoing\n"
        "ORDER BY toLower(name), id, relationship\nLIMIT $limit",
        id=item.id,
        relationship=asked.relationship,
        limit=ROW_CAP + 1,
    )
    rows = [
        {
            "name": r["name"],
            "type": r["type"],
            "depth": 1,
            "statement": (
                _reading(item.name, r["relationship"], r["called"], r["name"])
                if r["outgoing"]
                else _reading(r["name"], r["relationship"], r["called"], item.name)
            ),
            "via": None,
            "id": r["id"],
        }
        for r in near
    ]
    if not asked.relationship:
        named = {row["id"] for row in rows}
        rows += [row for row in _linked_rows(item, run) if row["id"] not in named]
        rows.sort(key=lambda row: (str(row["name"]).casefold(), row["id"]))
    if asked.depth == 2 and len(rows) <= ROW_CAP:
        kind2 = (
            "AND type(r1) = $relationship AND type(r2) = $relationship "
            if asked.relationship
            else ""
        )
        far = run.read(
            f"MATCH (a:{item.type} {{id: $id}})-[r1]-(x)-[r2]-(m)\n"
            f"WHERE m <> a AND {_related('r1')} AND {_related('r2')} {kind2}"
            f"AND {_not_hub('x')} AND {_seen('x')} AND {_seen('m')}\n"
            f"  AND NOT EXISTS {{ MATCH (a)-[r]-(m) WHERE {_related('r')} {kind}}}\n"
            f"WITH DISTINCT m, x, r2, startNode(r2) = x AS outgoing\n"
            f"RETURN m.id AS id, labels(m)[0] AS type, {_any_name('m')} AS name,\n"
            f"  {_any_name('x')} AS via, type(r2) AS relationship, r2.name AS called,\n"
            "  outgoing\n"
            "ORDER BY toLower(name), id, toLower(via), relationship\nLIMIT $limit",
            id=item.id,
            relationship=asked.relationship,
            limit=ROW_CAP + 1 - len(rows),
        )
        near_ids = {row["id"] for row in rows}
        rows += [
            {
                "name": r["name"],
                "type": r["type"],
                "depth": 2,
                "statement": (
                    _reading(r["via"], r["relationship"], r["called"], r["name"])
                    if r["outgoing"]
                    else _reading(r["name"], r["relationship"], r["called"], r["via"])
                ),
                "via": r["via"],
                "id": r["id"],
            }
            for r in far
            if r["id"] not in near_ids
        ]
    cut = len(rows) > ROW_CAP
    rows = rows[:ROW_CAP]
    _with_catalog_paths(rows, run)
    if asked.depth == 1:
        for row in rows:
            row.pop("via")
            row.pop("depth")
    by = f" by {asked.relationship}" if asked.relationship else ""
    away = "1 step away" if asked.depth == 1 else f"within {asked.depth} steps"
    count = len({row["id"] for row in rows})
    if not rows:
        text = f"Nothing is related to {item.said()}{by}, {away}."
    else:
        at_least = "at least " if cut else ""
        text = (
            f"{item.said()[0].upper()}{item.said()[1:]} is related to "
            f"{at_least}{plural(count, 'item')}{by}, {away}"
        )
        if cut:
            text += f"; the list is cut at the first {ROW_CAP:,} rows"
        text += ":"
    columns = list(rows[0]) if rows else ["name", "type", "statement", "id"]
    return Answer(asked, text, columns, rows, cut)


def _process(asked: Asked, resolved: Mapping[str, Resolution], run: _Run) -> Answer:
    item = resolved["name"].item
    assert item is not None
    roles = (
        f"[(_r:{gs.ROLE})-[_x:{gs.PERFORMS}]->(s) WHERE {_reviewed('_r')}"
        f" AND {_related('_x')} | _r.name]"
    )
    systems = (
        f"[(s)-[_x:{gs.USES}]->(_y:{gs.SYSTEM}) WHERE {_reviewed('_y')}"
        f" AND {_related('_x')} | _y.name]"
    )
    of_steps = (
        f"MATCH (p:{gs.PROCESS} {{id: $id}})-[:{gs.HAS_STEP}]->(s:{gs.PROCESS_STEP})\n"
        f"WHERE {_reviewed('s')}\n"
    )
    steps = run.read(
        f"{of_steps}RETURN s.id AS id, s.position AS position, s.text AS name,\n"
        f"  {roles} AS roles, {systems} AS systems\n"
        "ORDER BY position, id\nLIMIT $limit",
        id=item.id,
        limit=ROW_CAP + 1,
    )
    of_rules = (
        f"MATCH (p:{gs.PROCESS} {{id: $id}})\n"
        f"WITH [_i IN {_documents_of('p')} WHERE NOT _i IN $hidden] AS stating\n"
        f"MATCH (b:{gs.BUSINESS_RULE})\n"
        f"WHERE {_reviewed('b')} AND any(_i IN {_documents_of('b')} WHERE _i IN stating)\n"
    )
    rules = run.read(
        f"{of_rules}RETURN b.id AS id, b.text AS name\n"
        "ORDER BY toLower(name), id\nLIMIT $limit",
        id=item.id,
        limit=ROW_CAP + 1,
    )
    step_count = _total(run, of_steps, "s", steps, id=item.id)
    rule_count = _total(run, of_rules, "b", rules, id=item.id)
    rows = [
        {
            "position": r["position"],
            "name": r["name"],
            "type": gs.PROCESS_STEP,
            "roles": ", ".join(sorted(set(r["roles"] or []))),
            "systems": ", ".join(sorted(set(r["systems"] or []))),
            "id": r["id"],
        }
        for r in steps
    ] + [
        {
            "position": None,
            "name": r["name"],
            "type": gs.BUSINESS_RULE,
            "roles": "",
            "systems": "",
            "id": r["id"],
        }
        for r in rules
    ]
    cut = len(rows) > ROW_CAP
    rows = rows[:ROW_CAP]
    text = f'The process "{item.name}" has {plural(step_count, "step")}'
    if rule_count:
        # The extraction ties a rule to no process or step, only to what it
        # is about (ABOUT), so the rules are those of the same documents.
        stated = "is" if rule_count == 1 else "are"
        text += (
            f"; {plural(rule_count, 'business rule')} {stated} stated in the same "
            "documents"
        )
    text += ":" if rows else "."
    if cut:
        text = text[:-1] + f"; the list is cut at {ROW_CAP:,} rows:"
    columns = ["position", "name", "type", "roles", "systems", "id"]
    return Answer(asked, text, columns, rows, cut, step_count + rule_count)


def _total(
    run: _Run, matched: str, name: str, found: Sequence[Any], **parameters: Any
) -> int:
    """How many rows ``matched``, a ``MATCH`` and ``WHERE`` binding
    ``name``, gives: ``found``, its rows read with a limit one past
    :data:`ROW_CAP`, when it holds no more than the cap, and else a count."""
    if len(found) <= ROW_CAP:
        return len(found)
    [row] = run.read(f"{matched}RETURN count({name}) AS count", **parameters)
    return int(row["count"])


def _path(asked: Asked, resolved: Mapping[str, Resolution], run: _Run) -> Answer:
    start, end = resolved["name"].item, resolved["to"].item
    assert start is not None and end is not None
    if start.id == end.id:
        text = f"{start.said()[0].upper()}{start.said()[1:]} is the item the path ends at too."
        return Answer(asked, text, ["position", "name", "type", "id"], [])
    linked = _linked_path(start, end, run)
    if linked is not None:
        return _path_answer(asked, start, end, *linked, run)
    found = run.read(
        f"MATCH (a:{start.type} {{id: $start}}), (b:{end.type} {{id: $end}})\n"
        f"MATCH p = shortestPath((a)-[*..{MAX_PATH}]-(b))\n"
        f"WHERE all(r IN relationships(p) WHERE {_related('r')})"
        f" AND all(x IN nodes(p) WHERE {_seen('x')}"
        f" AND (x = a OR x = b OR {_not_hub('x')}))\n"
        f"RETURN [x IN nodes(p) | [x.id, labels(x)[0], {_any_name('x')}]] AS nodes,\n"
        "  [r IN relationships(p) | [type(r), startNode(r).id, r.name]] AS steps\n"
        "LIMIT 1",
        start=start.id,
        end=end.id,
    )
    if not found:
        text = f"No path of at most {MAX_PATH} steps joins {start.said()} and {end.said()}."
        return Answer(asked, text, ["position", "name", "type", "id"], [])
    nodes = [
        Item(str(i), str(label), str(name or ""))
        for i, label, name in found[0]["nodes"]
    ]
    clauses = []
    for (kind, first, called), here, there in zip(found[0]["steps"], nodes, nodes[1:]):
        if str(first) == here.id:
            clauses.append(_reading(here.name, kind, called, there.name))
        else:
            clauses.append(_reading(there.name, kind, called, here.name))
    return _path_answer(asked, start, end, nodes, clauses, run)


def _path_answer(
    asked: Asked,
    start: Item,
    end: Item,
    nodes: Sequence[Item],
    clauses: Sequence[str],
    run: _Run,
) -> Answer:
    rows = [
        {
            "position": number,
            "name": node.name,
            "type": node.type,
            "statement": clauses[number - 1] if number <= len(clauses) else "",
            "id": node.id,
        }
        for number, node in enumerate(nodes, start=1)
    ]
    _with_catalog_paths(rows, run)
    text = (
        f'A path of {plural(len(clauses), "step")} joins "{start.name}" and '
        f'"{end.name}": ' + "; ".join(clauses) + "."
    )
    return Answer(asked, text, list(rows[0]), rows)


_QUERY_RUNNERS: dict[str, Callable[[Asked, Mapping[str, Resolution], _Run], Answer]] = {
    COUNT: _count,
    LIST: _page,
    GAPS: _page,
    NEIGHBOURS: _neighbours,
    PROCESS: _process,
    PATH: _path,
}


def prompt_text(record: Mapping[str, Any]) -> str:
    """A graph answer's record as the plan's prompt shows an earlier turn's
    query: the query and its parameters, as compact JSON."""
    return json.dumps(
        {"query": record.get("query"), **(record.get("parameters") or {})},
        ensure_ascii=False,
        default=str,
    )


__all__ = [
    "Answer",
    "Asked",
    "GraphQueries",
    "NEXT_PAGE",
    "QUERIES",
    "RELATIONSHIPS",
    "TYPES",
    "TimedOut",
    "check",
    "prompt_text",
    "type_of",
]
