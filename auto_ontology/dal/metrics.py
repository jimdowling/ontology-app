# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""The system's semantic project in the graph (plans D40 and D41): what its
generator reads, and the mirror of the build the semantic layer serves.

The mirror is by reference: ``Table.semantic_model`` names the semantic
model over a feature group, ``Column.dimension`` the group-by over a column,
and a ``Metric`` node each metric, with a ``READS`` relationship to each
table and column it reads. The digest of the build it was written from and
the build's id are on the ``Ontology`` node, so that a build whose
definitions did not change is not written again.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from auto_ontology.dal.pii import fetch_pii_column_ids
from auto_ontology.store import cypher, graph_schema
from auto_ontology.store.context import graph_transaction

_TABLES = (
    "MATCH (d:Database {name: $database_name})\n"
    "MATCH (d)-[:CONTAINS]->(s:Schema)\n"
    "MATCH (s)-[:CONTAINS]->(t:Table)\n"
    "WITH t WHERE t.feature_group IS NOT NULL\n"
)
_COLUMNS = _TABLES + "MATCH (t)-[:CONTAINS]->(c:Column)\n"
_METRIC = graph_schema.node(graph_schema.METRIC)
_DIMENSION = "dimension"


def fetch_semantic_tables(database_name: str) -> list[dict[str, Any]]:
    """The feature groups of *database_name* as the semantic project's
    generator reads them, by table name.

    Each row has the table's ``id``, ``name``, ``feature_group``,
    ``feature_group_version``, ``feature_group_id``, ``feature_store``,
    ``pk``, ``description``, its Term's ``term`` and ``term_description``
    (the lowest-id Term it represents), and ``columns``: ``id``, ``name``,
    ``data_type``, ``ordinal_position``, ``description``, ``source_column``,
    ``sample_values``, ``pii`` (tagged ``PII``), and ``attribute`` and
    ``attribute_description`` (the attribute of its table's Term it has,
    else its lowest-id one), by position, name and id.
    """
    tables = cypher.read(
        _TABLES
        + "RETURN t.id AS id, t.name AS name, t.feature_group AS feature_group,\n"
        "  t.feature_group_version AS feature_group_version,\n"
        "  t.feature_group_id AS feature_group_id, t.feature_store AS feature_store,\n"
        "  t.pk AS pk, t.description AS description\n"
        "ORDER BY name, id",
        database_name=database_name,
    )
    terms: dict[str, Mapping[str, Any]] = {}
    for row in cypher.read(
        _TABLES + "MATCH (t)-[:REPRESENTS]->(m:Term)\n"
        "RETURN t.id AS table_id, m.id AS id, m.name AS name,\n"
        "  m.description AS description\n"
        "ORDER BY id",
        database_name=database_name,
    ):
        terms.setdefault(row["table_id"], row)
    columns = cypher.read(
        _COLUMNS + "RETURN t.id AS table_id, c.id AS id, c.name AS name,\n"
        "  c.data_type AS data_type, c.ordinal_position AS ordinal_position,\n"
        "  c.description AS description, c.source_column AS source_column,\n"
        "  c.sample_values AS sample_values",
        database_name=database_name,
    )
    attributes: dict[str, list[Mapping[str, Any]]] = {}
    for row in cypher.read(
        _COLUMNS + "MATCH (c)-[:HAS_ATTRIBUTE]->(a:ColumnAttribute)\n"
        "RETURN c.id AS column_id, a.id AS id, a.name AS name,\n"
        "  a.description AS description, a.term_name AS term_name\n"
        "ORDER BY id",
        database_name=database_name,
    ):
        attributes.setdefault(row["column_id"], []).append(row)
    personal = set(fetch_pii_column_ids([row["id"] for row in columns]))
    by_table: dict[str, list[dict[str, Any]]] = {}
    for column in columns:
        term = terms.get(column["table_id"]) or {}
        found = attributes.get(column["id"]) or []
        attribute = next(
            (a for a in found if a["term_name"] == term.get("name")),
            found[0] if found else {},
        )
        by_table.setdefault(column.pop("table_id"), []).append(
            {
                **column,
                "pii": column["id"] in personal,
                "attribute": attribute.get("name"),
                "attribute_description": attribute.get("description"),
            }
        )
    for table in tables:
        term = terms.get(table["id"]) or {}
        table["term"] = term.get("name")
        table["term_description"] = term.get("description")
        table["columns"] = sorted(
            by_table.get(table["id"], []),
            key=lambda c: (
                c["ordinal_position"] is None,
                c["ordinal_position"] or 0,
                c["name"],
                c["id"],
            ),
        )
    return tables


