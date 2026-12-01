# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""One question answered through the system's semantic project, as chat
events (plan D42; the steps are in the package's docstring).

Events, as the chat worker streams them: ``step`` (``start`` and ``end`` per
node, the end with a ``thought``), ``sql`` once the gateway planned the
query, then ``result`` with the ``answer``, or ``error``. An answer carries
``response``, ``sql_code`` (the SQL the gateway planned, which is what
Trino ran), ``sql_columns``, ``sql_response_from_db`` (the rows, as one JSON
text in a list, the form the chart step and the UI read), ``semantic_query``
(:meth:`SemanticChat.record`) and, for a drafted metric, ``draft`` and
``state`` ``pending_confirmation``.
"""

from __future__ import annotations

import datetime
import json
import logging
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field, replace
from typing import Any

import yaml

from langchain_core.messages import BaseMessage

from auto_ontology.hopsworks.semantic_bridge import semantic_name
from auto_ontology.hopsworks.semantic_mirror import personal_entities
from auto_ontology.hopsworks.semantic_project import (
    Execution,
    Project,
    QueryRequest,
)
from auto_ontology.retrieval.semantic_chat import drafts, plan
from auto_ontology.retrieval.semantic_chat.gateway import ServedNames
from auto_ontology.retrieval.semantic_chat.retrieve import Retrieved, Retriever
from auto_ontology.store.context import GraphContextError

logger = logging.getLogger(__name__)

RETRIEVE = "semantic_retrieve"
PLAN = "semantic_plan"
QUERY = "semantic_query"
#: Labels of the steps, for the UI.
NODE_LABELS = {
    RETRIEVE: "Finding metrics and dimensions",
    PLAN: "Writing the semantic query",
    QUERY: "Running the semantic query",
}
#: Repairs of a refused reply, at most (plan D42 step 6, D43 step 1).
REPAIRS = 3
#: Rows an answer keeps, at most (plan D50).
MAX_ROWS = 1000
#: Rows the answer's text is written from, at most.
TEXT_ROWS = 30
PENDING = "pending_confirmation"

#: ``prompt -> text``: the model that writes an answer's text.
Write = Callable[[str], str]


@dataclass
class Question:
    """One question as the chat worker hands it over: the asked text, the
    standalone one the follow-up rewrite made of it, the entity phase's
    anchors (``tbl``, ``col``, ``stored_value``, ``phrase``), the custom
    prompts and acronyms as one section, and who asked in which
    conversation, which a drafted metric records."""

    question: str
    processing_question: str = ""
    evidence: str = ""
    anchors: Sequence[Mapping[str, Any]] = ()
    instructions: str = ""
    asker: str | None = None
    conversation_id: str | None = None

    @property
    def text(self) -> str:
        return (self.processing_question or self.question).strip()


def _step(node: str, phase: str, thought: str | None = None) -> dict[str, Any]:
    return {"type": "step", "phase": phase, "node": node, "thought": thought}


def _today() -> str:
    return datetime.date.today().isoformat()


def _default_ask(
    messages: list[BaseMessage], schema: type[plan.SemanticPlan]
) -> plan.SemanticPlan | None:
    from auto_ontology.utils.llm_invoke import (
        get_llm_client,
        invoke_with_structured_output,
    )

    return invoke_with_structured_output(get_llm_client(), messages, schema)


def _default_write(prompt: str) -> str:
    from auto_ontology.utils.llm_invoke import (
        get_non_reasoning_llm_client,
        safe_invoke_text,
    )

    return safe_invoke_text(get_non_reasoning_llm_client(max_tokens=1024), prompt)


def _default_lease() -> AbstractContextManager[Any]:
    from auto_ontology.store import lease

    return lease.held(drafts.LEASE, wait_seconds=drafts.VALIDATE_WAIT_SECONDS)


def _default_personal() -> set[str]:
    from auto_ontology.dal.metrics import fetch_personal_group_bys

    return fetch_personal_group_bys()


def _default_tagged() -> set[tuple[int, str]]:
    from auto_ontology.dal.metrics import fetch_pii_feature_columns

    return fetch_pii_feature_columns()


def _default_dimensions(
    columns: Sequence[tuple[str | None, str, str]],
) -> dict[tuple[str | None, str, str], str]:
    from auto_ontology.dal.metrics import fetch_column_dimensions

    return fetch_column_dimensions(columns)


def _default_store(**draft: Any) -> dict[str, Any]:
    from auto_ontology.dal.metric_drafts import insert_draft

    return insert_draft(**draft)


def _default_drafted() -> set[str]:
    from auto_ontology.dal.metric_drafts import drafted_names

    return drafted_names()


def _anchor_column(anchor: Mapping[str, Any]) -> tuple[str | None, str, str]:
    schema, _, table = str(anchor.get("tbl") or "").rpartition(".")
    return (schema or None, table, str(anchor.get("col") or ""))


class _Stop(Exception):
    """Ends a question with an error event."""


@dataclass
class _Turn:
    """What one question has gathered by the time it is planned."""

    project: Project
    build: int
    offer: plan.Offer
    listed: set[str]
    retrieved: Retrieved


@dataclass
class SemanticChat:
    """The chat of one system. Every collaborator is replaceable for a test:
    ``open_project`` gives the semantic project of ``ontology.yaml`` as the
    app's login (``None`` before it exists), ``ask`` is the strong model's
    structured call, ``write`` the model that words an answer (``None``
    words it plainly), and the rest read the graph and RonDB."""

    open_project: Callable[[], Project | None]
    ask: plan.Ask = _default_ask
    write: Write | None = _default_write
    retriever: Retriever = field(default_factory=Retriever)
    names: ServedNames = field(default_factory=ServedNames)
    clock: drafts.Clock = field(default_factory=drafts.Clock)
    today: Callable[[], str] = _today
    personal: Callable[[], set[str]] = _default_personal
    tagged: Callable[[], set[tuple[int, str]]] = _default_tagged
    dimensions_of: Callable[
        [Sequence[tuple[str | None, str, str]]],
        dict[tuple[str | None, str, str], str],
    ] = _default_dimensions
    store_draft: Callable[..., dict[str, Any]] = _default_store
    drafted: Callable[[], set[str]] = _default_drafted
    draft_turn: Callable[[], AbstractContextManager[Any]] = _default_lease
    _project: Project | None = field(default=None, init=False, repr=False)

    # -- the question -------------------------------------------------------

    def stream(self, question: Question) -> Iterator[dict[str, Any]]:
        """The events of one question, as the module says. Never raises for
        a failure of the semantic layer or the model: it ends in an
        ``error`` event. A graph that is not bound raises."""
        try:
            yield _step(RETRIEVE, "start")
            turn = self._gather(question)
            yield _step(
                RETRIEVE,
                "end",
                f"{len(turn.offer.metrics)} candidate metrics and "
                f"{len(turn.offer.listing)} group-bys for listings from build "
                f"{turn.build} of {turn.project.name}",
            )
            yield _step(PLAN, "start")
            yield from self._answer(question, turn)
        except GraphContextError:
            raise
        except _Stop as stop:
            yield {"type": "error", "message": str(stop)}
        except Exception as error:
            logger.exception("The semantic chat failed")
            yield {
                "type": "error",
                "message": f"The question could not be answered: {error}",
                "error_type": type(error).__name__,
            }

    def project(self) -> Project:
        if self._project is None:
            self._project = self.open_project()
        if self._project is None:
            raise _Stop(
                "The system has no semantic project yet: run the compile job, which "
                "publishes it."
            )
        return self._project

    def _gather(self, question: Question) -> _Turn:
        project = self.project()
        try:
            build = project.serving_build()
        except Exception as error:
            self._project = None
            raise _Stop(f"The semantic layer does not answer: {error}") from error
        if build is None:
            raise _Stop(
                "The semantic project serves no build yet: run the compile job, or "
                "promote a valid build in Hopsworks."
            )
        metrics = self.names.metrics(project, build)
        anchors = self._anchors(question.anchors)
        retrieved = self.retriever.retrieve(
            question.text, metrics, [anchor.group_by for anchor in anchors]
        )
        by_name = {metric.name: metric for metric in metrics}
        shown = [by_name[name] for name in retrieved.metrics]
        group_bys = {
            metric.name: self.names.group_bys(project, build, metric.name)
            for metric in shown
        }
        union = self.names.group_bys(project, build, None)
        personal = self._personal(project, build, union)
        wanted = set(retrieved.dimensions)
        listing = [g for g in union if g.name in wanted] or union
        offer = plan.Offer(
            question=question.text,
            metrics=shown,
            group_bys=group_bys,
            listing=listing,
            anchors=anchors,
            tables=retrieved.tables,
            terms=retrieved.terms,
            saved=retrieved.saved,
            personal=personal,
            today=self.today(),
            instructions=question.instructions,
            evidence=question.evidence,
        )
        return _Turn(project, build, offer, set(by_name), retrieved)

    def _personal(
        self, project: Project, build: int, union: Sequence[Any]
    ) -> plan.Personal:
        """What the question may not group or filter by: the group-bys the
        graph records over PII columns, and the entities over keys tagged
        PII now, read from the build's artifact. When the artifact cannot be
        read, every entity is withheld rather than none."""
        try:
            entities = personal_entities(
                self.names.entities(project, build), self.tagged()
            )
        except GraphContextError:
            raise
        except Exception:
            logger.warning(
                "Cannot tell the entities over personal data; withholding every entity",
                exc_info=True,
            )
            entities = {g.name.rpartition("__")[2] for g in union if g.type == "ENTITY"}
        return plan.Personal(frozenset(self.personal()), frozenset(entities))

    def _anchors(self, anchors: Sequence[Mapping[str, Any]]) -> list[plan.Anchor]:
        """Each anchor whose column the served build groups by, as that
        group-by and the stored value (plan D42 step 2)."""
        if not anchors:
            return []
        found = self.dimensions_of([_anchor_column(a) for a in anchors])
        made = []
        for anchor in anchors:
            column = _anchor_column(anchor)
            group_by = found.get(column) or found.get((None, column[1], column[2]))
            if group_by is not None:
                made.append(
                    plan.Anchor(
                        str(anchor.get("phrase") or ""),
                        group_by,
                        str(anchor.get("stored_value") or ""),
                    )
                )
        return list(dict.fromkeys(made))

    # -- the model's answer --------------------------------------------------

    def _answer(self, question: Question, turn: _Turn) -> Iterator[dict[str, Any]]:
        asked = plan.messages(turn.offer)
        reason = None
        reply = None
        # Why the last drafted metric was refused: a repair that then gives
        # neither a query nor a draft ends the question with it.
        refused_draft: str | None = None
        for attempt in range(REPAIRS + 1):
            reply = self.ask(asked, plan.SemanticPlan)
            if reply is None:
                raise _Stop("The model gave no answer to the question.")
            if reply.kind not in plan.KINDS:
                reason = f"{reply.kind!r} is not one of {', '.join(plan.KINDS)}"
            elif refused_draft is not None and _gives_up(reply):
                break
            elif reply.kind == plan.INFORMATION:
                yield _step(PLAN, "end", "answered from the ontology")
                yield self._result(turn, reply, response=reply.answer or "")
                return
            elif reply.kind == plan.NO_DIMENSION:
                yield _step(PLAN, "end", "no dimension or join answers it")
                missing = (reply.missing or "a dimension or join").rstrip(" .")
                yield self._result(
                    turn,
                    reply,
                    response=(
                        "No dimension or join of the semantic project answers this, "
                        f"and a drafted metric cannot add one: {missing}. Compile or "
                        "a person in Hopsworks has to add it."
                    ),
                )
                return
            elif reply.kind == plan.NO_METRIC:
                if reply.draft is None:
                    yield _step(PLAN, "end", "no metric fits")
                    yield self._result(
                        turn,
                        reply,
                        response=(
                            "No metric of the semantic project measures this, and "
                            "none could be drafted from the semantic models shown."
                        ),
                    )
                    return
                outcome = self._draft(question, turn, reply, reply.draft)
                if isinstance(outcome, dict):
                    yield _step(PLAN, "end", "no metric fits: a metric is drafted")
                    yield outcome
                    return
                refused_draft = outcome
                reason = _draft_refused(outcome)
            else:
                request = plan.request_of(reply)
                if request.apply_group_by is False and request.limit is None:
                    # Every row of a table: the answer keeps MAX_ROWS, and
                    # one more tells it that it was cut.
                    request = replace(request, limit=MAX_ROWS + 1)
                reason = self._refused(turn, request)
                if reason is None:
                    try:
                        planned = turn.project.plan(request)
                    except Exception as error:
                        reason = str(error) or type(error).__name__
                    else:
                        yield _step(PLAN, "end", reply.explanation or None)
                        yield from self._run(question, turn, reply, request, planned)
                        return
            if attempt < REPAIRS:
                logger.info("Semantic chat repair %d: %s", attempt + 1, reason)
                asked = plan.repair(asked, reply, reason or "")
        unqueried = (
            "I could not write a query the semantic layer accepts for this question: "
            f"{reason}"
        )
        if refused_draft is None:
            yield _step(PLAN, "end", f"refused after {REPAIRS} repairs: {reason}")
            response = unqueried
        else:
            yield _step(PLAN, "end", _draft_refused(refused_draft))
            response = (
                "No metric could be drafted for this question: "
                f"{refused_draft.rstrip(' .')}."
            )
            if reason != _draft_refused(refused_draft):
                response = f"{unqueried.rstrip(' .')}. {response}"
        yield self._result(turn, reply, kind="refused", response=response)

    def _refused(self, turn: _Turn, request: QueryRequest) -> str | None:
        group_bys = dict(turn.offer.group_bys)
        for metric in request.metrics:
            if metric not in group_bys and metric in turn.listed:
                group_bys[metric] = self.names.group_bys(
                    turn.project, turn.build, metric
                )
        listing = self.names.group_bys(turn.project, turn.build, None)
        return plan.refused_names(request, group_bys, listing, turn.offer.personal)

    # -- a query ------------------------------------------------------------

    def _run(
        self,
        question: Question,
        turn: _Turn,
        reply: plan.SemanticPlan,
        request: QueryRequest,
        planned: str,
    ) -> Iterator[dict[str, Any]]:
        record = self.record(turn.project, turn.build, reply.kind, request, planned)
        record["explanation"] = reply.explanation or None
        yield {"type": "sql", "node": QUERY, "sql": planned, "semantic_query": record}
        yield _step(QUERY, "start")
        try:
            execution = turn.project.execute(request)
        except Exception as error:
            raise _Stop(
                f"The semantic layer could not run the query: {error}"
            ) from error
        answer = self.answer_of(question.text, request, execution, record)
        yield _step(
            QUERY, "end", f"{len(execution.rows)} rows from build {execution.build_id}"
        )
        yield {"type": "result", "answer": answer, "sql_runs": []}

    def record(
        self,
        project: Project,
        build: int | None,
        kind: str,
        request: QueryRequest | None,
        planned: str | None,
    ) -> dict[str, Any]:
        """The ``semantic_query`` of an answer: the request, the project and
        build, and once it ran what the gateway said about the run."""
        return {
            "kind": kind,
            "project": project.name,
            "build": build,
            "saved_query": None,
            "request": request.record() if request is not None else None,
            "sql": planned,
            "truncated": None,
            "cache": None,
            "served_from": None,
            "stale": None,
            "rows": None,
            "cut": None,
            "missing": None,
            "explanation": None,
            "draft": None,
        }

    def answer_of(
        self,
        question: str | None,
        request: QueryRequest,
        execution: Execution,
        record: dict[str, Any],
    ) -> dict[str, Any]:
        """The answer to ``question`` from ``execution``, its record filled
        with what the gateway said; without a question its text is plain."""
        rows = execution.rows[:MAX_ROWS]
        record = {
            **record,
            "build": execution.build_id
            if execution.build_id is not None
            else record["build"],
            "sql": execution.sql or record["sql"],
            "truncated": execution.truncated,
            "cache": execution.cache,
            "served_from": execution.served_from,
            "stale": execution.stale,
            "rows": len(execution.rows),
            "cut": len(execution.rows) > MAX_ROWS,
        }
        return {
            "response": (
                self._words(question, request, rows, record)
                if question
                else _plain(rows, record)
            ),
            "sql_code": record["sql"] or "",
            "sql_columns": execution.columns or list(request.columns()),
            "sql_response_from_db": [json.dumps(rows, default=str)],
            "semantic_query": record,
        }

    def _words(
        self,
        question: str,
        request: QueryRequest,
        rows: list[dict[str, Any]],
        record: Mapping[str, Any],
    ) -> str:
        plain = _plain(rows, record)
        if self.write is None:
            return plain
        prompt = (
            "Answer the question in at most three sentences from the result of a "
            "query of the semantic layer, in the question's own words: say what a "
            "value counts or measures, never a column or metric name such as "
            "total_amount. Name the values the result holds and nothing it "
            "does not hold, with no unit or currency that neither the question "
            "nor the result names.\n\n"
            f"Question: {question}\n"
            f"Query: {json.dumps(request.record(), default=str)}\n"
            f"Rows ({len(rows)} of {record['rows']}, the first {TEXT_ROWS} shown): "
            f"{json.dumps(rows[:TEXT_ROWS], default=str)[:6000]}"
        )
        try:
            return self.write(prompt).strip() or plain
        except Exception:
            logger.warning("Could not word the answer", exc_info=True)
            return plain

    def _result(
        self,
        turn: _Turn,
        reply: plan.SemanticPlan,
        *,
        response: str,
        kind: str | None = None,
    ) -> dict[str, Any]:
        record = self.record(turn.project, turn.build, kind or reply.kind, None, None)
        record["missing"] = reply.missing if reply.kind == plan.NO_DIMENSION else None
        record["explanation"] = reply.explanation or None
        return {
            "type": "result",
            "answer": {
                "response": response,
                "sql_code": "",
                "sql_columns": [],
                "sql_response_from_db": None,
                "semantic_query": record,
            },
            "sql_runs": [],
        }

    # -- a drafted metric ----------------------------------------------------

    def _draft(
        self,
        question: Question,
        turn: _Turn,
        reply: plan.SemanticPlan,
        draft: plan.DraftMetric,
    ) -> dict[str, Any] | str:
        """The result event that offers ``draft``, the draft of ``reply``, or
        why it is refused, worded to end a sentence to the asker: of personal
        data it names the column, never a value."""
        if question.asker is None:
            return "a metric is drafted only for a signed-in member"
        request = plan.request_of(reply)
        waiting = self.drafted()
        if draft.name in waiting:
            # Another asker's draft waits under this name; this one is offered
            # under the next free one, and its query follows.
            renamed = semantic_name(draft.name, turn.listed | waiting)
            request = replace(
                request,
                metrics=tuple(
                    renamed if m == draft.name else m for m in request.metrics
                ),
                order_by=tuple(
                    o.replace(draft.name, renamed) if o.lstrip("-") == draft.name else o
                    for o in request.order_by
                ),
            )
            draft = draft.model_copy(update={"name": renamed})
        try:
            computed = self.names.computed(turn.project, turn.build)
        except Exception:
            logger.warning("Cannot read what the served metrics compute", exc_info=True)
            computed = {}
        refused = drafts.refusal(
            draft,
            tables=turn.retrieved.tables,
            metrics=turn.listed,
            personal=turn.offer.personal,
            computed=computed,
        )
        if refused is not None:
            return refused
        from auto_ontology.store.errors import LeaseHeldError

        text = drafts.render(draft)
        try:
            with self.draft_turn():
                checked = drafts.validate(turn.project, draft.name, text, self.clock)
        except LeaseHeldError:
            return "another drafted metric is being checked or added; ask again in a moment"
        except GraphContextError:
            raise
        except Exception as error:
            logger.warning("The draft could not be validated", exc_info=True)
            return f"the semantic layer could not check it: {error}"
        refused = drafts.layer_refusal(checked, draft.name)
        if refused is not None:
            return f"the semantic layer refuses it: {refused}"
        stored = self.store_draft(
            asker=question.asker,
            conversation_id=question.conversation_id,
            name=draft.name,
            definition=text,
            definition_hash=drafts.digest(text),
            words=drafts.words(draft),
            question=question.text,
            query=request.record(),
        )
        record = self.record(turn.project, turn.build, "draft", request, None)
        record["explanation"] = reply.explanation or None
        # The stored turn keeps the draft with its query, so a conversation
        # read back later can show it and ask where its confirmation stands.
        record["draft"] = draft_view(stored)
        return {
            "type": "result",
            "answer": {
                "response": (
                    "No metric of the semantic project measures this. I drafted one: "
                    f"{stored['words']} Confirm it to add it to the semantic layer, "
                    "and the question is answered with it."
                ),
                "sql_code": "",
                "sql_columns": [],
                "sql_response_from_db": None,
                "semantic_query": record,
                "draft": record["draft"],
                "state": PENDING,
            },
            "sql_runs": [],
        }

    # -- a confirmed draft's question ----------------------------------------

    def run_record(
        self, project: Project, request_record: Mapping[str, Any]
    ) -> dict[str, Any]:
        """The answer to a stored request on the build ``project`` serves:
        what a confirmed draft answers with. Raises what the client raises."""
        request = QueryRequest.from_record(request_record)
        planned = project.plan(request)
        build = project.serving_build()
        record = self.record(project, build, plan.METRIC_QUERY, request, planned)
        return self.answer_of(None, request, project.execute(request), record)


def _gives_up(reply: plan.SemanticPlan) -> bool:
    """Whether ``reply`` answers with neither a query nor a draft."""
    return reply.kind in (plan.INFORMATION, plan.NO_DIMENSION) or (
        reply.kind == plan.NO_METRIC and reply.draft is None
    )


def _draft_refused(why: str) -> str:
    """The repair's reason for a draft refused because ``why``."""
    return f"the drafted metric is refused: {why}"


def draft_view(row: Mapping[str, Any]) -> dict[str, Any]:
    """What the asker is shown of a stored draft."""
    return {
        "id": row["id"],
        "name": row["name"],
        "label": _label(row["definition"]) or row["name"],
        "hash": row["definition_hash"],
        "words": row["words"],
        "definition": row["definition"],
        "state": row["state"],
        "message": row.get("message"),
        "build_id": row.get("build_id"),
    }


def _label(definition: str) -> str | None:
    try:
        found = yaml.safe_load(definition) or {}
    except yaml.YAMLError:
        return None
    metrics = found.get("metrics") if isinstance(found, dict) else None
    return (metrics[0] or {}).get("label") if metrics else None


def _plain(rows: Sequence[Mapping[str, Any]], record: Mapping[str, Any]) -> str:
    """An answer's text without a model."""
    if not rows:
        return "The query returned no rows."
    if len(rows) == 1 and len(rows[0]) == 1:
        [(column, value)] = rows[0].items()
        return f"{column}: {value}."
    shown = f"{len(rows)} rows"
    if record.get("cut"):
        shown = f"the first {len(rows)} of {record['rows']} rows"
    return f"Here is the result, {shown}."


def configured() -> SemanticChat:
    """The chat of the system ``ontology.yaml`` names, as the process's
    Hopsworks login; nothing is opened until a question needs it."""
    from auto_ontology.hopsworks.semantic_publish import system_project

    return SemanticChat(open_project=system_project)


__all__ = [
    "MAX_ROWS",
    "NODE_LABELS",
    "Question",
    "SemanticChat",
    "configured",
    "draft_view",
]
