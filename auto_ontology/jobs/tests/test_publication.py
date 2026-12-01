# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""The jobs as writers of a local lineage (plan D15): what each one publishes,
and when; what a failure discards; and what every job does at its end.

The steps a job runs are replaced by ones that write ``Marker`` nodes into the
job's candidate, and each accepted generation is opened afterwards to see
which markers it holds.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import relate

from auto_ontology.jobs import compile as compile_job
from auto_ontology.jobs import import_model, ingest, reset, runtime
from auto_ontology.jobs.runtime import JobStore
from auto_ontology.store import context, cypher, history, provenance
from auto_ontology.store.files import CHECKPOINT_PREFIX
from auto_ontology.store.provenance import Source


def mark(*names: str) -> None:
    for name in names:
        context.graph().write("CREATE (:Marker {name: $name})", {"name": name})


def _markers(checkpoint: Path) -> list[str]:
    db = relate.connect(str(checkpoint), read_only=True)
    try:
        return sorted(
            row["name"] for row in db.execute("MATCH (m:Marker) RETURN m.name AS name")
        )
    finally:
        db.close()


def generations(store: JobStore) -> list[list[str]]:
    """The markers of each accepted generation after the first, oldest first."""
    accepted = sorted(
        (
            row
            for row in history.rows(store.lineage.store)
            if row["state"] == history.ACCEPTED and row["generation"] > 1
        ),
        key=lambda row: row["generation"],
    )
    root = store.lineage.files.root  # type: ignore[attr-defined]
    return [_markers(root / f"{CHECKPOINT_PREFIX}{row['id']}") for row in accepted]


def head_generation(store: JobStore) -> int:
    return history.head(store.lineage.store).generation


def seed(*names: str) -> None:
    """A generation holding ``names``, published by an ingest of its own."""
    with runtime.pipeline("ingest") as run:
        mark(*names)
        run.publish("the seed")


# ingest


def _outcome(schema: str) -> Any:
    from auto_ontology.hopsworks.sources_stage import SourceOutcome

    return SourceOutcome(schema, {"data_source": schema})


