# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The Markdown a project copy holds beside its store (HWORKS-3744).

Read from a copy's own store, which holds only what the allowlist lets a
reader see, and written into the copy's directory before its manifest lists
the files, by :func:`write_views` and :func:`write_context`:

``views/``    the ontology as Markdown, for an agent to read a little at a
              time: ``index.md``, then ``terms.md``, ``metrics.md``,
              ``processes.md``, ``rules.md`` and ``acronyms.md``; no page
              of tables, which are feature groups the agent reads with
              ``hops fg``
``context/``  the ``ContextFile`` nodes at their paths, a default
              ``AGENTS.md`` when none was written, with the project and
              the project user the copy is written as (:func:`agents_file`),
              and ``policies/_documents.md``, the business rules of the
              documents read as policies

A copy is never written again, so neither is a file of it.
"""

from __future__ import annotations

import os
from collections import defaultdict
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import relate

VIEWS = "views"
CONTEXT = "context"

DEFAULT_AGENTS = """\
# How to answer from this ontology

- Numbers, trends, lists of records and charts: ask_data, which runs the
  semantic layer's metrics. Never state a figure about the organisation that a
  tool did not give.
- What a term means, how items relate, a process's steps, a business rule:
  /views/ (start at /views/index.md), or cypher for anything the views do not
  answer.
- Policies in /context/policies/ bind every answer they apply to: say which
  one you followed. policies/_documents.md holds the rules of the documents
  read as policies.
- Guides in /context/guides/ describe how the organisation works.
- Skills in /context/skills/ are procedures for kinds of questions.
- Change the ontology with change_ontology, and these files with
  write_context, when a member asks.

# Working in Hopsworks
{identity}
Use the hops cli when you are exploring - searching for data, previewing data,
connecting to data sources, and sending SQL to Trino. Load the appropriate hops
skill (the skill names all start with "hops-") for the user's task. Write
Python programs and use hopsworks-api when you want to build feature,
training, or inference pipelines or streamlit apps or create Superset
dashboards.

If the user refers to a table, assume they mean a 'feature group' (feature
groups are tables in Hopsworks): `hops fg list` lists them, and `hops fg info`,
`hops fg features` and `hops fg preview` with its name describe one.

