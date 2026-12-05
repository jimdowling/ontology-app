# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""Writing the operations of a command's preview (HWORKS-3744), in the
caller's one write of the graph.

Each operation is checked against the view's closed set and against the
graph as it is now: an object it read that changed since the preview stops
the whole apply (:class:`Stale`), before anything is written. Then each is
written through :mod:`auto_ontology.dal.commands` and the review paths of
:mod:`auto_ontology.dal.documents` and :mod:`auto_ontology.dal.terms`,
stamped as the person's, with the command as where it came from. One that
the graph no longer allows, such as an ``IS_A`` that would close a cycle,
is skipped with the reason and the others are written.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from auto_ontology.dal import commands as dal
from auto_ontology.dal import documents as documents_dal
from auto_ontology.dal import terms as terms_dal
from auto_ontology.documents.items import CERTIFIED, REJECTED, name_key
from auto_ontology.documents.taxonomy import kept
from auto_ontology.server.commands.operations import (
    MAX_OBJECTS,
    OPERATIONS,
    PROCESSES,
    TAXONOMY,
    Planned,
)
from auto_ontology.store import provenance
from auto_ontology.store.graph_schema import DOCUMENT_SOURCE
from auto_ontology.store.provenance import Source

FROM_DATA = "It stands for a table; compile makes it again."
#: Characters of the command kept as where its writes came from.
NOTE_CHARACTERS = 200

_REVIEWED = {
    TAXONOMY: frozenset({dal.TERM, dal.IS_A, dal.PART_OF}),
    PROCESSES: frozenset({dal.PROCESS, dal.STEP, dal.ROLE, dal.RULE}),
}
#: The labels each operation's targets may have, and how many it takes;
#: ``None`` for any number.
_TARGETS: dict[str, tuple[frozenset[str] | None, int | None]] = {
    "add_edge": (frozenset({dal.TERM}), 2),
    "remove_edge": (frozenset({dal.IS_A, dal.PART_OF}), None),
    "rename_role": (frozenset({dal.ROLE}), 1),
    "edit_text": (frozenset({dal.PROCESS, dal.STEP}), 1),
    "add_step": (frozenset(), 0),
    "remove_step": (frozenset({dal.STEP}), 1),
    "move_step": (frozenset({dal.STEP}), 1),
    "link_steps": (frozenset({dal.STEP}), 2),
    "unlink_steps": (frozenset({dal.STEP}), 2),
    "add_rule": (frozenset(), 0),
    "edit_rule": (frozenset({dal.RULE}), 1),
    "remove_rule": (frozenset({dal.RULE}), 1),
}


class Refused(ValueError):
    """The operations are not ones a preview of this view makes."""


class Stale(Exception):
    """An object the preview read changed since."""


@dataclass
class Outcome:
    done: list[str] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)

    def skip(self, operation: Planned, reason: str) -> None:
        self.skipped.append({"summary": operation.summary, "reason": reason})


def _count(operation: Planned) -> int:
    many = operation.op in (
        "certify",
        "reject",
        "certify_all",
        "reject_all",
        "remove_edge",
    )
    return len(operation.targets) if many else 1


def check(tab: str, operations: Sequence[Planned]) -> None:
    """Raise :class:`Refused` unless each operation is of the view ``tab``'s
    set, has the targets its kind takes, reads what it changes, and all of
    them change at most :data:`MAX_OBJECTS` objects."""
    allowed = OPERATIONS[tab]
    for operation in operations:
        if operation.op not in allowed:
            raise Refused(f"{operation.op} is not an operation of the {tab} view")
        labels, number = _TARGETS.get(operation.op, (_REVIEWED[tab], None))
        found = {target.label for target in operation.targets}
        if (labels is not None and not found <= labels) or (
            number is not None and len(operation.targets) != number
        ):
            raise Refused(
                f"{operation.summary!r} does not name what {operation.op} acts on"
            )
        if (
            operation.op
            in ("certify", "reject", "certify_all", "reject_all", "remove_edge")
            and not operation.targets
        ):
            raise Refused(f"{operation.summary!r} names nothing to change")
        if operation.op == "add_edge" and operation.relation not in dal.HIERARCHY:
            raise Refused(f"{operation.summary!r} names no IS_A or PART_OF")
        if (
            operation.op
            in (
                "add_step",
                "remove_step",
                "move_step",
                "link_steps",
                "unlink_steps",
                "add_rule",
            )
            and not operation.process
        ):
            raise Refused(f"{operation.summary!r} names no process")
        if (
            operation.op
            in ("rename_role", "edit_text", "add_step", "add_rule", "edit_rule")
            and not (operation.text or "").strip()
        ):
            raise Refused(f"{operation.summary!r} has no text")
        read = {check.id for check in operation.checks}
        if any(target.id not in read for target in operation.targets):
            raise Refused(f"{operation.summary!r} was not made by a preview")
    total = sum(_count(operation) for operation in operations)
    if total > MAX_OBJECTS:
        raise Refused(f"the operations change {total} objects, more than {MAX_OBJECTS}")


