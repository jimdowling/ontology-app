# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The Markdown a project copy holds beside its store (HWORKS-3744).

:func:`write` reads a copy's own store, which holds only what the allowlist
lets a reader see, and writes two trees into the copy's directory before its
manifest lists the files:

``views/``    the ontology as Markdown, for an agent to read a little at a
              time: ``index.md``, then ``terms.md``, ``metrics.md``,
              ``tables.md`` with one ``tables/<table>.md`` per table,
              ``processes.md``, ``rules.md`` and ``acronyms.md``
``context/``  the ``ContextFile`` nodes at their paths, a default
              ``AGENTS.md`` when none was written, and
              ``policies/_documents.md``, the business rules of the
              documents read as policies

A copy is never written again, so neither is a file of it.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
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
"""

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def _rows(db: relate.Connection, statement: str) -> list[dict[str, Any]]:
    return [dict(row) for row in db.execute(statement)]


def _line(text: Any) -> str:
    return " ".join(str(text or "").split())


def _cell(text: Any) -> str:
    return _line(text).replace("|", "\\|")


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


def _tables(db: relate.Connection, target: Path) -> str:
    tables = _rows(
        db,
        "MATCH (d:Database)-[:CONTAINS]->(s:Schema)-[:CONTAINS]->(x:Table) "
        "RETURN x.id AS id, x.name AS name, x.description AS description, "
        "s.name AS schema, d.name AS database ORDER BY database, schema, name",
    )
    columns: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in _rows(
        db,
        "MATCH (x:Table)-[:CONTAINS]->(c:Column) RETURN x.id AS id, c.name AS name, "
        "c.data_type AS type, c.description AS description, "
        "c.ordinal_position AS position ORDER BY id, position, name",
    ):
        columns[row["id"]].append(row)
    (target / "tables").mkdir(parents=True, exist_ok=True)
    taken: set[str] = set()
    parts = ["# Tables\n", "One file per table under tables/, with its columns.\n"]
    for table in tables:
        qualified = ".".join(
            str(part) for part in (table["database"], table["schema"], table["name"])
        )
        name = _UNSAFE.sub("_", qualified)
        if name.lower() in taken:
            name = f"{name}-{table['id']}"
        taken.add(name.lower())
        page = [f"# {qualified}\n"]
        if table["description"]:
            page.append(f"{_line(table['description'])}\n")
        page += ["| Column | Type | Description |", "| --- | --- | --- |"]
        page += [
            f"| {_cell(c['name'])} | {_cell(c['type'])} | {_cell(c['description'])} |"
            for c in columns[table["id"]]
        ]
        (target / "tables" / f"{name}.md").write_text("\n".join(page) + "\n")
        about = f": {_line(table['description'])}" if table["description"] else ""
        parts.append(f"- [{qualified}](tables/{name}.md){about}")
    return "\n".join(parts) + "\n"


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
        for label in ("Term", "Metric", "Table", "Process", "BusinessRule", "Acronym")
    }
    return (
        f"# The {system} ontology, generation {generation}\n\n"
        "Read what a question needs and no more; grep finds a name.\n\n"
        f"- [terms.md](terms.md): {counts['Term']} terms, their definitions, "
        "other names and how they relate\n"
        f"- [metrics.md](metrics.md): {counts['Metric']} metrics of the semantic "
        "layer\n"
        f"- [tables.md](tables.md): {counts['Table']} tables, with a page of "
        "columns each\n"
        f"- [processes.md](processes.md): {counts['Process']} processes, their "
        "steps and who performs them\n"
        f"- [rules.md](rules.md): {counts['BusinessRule']} business rules\n"
        f"- [acronyms.md](acronyms.md): {counts['Acronym']} acronyms\n"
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
        parts += [f"## {document}\n", *(f"- {text}" for text in texts), ""]
    return "\n".join(parts)


def write(db: relate.Connection, target: Path, *, system: str, generation: int) -> None:
    """Write ``views/`` and ``context/`` of the copy whose store ``db`` reads
    into its directory ``target``."""
    views = target / VIEWS
    views.mkdir(parents=True, exist_ok=True)
    for name, text in (
        ("index.md", _index(db, system, generation)),
        ("terms.md", _terms(db)),
        ("metrics.md", _metrics(db)),
        ("tables.md", _tables(db, views)),
        ("processes.md", _processes(db)),
        ("rules.md", _rules(db)),
        ("acronyms.md", _acronyms(db)),
    ):
        (views / name).write_text(text)
    context = target / CONTEXT
    context.mkdir(parents=True, exist_ok=True)
    files = _rows(db, "MATCH (c:ContextFile) RETURN c.path AS path, c.body AS body")
    for row in files:
        path = context / row["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(row["body"] or "")
    if not (context / "AGENTS.md").exists():
        (context / "AGENTS.md").write_text(DEFAULT_AGENTS)
    if found := _document_policies(db):
        (context / DOCUMENT_POLICIES).parent.mkdir(parents=True, exist_ok=True)
        (context / DOCUMENT_POLICIES).write_text(found)