def semantic_mirror_state() -> dict[str, Any]:
    """``digest`` and ``build_id`` of the build the graph mirrors, each
    ``None`` before the first mirror."""
    found = cypher.read(
        "MATCH (o:Ontology {id: $id})\n"
        f"RETURN o.{graph_schema.SEMANTIC_DIGEST} AS digest,\n"
        f"  o.{graph_schema.SEMANTIC_BUILD} AS build_id",
        id=graph_schema.ONTOLOGY_ID,
    )
    return dict(found[0]) if found else {"digest": None, "build_id": None}


@dataclass(frozen=True)
class MirroredMetric:
    """A metric as the mirror writes it."""

    name: str
    label: str | None
    description: str | None
    type: str
    origin: str
    fingerprint: str
    #: ``(feature group id, None)`` for each semantic model it reads, and
    #: ``(feature group id, feature)`` for each column.
    reads: tuple[tuple[int, str | None], ...] = ()


@dataclass(frozen=True)
class MirrorWrite:
    """What a mirror changed: the ids of the metrics it wrote or changed, and
    of those it removed."""

    changed: tuple[str, ...]
    removed: tuple[str, ...]


def replace_semantic_mirror(
    *,
    build_id: int,
    digest: str,
    semantic_models: Mapping[int, str],
    dimensions: Mapping[tuple[int, str], str],
    metrics: Sequence[MirroredMetric],
) -> MirrorWrite:
    """Make the graph mirror the build ``build_id`` whose definitions have
    ``digest``: ``semantic_models`` by feature group id, ``dimensions`` by
    feature group id and feature (matched whatever the case), and
    ``metrics``. What the graph mirrored before and the build no longer
    defines is removed. A feature group or a feature the graph does not
    hold is passed over. One transaction; a property or relationship that
    does not change is not written.
    """
    with graph_transaction():
        tables = {
            int(row["feature_group_id"]): row
            for row in cypher.read(
                "MATCH (t:Table) WHERE t.feature_group_id IS NOT NULL\n"
                "RETURN t.id AS id, t.feature_group_id AS feature_group_id,\n"
                "  t.semantic_model AS semantic_model"
            )
        }
        _set_property(
            "Table",
            "semantic_model",
            {
                row["id"]: semantic_models.get(group)
                for group, row in tables.items()
                if row["semantic_model"] is not None or group in semantic_models
            },
        )
        columns = _columns_of(tables)
        wanted = {
            columns[(group, feature.lower())]["id"]: name
            for (group, feature), name in dimensions.items()
            if (group, feature.lower()) in columns
        }
        _set_property(
            "Column",
            _DIMENSION,
            {
                row["id"]: wanted.get(row["id"])
                for row in columns.values()
                if row[_DIMENSION] is not None or row["id"] in wanted
            },
        )
        changed, removed = _write_metrics(build_id, metrics, tables, columns)
        cypher.write(
            "MERGE (o:Ontology {id: $id})\n"
            f"SET o.{graph_schema.SEMANTIC_DIGEST} = $digest,\n"
            f"  o.{graph_schema.SEMANTIC_BUILD} = $build_id",
            id=graph_schema.ONTOLOGY_ID,
            digest=digest,
            build_id=build_id,
        )
    return MirrorWrite(tuple(changed), tuple(removed))


def _columns_of(
    tables: Mapping[int, Mapping[str, Any]],
) -> dict[tuple[int, str], dict[str, Any]]:
    """The columns of ``tables``, by feature group id and lower-cased name."""
    group_of = {row["id"]: group for group, row in tables.items()}
    found: dict[tuple[int, str], dict[str, Any]] = {}
    for row in cypher.read_rows(
        "UNWIND $rows AS table_id\n"
        "MATCH (t:Table) WHERE t.id = table_id\n"
        "MATCH (t)-[:CONTAINS]->(c:Column)\n"
        f"RETURN t.id AS table_id, c.id AS id, c.name AS name, c.{_DIMENSION} AS {_DIMENSION}",
        sorted(group_of),
    ):
        key = (group_of[row["table_id"]], str(row["name"]).lower())
        found.setdefault(key, row)
    return found