def _stale(operations: Sequence[Planned]) -> None:
    checks = [check for operation in operations for check in operation.checks]
    now = dal.fingerprints((check.label, check.id) for check in checks)
    for check in checks:
        if now.get(check.id) != check.fingerprint:
            raise Stale(
                f"{check.name} changed since the preview, or is gone: ask again to "
                "see what the command would do now"
            )


def apply(
    tab: str, command: str, operations: Sequence[Planned], *, by: str | None
) -> Outcome:
    """Write ``operations``, a preview of the view ``tab`` for ``command``,
    as person ``by``. Raises :class:`Refused` and :class:`Stale` before it
    writes anything. To be called in one write of the graph."""
    check(tab, operations)
    _stale(operations)
    outcome = Outcome()
    with provenance.source(Source.PERSON, f"command: {command[:NOTE_CHARACTERS]}"):
        for operation in operations:
            _WRITERS[operation.op](operation, outcome, by)
    return outcome


# region Writers


def _decide(operation: Planned, outcome: Outcome, by: str | None) -> None:
    state = CERTIFIED if operation.op.startswith("certify") else REJECTED
    by_label: dict[str, list[str]] = {}
    for target in operation.targets:
        by_label.setdefault(target.label, []).append(target.id)
    terms = by_label.pop(dal.TERM, [])
    origins = terms_dal.term_origins(terms)
    documented = [
        t for t in terms if origins.get(t, {}).get("source") == DOCUMENT_SOURCE
    ]
    decided = len(documents_dal.decide_terms(documented, state, by=by))
    from_data = [t for t in terms if t in origins and t not in documented]
    kept_from_data = 0
    if state == CERTIFIED:
        decided += len(terms_dal.certify_terms(from_data, by=by))
    else:
        kept_from_data = len(from_data)
    for label, ids in by_label.items():
        if label in dal.LINK_KINDS:
            decided += len(dal.decide_links(label, ids, state, by=by))
        else:
            decided += len(dal.decide_nodes(label, ids, state, by=by))
    if decided:
        outcome.done.append(operation.summary)
    if kept_from_data:
        outcome.skip(operation, f"{kept_from_data} from data kept: {FROM_DATA}")
    elif not decided:
        outcome.skip(operation, "Nothing it names could be decided.")


def _add_link(operation: Planned, outcome: Outcome, by: str | None) -> None:
    kind = operation.relation or dal.NEXT
    label = dal.TERM if kind in dal.HIERARCHY else dal.STEP
    source, target = operation.targets
    stated = dal.links_between(kind, (label, source.id), (label, target.id))
    if any(link["state"] != REJECTED for link in stated):
        outcome.skip(operation, "It is stated already.")
        return
    if kind in dal.HIERARCHY:
        existing = [
            (edge["source"], edge["target"])
            for edge in dal.hierarchy()
            if edge["kind"] == kind and edge["state"] != REJECTED
        ]
        if not kept(existing, [(source.id, target.id)])[0]:
            outcome.skip(operation, f"It would close a cycle of {kind}.")
            return
    if stated:
        dal.decide_links(kind, [link["id"] for link in stated], CERTIFIED, by=by)
    else:
        dal.add_link(kind, (label, source.id), (label, target.id), by=by)
    outcome.done.append(operation.summary)


