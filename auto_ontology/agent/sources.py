# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""What a turn of the agent drew on, and what its answer says of that.

:class:`Sources` is filled from the turn's tool calls, never from what the
model says it used. :meth:`Sources.label` names them, and says so when the
turn used none and the answer is the model's general knowledge.
:meth:`Sources.worked_out` lists the figures of the answer that no tool gave.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

#: Where the agent sees the files of the served generation.
CONTEXT = "/context/"
VIEWS = "/views/"

GENERAL = "From the model's general knowledge, not from your data or documents."
#: The same of a turn with policies in its prompt, which the model may have
#: answered from without any tool.
POLICY_OR_GENERAL = (
    "From the organisation's policies or the model's general knowledge, not from "
    "your data or documents."
)


def is_general(label: str) -> bool:
    """Whether ``label`` is one of an answer no tool gave anything to."""
    return label in (GENERAL, POLICY_OR_GENERAL)


#: The kinds of a planner's answer (``retrieval/semantic_chat/plan.py``) that
#: read rows of the data, and those that read the ontology.
_DATA_KINDS = frozenset({"metric_query", "listing", "redraw", "about_result"})
_ONTOLOGY_KINDS = frozenset({"graph", "information"})

_QUERIES = frozenset({"query_metrics", "query_saved_query"})
_DEFINITIONS = frozenset(
    {
        "cypher",
        "search_ontology",
        "list_metrics",
        "get_dimensions",
        "get_entities",
        "get_dimension_values",
        "list_saved_queries",
        "get_metrics_compiled_sql",
    }
)
_FILES = frozenset({"read_file", "grep", "glob", "ls"})
_CHANGES = frozenset({"change_ontology", "write_context", "delete_context"})

_WORKED_OUT = "Worked out by the model, not read from a source: "
_CHANGED = "Changed in the ontology"
#: What :func:`~auto_ontology.agent.app.think` writes after an answer: the
#: lines of :meth:`Sources.signature`, then links to kept answers.
_SIGNATURE = re.compile(
    rf"(?:\n\n|^)\*From [^\n]*\.\*(?:\n\n\*{re.escape(_CHANGED)}[^\n]*\*)?"
    rf"(?:\n\n\*{re.escape(_WORKED_OUT)}[^\n]*\*)?"
    r"(?:\n\n\[[^\]\n]*\]\([^()\s]*#/chat\?focus=[^()\s]*\))*\s*$"
)

_MARK = re.compile(r"\[(\d+)\]")
_MARKS = re.compile(r" ?(?:\[\d+\])+")
#: The end of a text that may go on as citation marks.
_OPEN_MARKS = re.compile(r" ?(?:\[\d+\])*(?:\[\d*)?$")
#: Counts up to here are how people write ("two reasons", "step 3").
_SMALL = 10


def unsigned(text: str) -> str:
    """An earlier answer of the agent without what was written after it, which
    the model would otherwise write too."""
    return _SIGNATURE.sub("", text)


def _names(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, Iterable) and not isinstance(value, Mapping):
        return [str(item) for item in value]
    return []


class Cited:
    """The model's text as it is written, without the citation marks that
    cite nothing: a model writes ``[1]`` after a fact no document gave it.
    Code and an index such as ``rows[0]`` are left as they are."""

    def __init__(self, sources: Sources) -> None:
        self._sources = sources
        self._held = ""
        self._last = ""
        self._ticks = 0

    def take(self, text: str) -> str:
        """``text`` as far as it is known not to end inside a mark."""
        text = self._held + text
        cut = _OPEN_MARKS.search(text).start()
        self._held = text[cut:]
        return self._known(text[:cut])

    def rest(self) -> str:
        held, self._held = self._held, ""
        return self._known(held)

    def _known(self, text: str) -> str:
        numbers = {c["number"] for c in self._sources.citations}

        def keep(marks: re.Match[str]) -> str:
            found, at = marks.group(0), marks.start()
            before = text[at - 1] if at else self._last
            in_code = (self._ticks + text.count("`", 0, at)) % 2
            index = found[0] == "[" and (before.isalnum() or before in tuple("_)]"))
            if in_code or index:
                return found
            cited = "".join(f"[{n}]" for n in _MARK.findall(found) if int(n) in numbers)
            return f" {cited}" if cited and found[0] == " " else cited

        written = _MARKS.sub(keep, text)
        self._ticks += text.count("`")
        self._last = text[-1:] or self._last
        return written