def _set_property(label: str, name: str, values: Mapping[str, str | None]) -> None:
    """Set ``name`` of each ``label`` node by id, or remove it for ``None``."""
    rows = [{"id": node_id, "value": value} for node_id, value in values.items()]
    cypher.write_rows(
        "UNWIND $rows AS row\n"
        f"MATCH (n:{label}) WHERE n.id = row.id\n"
        + cypher.changing("n", f"SET n.{name} = row.value"),
        rows,
    )


def _write_metrics(
    build_id: int,
    metrics: Sequence[MirroredMetric],
    tables: Mapping[int, Mapping[str, Any]],
    columns: Mapping[tuple[int, str], Mapping[str, Any]],
) -> tuple[list[str], list[str]]:
    stored = {
        row["name"]: row
        for row in cypher.read(
            "MATCH (m:Metric)\n"
            "RETURN m.id AS id, m.name AS name, m.label AS label,\n"
            "  m.description AS description, m.type AS type, m.origin AS origin,\n"
            "  m.fingerprint AS fingerprint"
        )
    }
    keep = {metric.name for metric in metrics}
    removed = [row["id"] for name, row in stored.items() if name not in keep]
    cypher.delete_nodes(graph_schema.METRIC, removed)
    changed: list[str] = []
    ids: dict[str, str] = {}
    for metric in metrics:
        values = {
            "name": metric.name,
            "label": metric.label,
            "description": metric.description,
            "type": metric.type,
            "origin": metric.origin,
            "fingerprint": metric.fingerprint,
        }
        before = stored.get(metric.name)
        ids[metric.name] = cypher.merge_node(
            _METRIC, {**values, "build_id": build_id}, {**values, "build_id": build_id}
        )
        if before is None or any(before.get(k) != v for k, v in values.items()):
            changed.append(ids[metric.name])
    wanted: set[tuple[str, str, str]] = set()
    for metric in metrics:
        for group, feature in metric.reads:
            if feature is None:
                table = tables.get(group)
                if table is not None:
                    wanted.add((ids[metric.name], "Table", table["id"]))
                continue
            column = columns.get((group, feature.lower()))
            if column is not None:
                wanted.add((ids[metric.name], "Column", column["id"]))
    existing = {
        (row["metric"], label, row["target"])
        for label in ("Table", "Column")
        for row in cypher.read(
            f"MATCH (m:Metric)-[:{graph_schema.READS}]->(x:{label})\n"
            "RETURN m.id AS metric, x.id AS target"
        )
    }
    for metric_id, label, target in sorted(existing - wanted):
        cypher.write(
            "MATCH (m:Metric) WHERE m.id = $metric\n"
            f"MATCH (m)-[r:{graph_schema.READS}]->(x:{label}) WHERE x.id = $target\n"
            "DELETE r",
            metric=metric_id,
            target=target,
        )
    for label in ("Table", "Column"):
        cypher.write_rows(
            "UNWIND $rows AS row\n"
            "MATCH (m:Metric) WHERE m.id = row.metric\n"
            f"MATCH (x:{label}) WHERE x.id = row.target\n"
            f"CREATE (m)-[r:{graph_schema.READS}]->(x) SET r += $prov",
            [
                {"metric": metric_id, "target": target}
                for metric_id, found, target in sorted(wanted - existing)
                if found == label
            ],
        )
    changed += sorted(
        {metric for metric, _, _ in (wanted ^ existing)} - set(changed) - set(removed)
    )
    return changed, removed


def fetch_metrics() -> list[dict[str, Any]]:
    """Every mirrored metric by name: ``id``, ``name``, ``label``,
    ``description``, ``type``, ``origin``, ``build_id``, ``fingerprint``,
    and what it ``reads``: the ids of its tables and columns, sorted."""
    reads: dict[str, list[str]] = {}
    for row in cypher.read(
        f"MATCH (m:Metric)-[:{graph_schema.READS}]->(x)\n"
        "RETURN m.id AS metric, x.id AS target"
    ):
        reads.setdefault(row["metric"], []).append(row["target"])
    return [
        {**row, "reads": sorted(reads.get(row["id"], []))}
        for row in cypher.read(
            "MATCH (m:Metric)\n"
            "RETURN m.id AS id, m.name AS name, m.label AS label,\n"
            "  m.description AS description, m.type AS type, m.origin AS origin,\n"
            "  m.build_id AS build_id, m.fingerprint AS fingerprint\n"
            "ORDER BY name"
        )
    ]