def _remove_links(operation: Planned, outcome: Outcome, by: str | None) -> None:
    if operation.op == "unlink_steps":
        source, target = operation.targets
        ids = [
            link["id"]
            for link in dal.links_between(
                dal.NEXT, (dal.STEP, source.id), (dal.STEP, target.id)
            )
            if link["state"] != REJECTED
        ]
        kind = dal.NEXT
    else:
        ids = [target.id for target in operation.targets]
        kind = operation.relation or operation.targets[0].label
    if dal.remove_links(kind, ids, by=by):
        outcome.done.append(operation.summary)
    else:
        outcome.skip(operation, "It is not stated.")


def _rewrite(operation: Planned, outcome: Outcome, by: str | None) -> None:
    (target,) = operation.targets
    text = (operation.text or "").strip()
    if operation.op == "rename_role" and any(
        name_key(role["name"] or "") == name_key(text) and role["id"] != target.id
        for role in dal.roles()
    ):
        outcome.skip(operation, f"A role named {text!r} exists already.")
        return
    prop = "text" if target.label in (dal.STEP, dal.RULE) else "name"
    if dal.rewrite(target.label, target.id, {prop: text}, by=by):
        outcome.done.append(operation.summary)
    else:
        outcome.skip(operation, "It is gone.")


def _process(operation: Planned) -> dict | None:
    return next((p for p in dal.processes() if p["id"] == operation.process), None)


def _order(process: dict) -> list[str]:
    return [step["id"] for step in process["steps"]]


def _add_step(operation: Planned, outcome: Outcome, by: str | None) -> None:
    process = _process(operation)
    if process is None:
        outcome.skip(operation, "The process is gone.")
        return
    order = _order(process)
    step_id = dal.add_step(process, (operation.text or "").strip(), by=by)
    order.insert((operation.position or len(order) + 1) - 1, step_id)
    dal.place_steps(process["id"], order)
    outcome.done.append(operation.summary)


def _remove_step(operation: Planned, outcome: Outcome, by: str | None) -> None:
    (target,) = operation.targets
    removed = dal.remove_node(dal.STEP, target.id, by=by)
    if removed is None:
        outcome.skip(operation, "It is gone.")
        return
    process = _process(operation)
    if removed == "deleted" and process is not None:
        dal.place_steps(process["id"], _order(process))
    outcome.done.append(operation.summary)


def _move_step(operation: Planned, outcome: Outcome, by: str | None) -> None:
    (target,) = operation.targets
    process = _process(operation)
    if process is None or target.id not in _order(process):
        outcome.skip(operation, "The step is gone.")
        return
    order = [step for step in _order(process) if step != target.id]
    order.insert((operation.position or 1) - 1, target.id)
    dal.place_steps(process["id"], order)
    dal.rewrite(dal.STEP, target.id, {}, by=by)
    outcome.done.append(operation.summary)


def _add_rule(operation: Planned, outcome: Outcome, by: str | None) -> None:
    process = _process(operation)
    if process is None:
        outcome.skip(operation, "The process is gone.")
        return
    text = (operation.text or "").strip()
    if any(
        process["document_id"] in rule["documents"]
        and " ".join((rule["text"] or "").split()).lower()
        == " ".join(text.split()).lower()
        for rule in dal.rules()
    ):
        outcome.skip(operation, "The process has that rule already.")
        return
    dal.add_rule(process["document_id"], text, by=by)
    outcome.done.append(operation.summary)


def _remove_rule(operation: Planned, outcome: Outcome, by: str | None) -> None:
    (target,) = operation.targets
    if dal.remove_node(dal.RULE, target.id, by=by) is None:
        outcome.skip(operation, "It is gone.")
    else:
        outcome.done.append(operation.summary)


_WRITERS: dict[str, Callable[[Planned, Outcome, str | None], None]] = {
    "certify": _decide,
    "reject": _decide,
    "certify_all": _decide,
    "reject_all": _decide,
    "add_edge": _add_link,
    "link_steps": _add_link,
    "remove_edge": _remove_links,
    "unlink_steps": _remove_links,
    "rename_role": _rewrite,
    "edit_text": _rewrite,
    "edit_rule": _rewrite,
    "add_step": _add_step,
    "remove_step": _remove_step,
    "move_step": _move_step,
    "add_rule": _add_rule,
    "remove_rule": _remove_rule,
}

# endregion
