# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The Markdown a project copy holds beside its store."""

from __future__ import annotations

from pathlib import Path

import pytest
import relate

from auto_ontology.store import outline

_GRAPH = (
    "CREATE (d:Database {id: 'd', name: 'wwi'})-[:CONTAINS]->"
    "(s:Schema {id: 's', name: 'sales'})-[:CONTAINS]->"
    "(x:Table {id: 'x', name: 'orders', description: 'One row per order.'}),"
    "(x)-[:CONTAINS]->(:Column {id: 'c1', name: 'order_id', data_type: 'bigint',"
    " ordinal_position: 1}),"
    "(x)-[:CONTAINS]->(:Column {id: 'c2', name: 'status', data_type: 'string',"
    " description: 'Where | it is', ordinal_position: 2}),"
    "(o:Term {id: 't1', name: 'Order', description: 'A customer order.',"
    " synonyms: ['purchase']}),"
    "(b:Term {id: 't2', name: 'Backorder'}),"
    "(x)-[:REPRESENTS]->(o), (b)-[:IS_A]->(o),"
    "(m:Metric {id: 'm', name: 'order_count', label: 'Orders'})-[:READS]->(x),"
    "(p:Process {id: 'p', name: 'Returns'})-[:HAS_STEP]->"
    "(st:Step {id: 'st', position: 1, text: 'Receive the parcel.'}),"
    "(:Role {id: 'r', name: 'Clerk'})-[:PERFORMS]->(st),"
    "(:BusinessRule {id: 'br', text: 'Refund within 14 days.'})-[:ABOUT]->(o),"
    "(:Acronym {id: 'a', name: 'SKU', description: 'Stock keeping unit.'}),"
    "(:ContextFile {id: 'cf', path: 'policies/refunds.md',"
    " body: 'Refunds need a receipt.'}),"
    "(:Document {id: 'doc', name: 'Credit policy.pdf', kinds: ['policy']}),"
    "(:Document {id: 'hb', name: 'Handbook.md', kinds: ['guide']}),"
    "(:BusinessRule {id: 'b2', text: 'No credit above 10,000.', document_id: 'doc'}),"
    "(:BusinessRule {id: 'b3', text: 'Pick oldest first.', document_id: 'hb'})"
)


def _written(tmp_path: Path, graph: str = _GRAPH) -> Path:
    store = tmp_path / "copy"
    db = relate.connect(str(store))
    if graph:
        db.execute(graph)
    db.close()
    reader = relate.connect(str(store), read_only=True)
    try:
        outline.write_context(reader, store)
        outline.write_views(reader, store, system="shop", generation=7)
    finally:
        reader.close()
    return store


def test_the_views_say_what_the_store_holds(tmp_path: Path) -> None:
    views = _written(tmp_path) / outline.VIEWS

    index = (views / "index.md").read_text()
    assert index.startswith("# The shop ontology, generation 7")
    assert "2 terms" in index and "1 metrics" in index
    terms = (views / "terms.md").read_text()
    assert "## Order\n\nA customer order.\n" in terms
    assert "- Other names: purchase" in terms
    assert "- Tables: orders" in terms
    assert "## Backorder" in terms and "- A kind of Order" in terms
    assert "- Reads: orders" in (views / "metrics.md").read_text()
    assert "1. Receive the parcel. (Clerk)" in (views / "processes.md").read_text()
    assert "Refund within 14 days. (about Order)" in (views / "rules.md").read_text()
    assert "- SKU: Stock keeping unit." in (views / "acronyms.md").read_text()


def test_tables_are_read_as_feature_groups_not_from_the_views(tmp_path: Path) -> None:
    views = _written(tmp_path) / outline.VIEWS

    assert not (views / "tables.md").exists()
    assert not (views / "tables").exists()
    assert "`hops fg list`" in (views / "index.md").read_text()


def test_the_context_files_are_at_their_paths_with_a_default_agents_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOPSWORKS_PROJECT_NAME", "shop")
    monkeypatch.setenv("HADOOP_USER_NAME", "shop__meb10000")
    context = _written(tmp_path) / outline.CONTEXT

    assert (context / "policies" / "refunds.md").read_text() == (
        "Refunds need a receipt."
    )
    agents = (context / "AGENTS.md").read_text()
    assert agents == outline.agents_file()
    assert "You are in the Hopsworks project shop." in agents


def test_the_default_agents_file_names_the_project_and_its_user() -> None:
    found = outline.agents_file(
        {"HOPSWORKS_PROJECT_NAME": "ontov2", "HADOOP_USER_NAME": "ontov2__meb10000"}
    )

    assert "# Working in Hopsworks" in found
    assert "You are in the Hopsworks project ontov2." in found
    assert "HDFS username) is ontov2__meb10000 and" in found
    assert "FUSE dir: /hopsfs/Users/meb10000\n" in found
    assert "`hops fg list`" in found
    assert "leave out the feature groups Hopsworks makes\nfor itself: `otel_*`" in found
    assert "{" not in found


@pytest.mark.parametrize(
    "environ",
    [
        {},
        {"HOPSWORKS_PROJECT_NAME": "ontov2"},
        {"HOPSWORKS_PROJECT_NAME": "ontov2", "HADOOP_USER_NAME": "other__meb10000"},
    ],
)
def test_without_the_projects_user_the_default_agents_file_names_none(
    environ: dict[str, str],
) -> None:
    found = outline.agents_file(environ)

    assert "You are in the Hopsworks project" not in found
    assert "# Working in Hopsworks\n\nUse the hops cli" in found
    assert "hopsworks-api source" not in found


def test_an_agents_file_written_is_the_one_the_copy_holds(tmp_path: Path) -> None:
    graph = "CREATE (:ContextFile {id: 'a', path: 'AGENTS.md', body: 'Be brief.'})"

    context = _written(tmp_path, graph) / outline.CONTEXT

    assert (context / "AGENTS.md").read_text() == "Be brief."


def test_an_empty_store_has_views_that_say_so(tmp_path: Path) -> None:
    views = _written(tmp_path, "") / outline.VIEWS

    assert "0 terms" in (views / "index.md").read_text()
    assert (views / "terms.md").read_text() == "# Terms\n"


def test_the_rules_of_policy_documents_are_a_policy_file(tmp_path: Path) -> None:
    context = _written(tmp_path) / outline.CONTEXT

    found = (context / outline.DOCUMENT_POLICIES).read_text()

    assert "## Credit policy.pdf\n\n- No credit above 10,000." in found
    assert "Pick oldest first." not in found


def test_without_a_policy_document_there_is_no_such_file(tmp_path: Path) -> None:
    graph = "CREATE (:BusinessRule {id: 'b', text: 'x', document_id: 'd'})"

    context = _written(tmp_path, graph) / outline.CONTEXT

    assert not (context / outline.DOCUMENT_POLICIES).exists()