@pytest.fixture
def ingesting(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The ingest job with its sources stage, catalog writes, rules and pii
    keywords replaced by markers; returns the sources the stage ran for."""
    from auto_ontology.hopsworks import config, pii_keyword
    from auto_ontology.infra import feature_flags
    from auto_ontology.ingestion_service import config as ingestion_config
    from auto_ontology.ingestion_service import ingest as ingest_service
    from auto_ontology.ingestion_service import rules

    staged: list[str] = []

    def prepare(only: str | None) -> tuple[str, list[Any], list[str]]:
        staged.append(str(only))
        return "fs", [_outcome("sales"), _outcome("crm")], []

    def run(database_name: str, outcome: Any) -> None:
        mark(outcome.schema)
        if outcome.schema == "crm":
            raise RuntimeError("the feature store is unreachable")

    monkeypatch.setattr(config, "load", lambda: SimpleNamespace(sources=()))
    monkeypatch.setattr(feature_flags, "seed_from_config", lambda config: None)
    monkeypatch.setattr(ingest, "prepare_sources", prepare)
    monkeypatch.setattr(ingest_service, "run_feature_group_ingest", run)
    monkeypatch.setattr(rules, "replay_rules", lambda stage: mark("rules"))
    monkeypatch.setattr(pii_keyword, "keep_pii_keywords", lambda db, outcomes: None)
    monkeypatch.setattr(
        ingestion_config, "is_semantic_compilation_enabled", lambda: True
    )
    return staged


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """The jobs another job starts, instead of starting them."""
    from auto_ontology.hopsworks import jobs

    seen: list[object] = []
    monkeypatch.setattr(
        jobs, "start_pipeline_job", lambda step, args=None: seen.append(step)
    )
    return seen


def test_ingest_publishes_each_source_and_discards_one_that_fails(
    local_store: JobStore, started: list[object], ingesting: list[str]
) -> None:
    assert ingest.main([]) == 1

    assert generations(local_store) == [["sales"], ["rules", "sales"]]
    assert ingesting == ["None"]
    assert started == ["compile"]


def test_an_ingest_whose_last_publication_fails_starts_no_compile(
    local_store: JobStore,
    started: list[object],
    ingesting: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from auto_ontology.store.writer import Writer

    publish = Writer.publish

    def fails_after_the_rules(writer: Writer, operation_id: str | None = None) -> Any:
        if writer.execute("MATCH (m:Marker {name: 'rules'}) RETURN m"):
            raise OSError("the store root is unreachable")
        return publish(writer, operation_id)

    monkeypatch.setattr(Writer, "publish", fails_after_the_rules)

    with pytest.raises(OSError, match="unreachable"):
        ingest.main([])
    assert generations(local_store) == [["sales"]]
    assert started == []


def test_a_source_ontology_yaml_no_longer_names_is_removed_in_a_generation_of_its_own(
    local_store: JobStore,
    started: list[object],
    ingesting: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from auto_ontology.catalog.feature_groups import ingest_schema
    from auto_ontology.dal import reset as graph_reset
    from auto_ontology.hopsworks import config
    from auto_ontology.hopsworks.config import FeatureGroupRef, FeatureGroupsEntry
    from auto_ontology.hopsworks.sources_stage import SourceOutcome
    from auto_ontology.hopsworks.tests.fakes import cached_group

    picked = SourceOutcome(
        "feature_groups",
        {"feature_groups": [{"name": "web_events", "version": 2}]},
        [cached_group("web_events", 2)],
    )
    _published(local_store, lambda: ingest_schema("fs", picked))
    monkeypatch.setattr(graph_reset, "delete_all_vectors", lambda name: None)
    monkeypatch.setattr(
        config,
        "load",
        lambda: SimpleNamespace(
            sources=(FeatureGroupsEntry((FeatureGroupRef("web_events", 2),)),)
        ),
    )
    assert ingest.main([]) == 1
    # Still named: kept.
    assert _schemas(local_store) == ["feature_groups"]

    monkeypatch.setattr(config, "load", lambda: SimpleNamespace(sources=()))
    before = head_generation(local_store)
    assert ingest.main([]) == 1
    assert _schemas(local_store) == []
    # The removal, the one source that ingested, the rules.
    assert head_generation(local_store) == before + 3


def _sales(description: str | None = None) -> Any:
    """Two mounted tables with a declared key between them, as the sources
    stage hands them over."""
    from auto_ontology.hopsworks.sources_stage import ForeignKey, SourceOutcome
    from auto_ontology.hopsworks.tests.fakes import cached_group

    return SourceOutcome(
        "sales_mysql",
        {"data_source": "sales_mysql", "tables": ["customers", "orders"]},
        [
            cached_group(
                "customers",
                columns=(("customer_id", "int"), ("name", "string")),
                key=("customer_id",),
                description=description,
            ),
            cached_group(
                "orders",
                columns=(("order_id", "int"), ("customer_id", "int")),
                key=("order_id",),
            ),
        ],
        [ForeignKey("orders", ("customer_id",), "customers", ("customer_id",))],
    )


def test_an_ingest_of_what_it_ingested_before_publishes_nothing(
    local_store: JobStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding F4: a second ingest of unchanged feature groups changed the
    database's pull time and every declared key's last sighting, and
    published them. PII detection, which tags the customers' names, runs
    each time. A changed description is published again."""
    from auto_ontology.ingestion_service import ingest as ingest_service
    from auto_ontology.pii_detection import service
    from auto_ontology.pii_detection.detector import PiiDetector
    from auto_ontology.pii_detection.models import (
        ColumnInput,
        PiiDecision,
        PiiStatus,
    )

    class Names:
        def classify(self, column: ColumnInput) -> PiiDecision:
            named = column.column_name == "name"
            return PiiDecision(
                status=PiiStatus.PII if named else PiiStatus.NOT_PII,
                category="name" if named else None,
                confidence=0.99,
                reason="a person's name" if named else "not personal",
                source="llm",
            )

    detect = service.detect_and_tag_pii
    monkeypatch.setattr(ingest_service, "is_pii_detection_enabled", lambda: True)
    monkeypatch.setattr(
        ingest_service,
        "detect_and_tag_pii",
        lambda frame: detect(frame, detector=PiiDetector(Names())),
    )

    def ingested(outcome: Any) -> int:
        with runtime.pipeline("ingest") as run:
            ingest.ingest_sources("fs", [outcome], run)
        return head_generation(local_store)

    first = ingested(_sales())
    db = relate.connect(str(_head_checkpoint(local_store)), read_only=True)
    try:
        tagged = db.execute("MATCH (c:Column)-[:TAGGED]->() RETURN c.name AS name")
        assert "name" in {row["name"] for row in tagged}
    finally:
        db.close()
    assert ingested(_sales()) == first
    assert ingested(_sales("A buyer.")) == first + 1


def _schemas(store: JobStore) -> list[str]:
    db = relate.connect(str(_head_checkpoint(store)), read_only=True)
    try:
        found = db.execute("MATCH (s:Schema) RETURN s.name AS name ORDER BY name")
        return [row["name"] for row in found]
    finally:
        db.close()


# compile


@pytest.fixture
def compiling(monkeypatch: pytest.MonkeyPatch, local_store: JobStore) -> list[object]:
    """The compile job's steps, writing markers; returns what they record,
    with the markers of the head when the entity column answers are kept."""
    seen: list[object] = []
    answers = compile_job.ProposalReport(answered={"entity_columns_asked:t": "f"})

    def remember(report: compile_job.ProposalReport) -> None:
        seen.append(("answers kept", report.answered, generations(local_store)[-1]))

    def compiled(database_name: str, **_: object) -> int:
        mark(database_name)
        seen.append(("compile", database_name))
        if database_name == "crm":
            raise RuntimeError("the LLM timed out")
        return 3

    def reconcile() -> None:
        seen.append("reconcile")

    monkeypatch.setattr(compile_job, "is_semantic_compilation_enabled", lambda: True)
    monkeypatch.setattr(
        compile_job.embed, "database_names", lambda: ["crm", "retail", "sales"]
    )
    monkeypatch.setattr(compile_job, "record_run_start", lambda: 7)
    monkeypatch.setattr(
        compile_job,
        "record_progress",
        lambda run_id, stage, *counts: seen.append(("progress", stage)),
    )
    monkeypatch.setattr(
        compile_job,
        "record_run_finish",
        lambda run_id, outcome: seen.append(("finish", run_id, outcome)),
    )
    monkeypatch.setattr(compile_job, "run_semantic_compilation", compiled)
    monkeypatch.setattr(compile_job.bound_vectors, "reconcile", reconcile)
    monkeypatch.setattr(compile_job, "run_pii_propagation", lambda stage: None)
    monkeypatch.setattr(compile_job, "replay_rules", lambda stage: mark("rules"))
    monkeypatch.setattr(compile_job, "propose_entity_columns", lambda names: answers)
    monkeypatch.setattr(compile_job, "remember_answered", remember)
    monkeypatch.setattr(reset, "remember_answered", remember)
    monkeypatch.setattr(
        compile_job, "publish_compiled", lambda names, suggester: mark("suggestions")
    )
    monkeypatch.setattr(compile_job, "resolve_entities", lambda: seen.append("resolve"))
    monkeypatch.setattr(compile_job, "write_back", lambda name: None)
    return seen


def test_compile_publishes_each_database_and_records_the_accepted_generation(
    local_store: JobStore, started: list[object], compiling: list[object]
) -> None:
    assert compile_job.main([]) == 1

    assert generations(local_store) == [
        ["retail"],
        ["retail", "sales"],
        ["retail", "rules", "sales"],
        ["retail", "rules", "sales", "suggestions"],
    ]
    head = head_generation(local_store)
    # Once the generation holding the proposals is accepted, not before.
    assert (
        "answers kept",
        {"entity_columns_asked:t": "f"},
        ["retail", "rules", "sales"],
    ) in compiling
    assert compiling[-3:] == [
        ("progress", f"published as generation {head}"),
        ("finish", 7, "failed"),
        "resolve",
    ]
    assert started == []


def test_a_compile_that_changes_nothing_publishes_nothing(
    local_store: JobStore,
    started: list[object],
    compiling: list[object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Finding F4: compile 5166 changed nothing and published three
    generations, the last for suggestions it did not store."""
    monkeypatch.setattr(
        compile_job.embed, "database_names", lambda: ["retail", "sales"]
    )
    monkeypatch.setattr(compile_job, "run_semantic_compilation", lambda name, **_: 0)
    monkeypatch.setattr(compile_job, "replay_rules", lambda stage: None)
    monkeypatch.setattr(compile_job, "publish_compiled", lambda names, suggester: None)
    seed("catalog")
    before = head_generation(local_store)

    assert compile_job.main([]) == 0

    assert head_generation(local_store) == before
    # Nothing was published, so the outcome names no generation.
    assert compiling[-2:] == [("finish", 7, "succeeded"), "resolve"]


def test_entity_column_answers_are_not_kept_when_their_publication_fails(
    local_store: JobStore,
    started: list[object],
    compiling: list[object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    publish = runtime._Publishing.publish

    def fails_at_the_proposals(self: runtime._Publishing, what: str) -> None:
        if what == "the vectors, tagging and entity columns":
            raise RuntimeError("the upload failed")
        publish(self, what)

    monkeypatch.setattr(runtime._Publishing, "publish", fails_at_the_proposals)

    with pytest.raises(RuntimeError, match="the upload failed"):
        compile_job.main([])

    assert not [
        step
        for step in compiling
        if isinstance(step, tuple) and step[0] == "answers kept"
    ]


def test_the_mirror_of_the_served_build_is_a_generation_of_its_own(
    local_store: JobStore,
    started: list[object],
    compiling: list[object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Plan D41: the mirror writes one generation, and none when the build's
    artifact is the one it mirrors already."""
    wrote = [True, False]

    def publish(names: list[str], suggester: object) -> str:
        mark("suggestions")
        return "the system's semantic project"

    def mirror(project: str) -> bool:
        if wrote[0]:
            mark("mirror")
        return wrote.pop(0)

    monkeypatch.setattr(compile_job, "publish_compiled", publish)
    monkeypatch.setattr(compile_job, "mirror_served", mirror)

    compile_job.main([])
    assert generations(local_store)[-2:] == [
        ["retail", "rules", "sales", "suggestions"],
        ["mirror", "retail", "rules", "sales", "suggestions"],
    ]
    mirrored = head_generation(local_store)

    compile_job.main([])
    assert generations(local_store)[-1][-1] == "suggestions"
    assert head_generation(local_store) == mirrored + 4


# reset


@pytest.fixture
def semantic_reset(
    local_store: JobStore, compiling: list[object], monkeypatch: pytest.MonkeyPatch
) -> list[object]:
    """A store whose semantic layer is an old ``Customer``; the reset deletes
    it, and compiling ``retail`` makes a new one, which ``sales`` then links
    to. Returns what the steps record."""
    from auto_ontology.dal import reset as graph_reset

    with runtime.pipeline("ingest") as run:
        mark("catalog")
        context.graph().write("CREATE (:Marker {name: 'Customer', id: 'old'})")
        run.publish("the old layer")

    def delete_graph(database_name: str | None) -> int:
        context.graph().write("MATCH (m:Marker {name: 'Customer'}) DETACH DELETE m")
        return 1

    def compiled(database_name: str, **_: object) -> int:
        compiling.append(("compile", database_name))
        if database_name == "retail":
            context.graph().write("CREATE (:Marker {name: 'Customer', id: 'new'})")
        else:
            cypher.write(
                "MATCH (c:Marker {name: 'Customer'}) "
                "CREATE (:Marker {name: $name})-[:REFERS]->(c)",
                name=database_name,
            )
        return 3

    def reconcile() -> None:
        compiling.append(("reconcile", _customers()))

    monkeypatch.setattr(graph_reset, "delete_semantic_graph", delete_graph)
    monkeypatch.setattr(
        compile_job.embed, "database_names", lambda: ["retail", "sales"]
    )
    monkeypatch.setattr(compile_job, "run_semantic_compilation", compiled)
    monkeypatch.setattr(compile_job.bound_vectors, "reconcile", reconcile)
    compiling.clear()
    return compiling


def _customers() -> list[str]:
    return [
        row["id"]
        for row in context.graph().read(
            "MATCH (m:Marker {name: 'Customer'}) RETURN m.id AS id"
        )
    ]


def test_a_semantic_reset_publishes_once_after_the_compile(
    local_store: JobStore, started: list[object], semantic_reset: list[object]
) -> None:
    before = len(generations(local_store))

    assert reset.main(["--semantic"]) == 0

    published = generations(local_store)[before:]
    assert published == [["Customer", "catalog", "rules", "sales"]]
    # sales linked to the Customer that retail recreated, before the one
    # publication.
    assert ("reconcile", ["new"]) in semantic_reset
    assert semantic_reset[-3] == (
        "answers kept",
        {"entity_columns_asked:t": "f"},
        ["Customer", "catalog", "rules", "sales"],
    )
    assert semantic_reset[-1] == ("finish", 7, "succeeded")
    db = relate.connect(str(_head_checkpoint(local_store)), read_only=True)
    try:
        linked = db.execute(
            "MATCH (:Marker {name: 'sales'})-[:REFERS]->(c:Marker) RETURN c.id AS id"
        )
        assert [row["id"] for row in linked] == ["new"]
    finally:
        db.close()
    assert started == []


def test_a_semantic_reset_whose_compile_fails_publishes_nothing(
    local_store: JobStore,
    started: list[object],
    semantic_reset: list[object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fails(database_name: str, **_: object) -> int:
        mark("half a layer")
        semantic_reset.append(("compile", database_name))
        raise RuntimeError("table orders failed")

    monkeypatch.setattr(compile_job, "run_semantic_compilation", fails)
    before = generations(local_store)

    assert reset.main(["--semantic"]) == 1

    assert generations(local_store) == before
    assert before[-1] == ["Customer", "catalog"]
    # The pass stops at the first database, and both candidates are
    # discarded: the layer that stays keeps the vectors published with it.
    assert semantic_reset == [
        ("progress", "compiling retail (database 1 of 2)"),
        ("compile", "retail"),
        ("finish", 7, "failed"),
    ]


#: data source name -> the database its connector reports.
DATABASES = {"sales_mysql": "sales", "crm_pg": "crm"}


@pytest.fixture
def attached(
    local_store: JobStore, monkeypatch: pytest.MonkeyPatch
) -> list[tuple[str, str, int]]:
    """Sources ``sales_mysql`` and ``crm_pg`` in an accepted generation, with
    the reconciliations of the vectors after a removal recorded, not done:
    returns ``(the databases they were for, what, head generation)`` of
    each."""
    from auto_ontology.connectors import sources
    from auto_ontology.dal import reset as graph_reset

    monkeypatch.setattr(
        sources.hopsworks, "connection_string", lambda source: source["data_source"]
    )
    monkeypatch.setattr(
        sources,
        "create_connector",
        lambda name: SimpleNamespace(database_name=DATABASES[name], close=lambda: None),
    )
    seen: list[tuple[str, str, int]] = []
    monkeypatch.setattr(
        graph_reset,
        "delete_all_vectors",
        lambda name: seen.append((name, "vectors", head_generation(local_store))),
    )
    with runtime.pipeline("ingest") as run:
        for name in DATABASES:
            sources.add_source(name)
        run.publish("the sources")
    return seen


def _published(store: JobStore, *changes: Callable[[], object]) -> None:
    """Each change published as a generation of its own, as the app's writes
    are."""
    with runtime.pipeline("ingest") as run:
        for change in changes:
            change()
            run.publish("a change")


def _databases(store: JobStore) -> dict[str, tuple[bool, bool]]:
    """The head's databases: whether a source reads each, and whether it is
    pending removal."""
    db = relate.connect(str(_head_checkpoint(store)), read_only=True)
    try:
        found = db.execute(
            "MATCH (d:Database) RETURN d.name AS name, "
            "d.connection IS NOT NULL AS attached, d.removal IS NOT NULL AS pending"
        )
        return {row["name"]: (row["attached"], row["pending"]) for row in found}
    finally:
        db.close()


def test_removing_a_source_publishes_its_removal_before_its_vectors_go(
    local_store: JobStore,
    started: list[object],
    attached: list[tuple[str, str, int]],
) -> None:
    from auto_ontology.connectors import sources

    _published(local_store, lambda: sources.remove_source("sales_mysql"))
    assert _databases(local_store) == {"sales": (False, True), "crm": (True, False)}
    removed = head_generation(local_store)

    assert reset.main(["--all", "--database", "sales"]) == 0

    assert _databases(local_store) == {"crm": (True, False)}
    # Before the publication, which carries the vectors with the graph.
    assert attached == [(None, "vectors", removed)]
    assert started == []


def test_a_reset_delayed_past_the_sources_return_deletes_nothing(
    local_store: JobStore,
    started: list[object],
    attached: list[tuple[str, str, int]],
) -> None:
    from auto_ontology.connectors import sources

    _published(
        local_store,
        lambda: sources.remove_source("sales_mysql"),
        lambda: sources.add_source("sales_mysql"),
    )
    before = head_generation(local_store)

    assert reset.main(["--all", "--database", "sales"]) == 0

    assert _databases(local_store) == {"sales": (True, False), "crm": (True, False)}
    assert head_generation(local_store) == before
    assert attached == []


def test_removals_no_reset_did_are_done_by_the_next_reset(
    local_store: JobStore,
    started: list[object],
    attached: list[tuple[str, str, int]],
) -> None:
    from auto_ontology.connectors import sources

    # Accepted, and the job starts that would have followed were lost with
    # the app.
    _published(local_store, lambda: sources.remove_source("sales_mysql"))

    # A reset started for another database removes it too.
    _published(local_store, lambda: sources.add_source("sales_mysql"))
    _published(
        local_store,
        lambda: sources.remove_source("sales_mysql"),
        lambda: sources.remove_source("crm_pg"),
    )
    assert reset.main(["--all", "--database", "crm"]) == 0
    assert _databases(local_store) == {}
    assert [name for name, _, _ in attached] == [None]


# import


def test_an_import_publishes_once_with_its_vectors_reconciled_before(
    local_store: JobStore, started: list[object], monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.server.model_interchange import service

    seen: list[object] = []

    def apply(yaml_text: str, *, replace: bool) -> dict[str, Any]:
        seen.append(provenance.current())
        mark("term-a", "term-b")
        return {"created": 2}

    def embedded() -> dict[str, Any]:
        seen.append(("embedded", head_generation(local_store)))
        return {"embedded": 2}

    monkeypatch.setattr(import_model, "_read", lambda path: "yaml")
    monkeypatch.setattr(import_model, "apply_model", apply)
    monkeypatch.setattr(service, "embed_imported", embedded)

    assert import_model.main(["--file", "Resources/model.yaml"]) == 0

    assert generations(local_store) == [["term-a", "term-b"]]
    # Generation 1 is the first start's; the import is generation 2.
    assert seen == [
        (Source.IMPORT, "Resources/model.yaml"),
        ("embedded", 1),
    ]
    assert head_generation(local_store) == 2
    assert started == []


def test_an_import_that_fails_publishes_nothing(
    local_store: JobStore, started: list[object], monkeypatch: pytest.MonkeyPatch
) -> None:
    def apply(yaml_text: str, *, replace: bool) -> dict[str, Any]:
        mark("term-a")
        raise ValueError("SQL attribute 'revenue' no longer parses")

    monkeypatch.setattr(import_model, "_read", lambda path: "yaml")
    monkeypatch.setattr(import_model, "apply_model", apply)

    with pytest.raises(ValueError, match="no longer parses"):
        import_model.main(["--file", "Resources/model.yaml"])
    assert generations(local_store) == []


# the writer


def _head_checkpoint(store: JobStore) -> Path:
    head = history.head(store.lineage.store)
    return store.lineage.files.root / f"{CHECKPOINT_PREFIX}{head.id}"  # type: ignore[attr-defined]


def _schema_steps() -> list[str]:
    from auto_ontology.store import graph_schema

    found = context.graph().read(
        "MATCH (o:Ontology {id: $id}) RETURN o.schema_steps AS steps",
        {"id": graph_schema.ONTOLOGY_ID},
    )
    return list(found[0]["steps"]) if found else []


def test_the_candidate_gets_the_schema_steps_at_check_out_and_after_a_discard(
    local_store: JobStore,
) -> None:
    from auto_ontology.store import graph_schema
    from auto_ontology.store.writer import first_start

    first_start(
        local_store.lineage,
        local_store.base / "first",
        lambda db: None,
        lease_name=local_store.lease_name,
        poll_seconds=0.05,
    )
    every_step = [step.id for step in graph_schema.STEPS]

    with runtime.pipeline("ingest") as run:
        assert _schema_steps() == every_step
        mark("half a source")
        run.discard("a failed source")
        assert _schema_steps() == every_step
        assert not context.graph().read("MATCH (m:Marker) RETURN m")


def test_schema_steps_applied_at_check_out_are_published_at_once(
    local_store: JobStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The points publish only what their steps changed (finding F4), so
    steps a new release adds would otherwise wait for a change to ride
    along with; nothing but a job applies them."""
    from auto_ontology.store import graph_schema

    seed("first")
    before = head_generation(local_store)
    step = graph_schema.Step(
        "probe-1", ("CREATE INDEX probe_name IF NOT EXISTS FOR (n:Probe) ON (n.name)",)
    )
    monkeypatch.setattr(graph_schema, "STEPS", (*graph_schema.STEPS, step))

    with runtime.pipeline("ingest"):
        pass
    with runtime.pipeline("ingest"):
        pass

    assert head_generation(local_store) == before + 1
    db = relate.connect(str(_head_checkpoint(local_store)), read_only=True)
    try:
        [row] = db.execute("MATCH (o:Ontology) RETURN o.schema_steps AS steps")
        assert row["steps"][-1] == "probe-1"
    finally:
        db.close()


def test_a_job_refuses_a_system_built_with_the_earlier_layout(
    local_store: JobStore,
) -> None:
    from auto_ontology.store.errors import LegacyStoreError

    local_store.legacy_store.mkdir()
    with pytest.raises(LegacyStoreError):
        with runtime.pipeline("ingest"):
            pass


def test_a_job_started_before_the_app_refuses_an_ontology_in_rondb(
    local_store: JobStore,
) -> None:
    from auto_ontology.store.errors import LegacyStoreError
    from auto_ontology.store.testing import earlier_rondb_ontology

    with earlier_rondb_ontology():
        with pytest.raises(LegacyStoreError, match="catalog_database"):
            with runtime.pipeline("ingest"):
                pass
    # Nothing was published that the app would take for a started system.
    assert head_generation(local_store) == 0


def test_a_job_ends_by_collecting_the_store_and_copying_it_for_the_project(
    local_store: JobStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace
    from datetime import timedelta

    from auto_ontology.store import project_copy
    from auto_ontology.store.garbage import Retention

    only_the_head = replace(
        local_store,
        retention=Retention(generations=1, younger_than=timedelta(0), daily=0),
    )
    monkeypatch.setattr(runtime, "job_store", lambda: only_the_head)
    seed("first")
    seed("second")

    head = history.head(local_store.lineage.store)
    root = local_store.lineage.files.root  # type: ignore[attr-defined]
    assert [path.name for path in root.iterdir()] == [f"{CHECKPOINT_PREFIX}{head.id}"]
    copy = project_copy.latest(local_store.project_copies)
    assert copy is not None
    assert copy.name == f"{CHECKPOINT_PREFIX}{_copy_name(head)}"


def _copy_name(head: history.Head) -> str:
    from auto_ontology.store import project_copy
    from auto_ontology.store.allowlist import ALLOWLIST

    return project_copy.copy_name(head, ALLOWLIST.version)


def test_a_job_replaces_the_copy_an_earlier_system_of_the_slug_left(
    local_store: JobStore,
) -> None:
    from auto_ontology.store import project_copy

    # The rebuilt system starts at generation 1, below what the earlier one
    # had reached.
    foreign = local_store.project_copies / f"checkpoint-000000000042-v2-{'f' * 32}"
    foreign.mkdir(parents=True)

    seed("first")

    head = history.head(local_store.lineage.store)
    copy = project_copy.latest(local_store.project_copies)
    assert copy is not None
    assert copy.name == f"{CHECKPOINT_PREFIX}{_copy_name(head)}"
    assert not foreign.exists()

    # Left after the copy of this system's head was built: the next job,
    # which finds that copy, removes it.
    foreign.mkdir()
    with runtime.pipeline("ingest"):
        pass

    assert [path.name for path in local_store.project_copies.iterdir()] == [copy.name]


def test_the_threads_of_a_compile_write_through_carry(
    local_store: JobStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.semantic import pipeline

    tables = [{"id": f"t{index}", "name": f"table_{index}"} for index in range(8)]
    threads: set[str] = set()
    lock = threading.Lock()

    def process(
        table: dict[str, Any], ctx: object, *, commit_slot: Any, **_: object
    ) -> SimpleNamespace:
        with lock:
            threads.add(threading.current_thread().name)
        # Reads while other workers write, then the table's one mutation.
        cypher.read("MATCH (m:Marker) RETURN count(m) AS n")
        with commit_slot, context.graph_transaction():
            cypher.write(
                "CREATE (t:Marker {name: $name}) SET t += $prov", name=table["name"]
            )
            cypher.write(
                "MATCH (t:Marker {name: $name}) "
                "CREATE (t)-[:CONTAINS]->(c:Marker {name: $column}) SET c += $prov",
                name=table["name"],
                column=f"{table['name']}.id",
            )
        return SimpleNamespace(
            term_names=[table["name"]],
            attr_names=[],
            sql_attr_names=[],
            sql_attr_failed_terms=[],
        )

    _patch_pipeline(monkeypatch, pipeline, tables, process)

    with runtime.pipeline("compile") as run:
        operation = context.origin().gen
        assert pipeline.compile_semantic_layer("sales", domain_summary=object()) == 8
        run.publish("the tables")

    assert len(threads) > 1
    db = relate.connect(str(_head_checkpoint(local_store)), read_only=True)
    try:
        rows = db.execute(
            "MATCH (t:Marker)-[:CONTAINS]->(c:Marker) "
            "RETURN t.name AS name, t.src AS src, t.gen AS gen, c.gen AS column_gen"
        )
        found = sorted(
            (row["name"], row["src"], row["gen"], row["column_gen"]) for row in rows
        )
    finally:
        db.close()
    assert found == [(table["name"], "model", operation, operation) for table in tables]


def _patch_pipeline(
    monkeypatch: pytest.MonkeyPatch,
    pipeline: Any,
    tables: list[dict[str, Any]],
    process: Callable[..., Any],
) -> None:
    monkeypatch.setattr(pipeline, "reset_sampling_breaker", lambda database: None)
    monkeypatch.setattr(pipeline, "fetch_all_tables_without_term", lambda db: tables)
    monkeypatch.setattr(
        pipeline, "fetch_table_context", lambda table_id: {"columns": [table_id]}
    )
    monkeypatch.setattr(pipeline, "is_distinct_value_probing_enabled", lambda: False)
    monkeypatch.setattr(pipeline, "is_semantic_fk_db_query_prevented", lambda: True)
    monkeypatch.setattr(
        pipeline, "is_table_sql_attribute_extraction_enabled", lambda: False
    )
    monkeypatch.setattr(pipeline, "is_cancelled", lambda: False)
    monkeypatch.setattr(pipeline, "process_table", process)