When the user asks about tables, leave out the feature groups Hopsworks makes
for itself: `otel_*` (traces), `agent_*` (agent memory and feedback),
`time_spine_*` (the semantic layer's calendar), and the ontology's documents,
`*_documents`, `*_passages` and `*_document_pages`. Name them only when the
user asks for them.
"""

_IDENTITY = """
You are in the Hopsworks project {project}. Your project_username (also your
HDFS username) is {user} and your home directory for persistent files is the
FUSE dir: /hopsfs/Users/{owner}
"""


def agents_file(environ: Mapping[str, str] = os.environ) -> str:
    """The default ``AGENTS.md``, with the project and the project user of
    ``environ`` (``HOPSWORKS_PROJECT_NAME``, ``HADOOP_USER_NAME`` as
    ``<project>__<user>``): the app's and its jobs', the system's owner, whom
    the chat agent runs as too. Without them it names neither."""
    project = environ.get("HOPSWORKS_PROJECT_NAME") or ""
    user = environ.get("HADOOP_USER_NAME") or ""
    owner = user.removeprefix(f"{project}__")
    if not project or owner in ("", user):
        return DEFAULT_AGENTS.format(identity="")
    return DEFAULT_AGENTS.format(
        identity=_IDENTITY.format(project=project, user=user, owner=owner)
    )


def _rows(db: relate.Connection, statement: str) -> list[dict[str, Any]]:
    return [dict(row) for row in db.execute(statement)]


def _line(text: Any) -> str:
    return " ".join(str(text or "").split())


def _list(names: Iterable[Any]) -> str:
    return ", ".join(sorted({str(name) for name in names if name}))


def _terms(db: relate.Connection) -> str:
    terms = _rows(
        db,
        "MATCH (t:Term) RETURN t.id AS id, t.name AS name, "
        "t.description AS description, t.synonyms AS synonyms ORDER BY name, id",
    )
    links: dict[str, list[str]] = defaultdict(list)
    for row in _rows(
        db,
        "MATCH (a:Term)-[r:IS_A|PART_OF|RELATED_TO]->(b:Term) "
        "RETURN a.id AS id, type(r) AS kind, r.name AS name, "
        "r.cardinality AS cardinality, b.name AS other ORDER BY other",
    ):
        if row["kind"] == "RELATED_TO":
            named = " ".join(filter(None, [row["name"], row["cardinality"]]))
            links[row["id"]].append(
                f"Related to {row['other']}" + (f" ({named})" if named else "")
            )
        else:
            word = "A kind of" if row["kind"] == "IS_A" else "A part of"
            links[row["id"]].append(f"{word} {row['other']}")
    tables: dict[str, list[str]] = defaultdict(list)
    for row in _rows(
        db, "MATCH (x:Table)-[:REPRESENTS]->(t:Term) RETURN t.id AS id, x.name AS name"
    ):
        tables[row["id"]].append(row["name"])
    parts = ["# Terms\n"]
    for term in terms:
        parts.append(f"## {_line(term['name'])}\n")
        if term["description"]:
            parts.append(f"{_line(term['description'])}\n")
        if term["synonyms"]:
            parts.append(f"- Other names: {_list(term['synonyms'])}")
        parts += [f"- {link}" for link in links[term["id"]]]
        if tables[term["id"]]:
            parts.append(f"- Tables: {_list(tables[term['id']])}")
        parts.append("")
    return "\n".join(parts)


def _metrics(db: relate.Connection) -> str:
    reads: dict[str, list[str]] = defaultdict(list)
    for row in _rows(
        db, "MATCH (m:Metric)-[:READS]->(x:Table) RETURN m.id AS id, x.name AS name"
    ):
        reads[row["id"]].append(row["name"])
    parts = ["# Metrics\n", "Ask for them with ask_data.\n"]
    for metric in _rows(
        db,
        "MATCH (m:Metric) RETURN m.id AS id, m.name AS name, m.label AS label, "
        "m.description AS description, m.type AS type ORDER BY name",
    ):
        label = f" ({_line(metric['label'])})" if metric["label"] else ""
        parts.append(f"## {metric['name']}{label}\n")
        if metric["description"]:
            parts.append(f"{_line(metric['description'])}\n")
        if metric["type"]:
            parts.append(f"- Type: {metric['type']}")
        if reads[metric["id"]]:
            parts.append(f"- Reads: {_list(reads[metric['id']])}")
        parts.append("")
    return "\n".join(parts)


def _processes(db: relate.Connection) -> str:
    steps: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in _rows(
        db,
        "MATCH (p:Process)-[:HAS_STEP]->(s:Step) "
        "OPTIONAL MATCH (r:Role)-[:PERFORMS]->(s) "
        "OPTIONAL MATCH (s)-[:USES]->(y:System) "
        "RETURN p.id AS process, s.position AS position, s.text AS text, "
        "collect(DISTINCT r.name) AS roles, collect(DISTINCT y.name) AS systems "
        "ORDER BY process, position",
    ):
        steps[row["process"]].append(row)
    parts = ["# Processes\n"]
    for process in _rows(
        db, "MATCH (p:Process) RETURN p.id AS id, p.name AS name ORDER BY name"
    ):
        parts.append(f"## {_line(process['name'])}\n")
        for step in steps[process["id"]]:
            who = f" ({_list(step['roles'])})" if step["roles"] else ""
            uses = f" Uses {_list(step['systems'])}." if step["systems"] else ""
            parts.append(f"{step['position']}. {_line(step['text'])}{who}{uses}")
        parts.append("")
    return "\n".join(parts)


def _rules(db: relate.Connection) -> str:
    about: dict[str, list[str]] = defaultdict(list)
    for row in _rows(
        db, "MATCH (b:BusinessRule)-[:ABOUT]->(n) RETURN b.id AS id, n.name AS name"
    ):
        about[row["id"]].append(row["name"])
    parts = ["# Business rules\n"]
    for rule in _rows(
        db, "MATCH (b:BusinessRule) RETURN b.id AS id, b.text AS text ORDER BY text"
    ):
        named = f" (about {_list(about[rule['id']])})" if about[rule["id"]] else ""
        parts.append(f"- {_line(rule['text'])}{named}")
    return "\n".join(parts) + "\n"


def _acronyms(db: relate.Connection) -> str:
    parts = ["# Acronyms\n"]
    parts += [
        f"- {row['name']}: {_line(row['description'])}"
        for row in _rows(
            db,
            "MATCH (a:Acronym) RETURN a.name AS name, a.description AS description "
            "ORDER BY name",
        )
    ]
    return "\n".join(parts) + "\n"


def _index(db: relate.Connection, system: str, generation: int) -> str:
    counts = {
        label: _rows(db, f"MATCH (n:{label}) RETURN count(n) AS n")[0]["n"]
        for label in ("Term", "Metric", "Process", "BusinessRule", "Acronym")
    }
    return (
        f"# The {system} ontology, generation {generation}\n\n"
        "Read what a question needs and no more; grep finds a name.\n\n"
        f"- [terms.md](terms.md): {counts['Term']} terms, their definitions, "
        "other names and how they relate\n"
        f"- [metrics.md](metrics.md): {counts['Metric']} metrics of the semantic "
        "layer\n"
        f"- [processes.md](processes.md): {counts['Process']} processes, their "
        "steps and who performs them\n"
        f"- [rules.md](rules.md): {counts['BusinessRule']} business rules\n"
        f"- [acronyms.md](acronyms.md): {counts['Acronym']} acronyms\n\n"
        "Tables are feature groups: `hops fg list`, then `hops fg info`, "
        "`hops fg features` or `hops fg preview` with a name.\n"
    )


#: Where the business rules of the policy documents go: no context file has
#: a name that starts with ``_``.
DOCUMENT_POLICIES = "policies/_documents.md"


def _document_policies(db: relate.Connection) -> str:
    rules: dict[str, list[str]] = defaultdict(list)
    for row in _rows(
        db,
        "MATCH (d:Document) WHERE 'policy' IN d.kinds "
        "MATCH (b:BusinessRule) WHERE b.document_id = d.id "
        "RETURN d.name AS document, b.text AS text ORDER BY document, text",
    ):
        rules[row["document"]].append(_line(row["text"]))
    if not rules:
        return ""
    parts = ["# The rules of the policy documents\n"]
    for document, texts in rules.items():
        parts += [f"## {_line(document)}\n", *(f"- {text}" for text in texts), ""]
    return "\n".join(parts)


def write_views(
    db: relate.Connection, target: Path, *, system: str, generation: int
) -> None:
    """Write ``views/`` of the copy whose store ``db`` reads into its
    directory ``target``."""
    views = target / VIEWS
    views.mkdir(parents=True, exist_ok=True)
    for name, text in (
        ("index.md", _index(db, system, generation)),
        ("terms.md", _terms(db)),
        ("metrics.md", _metrics(db)),
        ("processes.md", _processes(db)),
        ("rules.md", _rules(db)),
        ("acronyms.md", _acronyms(db)),
    ):
        (views / name).write_text(text, encoding="utf-8")


def write_context(db: relate.Connection, target: Path) -> None:
    """Write ``context/`` of the copy whose store ``db`` reads into its
    directory ``target``."""
    context = target / CONTEXT
    context.mkdir(parents=True, exist_ok=True)
    files = _rows(db, "MATCH (c:ContextFile) RETURN c.path AS path, c.body AS body")
    for row in files:
        path = context / row["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(row["body"] or "", encoding="utf-8")
    if not (context / "AGENTS.md").exists():
        (context / "AGENTS.md").write_text(agents_file(), encoding="utf-8")
    if found := _document_policies(db):
        (context / DOCUMENT_POLICIES).parent.mkdir(parents=True, exist_ok=True)
        (context / DOCUMENT_POLICIES).write_text(found, encoding="utf-8")