@dataclass
class Sources:
    """One turn's. ``held`` is every text a tool gave the model, ``links``
    the kept answers of the app the turn can open, and ``answer`` what the
    app kept of the last one it planned."""

    data: bool = False
    ontology: bool = False
    commands: bool = False
    metrics: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    citations: list[dict[str, Any]] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    generation: int | None = None
    #: Whether the organisation's policies are in the turn's prompt.
    policies: bool = False
    held: list[str] = field(default_factory=list)
    answer: dict[str, Any] = field(default_factory=dict)

    def planned(
        self, answer: Mapping[str, Any], citations: list[dict[str, Any]], text: str
    ) -> str:
        """Take an answer of the app's planner: ``answer`` is what the app
        kept of it and ``text`` its words, returned with its citation marks
        numbered after those the turn already has."""
        self.answer = dict(answer)
        kind = answer.get("kind")
        self.data |= kind in _DATA_KINDS
        self.ontology |= kind in _ONTOLOGY_KINDS
        self._measure(answer.get("metrics"))
        first = len(self.citations)
        numbers = {c["number"]: first + i for i, c in enumerate(citations, start=1)}
        self.citations += [{**c, "number": numbers[c["number"]]} for c in citations]
        return _MARK.sub(
            lambda mark: f"[{numbers.get(int(mark.group(1)), mark.group(1))}]", text
        )

    def called(self, tool: str, given: Any, found: str) -> None:
        """Take a tool call that succeeded: its name, arguments and answer."""
        self.held.append(found)
        given = given if isinstance(given, Mapping) else {}
        if tool in _CHANGES:
            self.ontology = True
            self._changed(found)
        elif tool in _QUERIES:
            self.data = True
            self._measure(given.get("metrics"))
        elif tool in _DEFINITIONS:
            self.ontology = True
        elif tool == "execute":
            self.commands = True
        elif tool in _FILES:
            path = str(given.get("file_path") or given.get("path") or "")
            if path.startswith(VIEWS):
                self.ontology = True
            elif tool == "read_file" and path.startswith(CONTEXT):
                name = path.removeprefix(CONTEXT)
                if name not in self.files:
                    self.files.append(name)

    def _changed(self, found: str) -> None:
        try:
            written = json.loads(found)
        except ValueError:
            return
        self.changed += [str(summary) for summary in written.get("done") or ()]
        self.generation = written.get("generation") or self.generation

    def _measure(self, metrics: Any) -> None:
        self.metrics += [m for m in _names(metrics) if m not in self.metrics]

    def label(self) -> str:
        used = []
        if self.data:
            named = f" ({', '.join(self.metrics)})" if self.metrics else ""
            used.append(f"your data{named}")
        if self.ontology:
            used.append("the ontology")
        if self.citations:
            used.append("your documents")
        if self.files:
            used.append(f"the context files {', '.join(self.files)}")
        if self.commands:
            used.append("commands the agent ran")
        if not used:
            return POLICY_OR_GENERAL if self.policies else GENERAL
        head, last = used[:-1], used[-1]
        return f"From {', '.join(head)} and {last}." if head else f"From {last}."

    def signature(self, figures: list[str]) -> list[str]:
        """What is written after an answer: where it came from, and the
        ``figures`` that :meth:`worked_out` found in it."""
        lines = [f"*{self.label()}*"]
        if self.changed:
            at = f" (generation {self.generation})" if self.generation else ""
            lines.append(f"*{_CHANGED}{at}: {'; '.join(self.changed)}.*")
        if figures:
            lines.append(f"*{_WORKED_OUT}{', '.join(figures)}.*")
        return lines

    def worked_out(self, text: str, said: Iterable[str] = ()) -> list[str]:
        """The figures ``text`` states that neither a tool nor the
        conversation ``said`` holds. None for an answer from general
        knowledge, whose label says it already."""
        if is_general(self.label()):
            return []
        # Imported here: it reads the model settings, set after this is loaded.
        from auto_ontology.retrieval.semantic_chat.earlier import unstated

        return [
            figure
            for figure in unstated(text, [], [*self.held, *said])
            if not (figure.isdigit() and int(figure) <= _SMALL)
        ]
