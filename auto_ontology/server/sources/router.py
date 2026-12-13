# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""The system's sources: what ``ontology.yaml`` names, what the catalog holds
of each, and changing them from the app.

A source is an entry of ``ontology.yaml``'s ``sources``
(:mod:`auto_ontology.hopsworks.config`), filed in the catalog as one schema
of the feature store's database. It is the tables of a Hopsworks data source,
every table of one of its databases less what ``exclude`` matches or the
tables named, which the ingest job mounts as external feature groups, filed
under the data source's name; or feature groups of the feature store, every
one less what ``exclude`` matches or those picked by name and version, filed
under ``feature_groups``.

Changing them is a Data owner's (``connection:manage``). An entry is checked
against what Hopsworks lists, as the ingest job's sources stage would select
its tables (:meth:`~auto_ontology.hopsworks.sources_stage.SourcesStage.tables`),
so that one the job would stop on is refused 422 before anything is written.
It is then written into ``ontology.yaml`` under its lock
(:mod:`~auto_ontology.hopsworks.ontology_yaml`), 409 while the file keeps
changing, 422 for one its contract refuses, and the ingest job is started,
which reads every source again and removes the schemas of the sources the
file no longer names (:mod:`auto_ontology.jobs.ingest`). A run of it that is
queued or under way read the file before the change: the answer's ``ingest``
then says that none was started, the change waits for the job's next run,
and ``POST /api/sources/ingest`` starts one. No route here writes the
catalog: until the job has run, ``GET /api/sources`` says what waits.

The system's only source is not removed, 409. The ingest job starts the
compile job only after it ingested a source, and compile publishes nothing
for a catalog without one, so the semantic layer would keep serving the
removed source's tables.

Each route is plain ``def``: FastAPI runs it on a worker thread, away from
the event loop, as the Hopsworks calls block.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from typing import Any, Literal, TypeVar

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from auto_ontology.dal.datasources import list_sources as list_catalog_sources
from auto_ontology.hopsworks.config import (
    ConfigError,
    DataSourceEntry,
    FeatureGroupRef,
    FeatureGroupsEntry,
    SourceEntry,
)
from auto_ontology.hopsworks.sources_stage import (
    SourcesStage,
    SourceStopped,
    excluded,
    record_of,
)

logger = logging.getLogger(__name__)

router = APIRouter()

INGEST = "ingest"

#: What the catalog holds of a source, against what ``ontology.yaml`` names.
INGESTED, ADDED, CHANGED, REMOVED = "ingested", "added", "changed", "removed"

Found = TypeVar("Found")


def _config() -> Any:
    from auto_ontology.hopsworks.config import current

    return current()


def _stage() -> SourcesStage:
    from auto_ontology.hopsworks.sources_stage import listing_stage

    return listing_stage()


# region Models


class FeatureGroupPick(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    version: int = Field(default=1, ge=1)


class DataSourceBody(BaseModel):
    """Tables of a Hopsworks data source."""

    model_config = ConfigDict(extra="forbid")

    data_source: str = Field(
        min_length=1, description="The data source's name in Hopsworks."
    )
    database: str | None = Field(
        default=None,
        description=(
            "The database of the data source to list. Needed with every table "
            "(`all`) where the data source lists several."
        ),
    )
    tables: Literal["all"] | list[str] = Field(
        default="all",
        description=(
            "`all` for every table of the database, or the tables' names, "
            "each as `<schema>.<table>` where the name alone fits several."
        ),
    )
    exclude: list[str] = Field(
        default_factory=list,
        description=(
            "Only with `all`: names or shell-style patterns (`tmp_*`) of the "
            "tables left out, matched against a table's name and its "
            "`<schema>.<table>`."
        ),
    )


class FeatureGroupsBody(BaseModel):
    """Feature groups of the system's feature store."""

    model_config = ConfigDict(extra="forbid")

    feature_groups: Literal["all"] | list[FeatureGroupPick] = Field(
        description="`all` for every feature group, or the ones picked."
    )
    exclude: list[str] = Field(
        default_factory=list,
        description=(
            "Only with `all`: names or shell-style patterns of the feature "
            "groups left out."
        ),
    )


class SourceRow(BaseModel):
    """A source as ``ontology.yaml`` names it or as the catalog holds it."""

    schema_: str = Field(
        alias="schema",
        description="The catalog schema: the data source's name, or `feature_groups`.",
    )
    database_name: str | None = Field(
        description="The feature store it is filed under; null until it is ingested."
    )
    tables: int = Field(description="The tables the catalog holds of it.")
    source: dict[str, Any] = Field(
        description=(
            "The entry the catalog was ingested from; for a source not "
            "ingested yet, the entry `ontology.yaml` has."
        )
    )
    configured: dict[str, Any] | None = Field(
        description=(
            "The entry `ontology.yaml` has now; null when it names the source "
            "no longer, and for the feature groups another entry stands for "
            "(`source.implied_by`)."
        )
    )
    state: Literal["ingested", "added", "changed", "removed"] = Field(
        description=(
            "`ingested`: the catalog holds what `ontology.yaml` names. "
            "`added`, `changed`, `removed`: `ontology.yaml` was changed since, "
            "and the ingest job's next run adds the source, takes its new "
            "selection in, or removes it."
        )
    )


class IngestJob(BaseModel):
    """What became of starting the ingest job."""

    started: bool = Field(description="Whether this request started a run.")
    running: bool = Field(
        description=(
            "Whether a run is queued or under way: the one started, or an "
            "earlier one, which read `ontology.yaml` before this request."
        )
    )
    error: str | None = Field(default=None, description="Why no run could be started.")


class SourcesWritten(BaseModel):
    sources: list[dict[str, Any]] = Field(
        description=(
            "The entries `ontology.yaml` has now: its data sources, then its "
            "feature groups as one entry."
        )
    )
    ingest: IngestJob


class IngestStarted(BaseModel):
    ingest: IngestJob


class AvailableTable(BaseModel):
    name: str = Field(
        description=(
            "The table as a list of tables names it: its name, or "
            "`<schema>.<table>` where the name alone fits several."
        )
    )
    schema_: str | None = Field(
        alias="schema", description="The schema of the data source that holds it."
    )
    selected: bool = Field(
        description="Whether the data source's entry in `ontology.yaml` selects it."
    )


class AvailableTables(BaseModel):
    data_source: str
    databases: list[str] = Field(description="The databases the data source lists.")
    database: str | None = Field(
        description=(
            "The database whose tables are listed: the one asked for, or the "
            "only one; null where one has to be chosen."
        )
    )
    tables: list[AvailableTable] = Field(
        description=(
            "The tables a source over the database may select, by name; none "
            "of the system's own."
        )
    )
    unlisted: list[str] = Field(
        description=(
            "The tables the data source's entry in `ontology.yaml` names that "
            "are not among `tables`: of another database, gone from the data "
            "source, or not offered to a source. An entry made of `tables` "
            "alone selects them no longer."
        )
    )


class AvailableFeatureGroup(BaseModel):
    name: str
    version: int
    kind: str = Field(description="`cached`, `stream` or `external`.")
    selected: bool = Field(
        description=(
            "Whether the `feature_groups` entry of `ontology.yaml` picks it, "
            "or with `all` does not leave its name out."
        )
    )


class AvailableFeatureGroups(BaseModel):
    feature_groups: list[AvailableFeatureGroup]


# endregion


def _listed(call: Callable[[], Found], what: str) -> Found:
    """What Hopsworks lists, or the stage selects of it: 422 with the reason
    the sources stage would stop for, 404 when Hopsworks answers that there
    is no such thing, 502 for any other failure."""
    try:
        return call()
    except SourceStopped as stopped:
        raise HTTPException(status_code=422, detail=str(stopped)) from stopped
    except Exception as error:
        status = getattr(getattr(error, "response", None), "status_code", None)
        if status in (400, 404):
            raise HTTPException(
                status_code=404, detail=f"Hopsworks lists no {what}: {error}"
            ) from error
        logger.warning("Hopsworks could not list %s", what, exc_info=True)
        raise HTTPException(
            status_code=502, detail=f"Hopsworks could not list {what}: {error}"
        ) from error


def _names(values: list[str], what: str) -> tuple[str, ...]:
    """``values`` without surrounding whitespace, each once; 422 for a blank
    one."""
    stripped = [value.strip() for value in values]
    if not all(stripped):
        raise HTTPException(status_code=422, detail=f"{what} holds an empty name")
    return tuple(dict.fromkeys(stripped))


def _entry(body: DataSourceBody | FeatureGroupsBody) -> SourceEntry:
    """``body`` as an entry of ``ontology.yaml``; 422 for one that selects
    nothing, or that excludes from a list."""
    if isinstance(body, FeatureGroupsBody):
        if body.feature_groups == "all":
            return FeatureGroupsEntry(None, _names(body.exclude, "exclude"))
        if body.exclude:
            raise HTTPException(
                status_code=422, detail="exclude goes with feature_groups: all"
            )
        picked = tuple(
            dict.fromkeys(
                FeatureGroupRef(pick.name.strip(), pick.version)
                for pick in body.feature_groups
            )
        )
        if not picked or not all(ref.name for ref in picked):
            raise HTTPException(
                status_code=422,
                detail="Pick at least one feature group by its name, or remove "
                "the source",
            )
        return FeatureGroupsEntry(picked)
    name = body.data_source.strip()
    if not name:
        raise HTTPException(status_code=422, detail="The data source has no name")
    database = (body.database or "").strip() or None
    if body.tables == "all":
        return DataSourceEntry(name, None, database, _names(body.exclude, "exclude"))
    if body.exclude:
        raise HTTPException(
            status_code=422, detail=f"data source {name}: exclude goes with tables: all"
        )
    tables = _names(body.tables, "tables")
    if not tables:
        raise HTTPException(
            status_code=422,
            detail="Choose at least one table, or remove the source",
        )
    return DataSourceEntry(name, tables, database)


def _databases(stage: SourcesStage, data_source: str) -> list[str]:
    return _listed(
        lambda: list(stage.store.databases(data_source)), f"data source {data_source}"
    )


def _in_database(entry: DataSourceEntry, databases: list[str]) -> DataSourceEntry:
    """``entry`` naming the only database its data source lists, where it
    names none: the stage selects the same tables for both, and asks
    Hopsworks for the databases once for each table of one that names
    none."""
    if entry.database is None and len(databases) == 1:
        return replace(entry, database=databases[0])
    return entry


def _check_database(
    data_source: str, database: str | None, databases: list[str]
) -> None:
    if database is not None and database not in databases:
        raise HTTPException(
            status_code=422,
            detail=f"Data source {data_source} lists no database {database}: it "
            f"lists {', '.join(databases) or 'none'}",
        )


def _check(stage: SourcesStage, entry: SourceEntry) -> None:
    """Refuse an entry the ingest job's sources stage would stop on: 404 for
    a data source Hopsworks does not list, 422 for a database it does not
    list, for every table of a data source that lists several databases with
    none named, for a table that fits none or several of its tables, and for
    a picked feature group the feature store does not have."""
    if isinstance(entry, DataSourceEntry):
        databases = _databases(stage, entry.data_source)
        _check_database(entry.data_source, entry.database, databases)
        _listed(
            lambda: stage.tables(_in_database(entry, databases)),
            f"tables of data source {entry.data_source}",
        )
        return
    if entry.feature_groups is None:
        return
    known = {
        (group.name, group.version)
        for group in _listed(stage.every_group, "feature groups")
    }
    missing = [
        f"{ref.name} version {ref.version}"
        for ref in entry.feature_groups
        if (ref.name, ref.version) not in known
    ]
    if missing:
        raise HTTPException(
            status_code=422,
            detail=f"The feature store has no feature group {', '.join(missing)}",
        )


def _update(change: Callable[[dict[str, Any]], None]) -> list[dict[str, Any]]:
    """Apply ``change`` to ``ontology.yaml`` and answer its sources as
    written; 422 for a change its contract refuses, 409 while it keeps
    changing."""
    from auto_ontology.hopsworks.ontology_yaml import (
        KeptChanging,
        source_document,
        update,
    )

    try:
        written = update(change)
    except ConfigError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except KeptChanging as error:
        raise HTTPException(
            status_code=409,
            detail=f"ontology.yaml kept changing; try again ({error})",
        ) from error
    return [source_document(entry) for entry in written.sources]


def _start_ingest() -> dict[str, Any]:
    """Start the ingest job, which reads every source of ``ontology.yaml``
    as it is now. Never raises: what kept a run from starting is the
    answer's ``error``."""
    from auto_ontology.hopsworks.jobs import (
        SetupError,
        UnknownJobError,
        start_pipeline_job,
    )

    try:
        started = start_pipeline_job(INGEST)
    except UnknownJobError:
        return {
            "started": False,
            "running": False,
            "error": "The system has no ingest job: ontology.yaml names none, or "
            "the project has none of the name it gives",
        }
    except SetupError as refused:
        return {"started": False, "running": False, "error": str(refused)}
    except Exception as error:
        logger.exception("Could not start the ingest job")
        return {
            "started": False,
            "running": False,
            "error": f"{type(error).__name__}: {error}",
        }
    # Not started with nothing raised: a run was queued or under way already.
    return {"started": started, "running": True, "error": None}


def _implied(source: dict[str, Any], entries: dict[str, SourceEntry]) -> bool:
    """Whether the catalog's ``source``, the feature groups a ``tables: all``
    over the project's online database stood for, is still stood for: the
    data source it names still takes every table."""
    by = entries.get(str(source.get("implied_by") or ""))
    return isinstance(by, DataSourceEntry) and by.tables is None


@router.get("/sources", response_model=list[SourceRow])
def list_sources() -> list[dict[str, Any]]:
    """Each source ``ontology.yaml`` names or the catalog holds: its schema,
    the feature store it is filed under, how many tables the catalog holds
    of it, the entry it was ingested from, the entry ``ontology.yaml`` has
    now and, in ``state``, whether the two agree or what the ingest job's
    next run does about it. The sources the catalog holds first, by database
    and schema, then the ones not ingested yet, in the file's order."""
    entries = {entry.schema: entry for entry in _config().sources}
    rows: list[dict[str, Any]] = []
    held: set[str] = set()
    for row in list_catalog_sources():
        held.add(row["schema"])
        entry = entries.get(row["schema"])
        if entry is not None:
            configured: dict[str, Any] | None = record_of(entry)
            state = INGESTED if configured == row["source"] else CHANGED
        else:
            configured = None
            state = INGESTED if _implied(row["source"], entries) else REMOVED
        rows.append({**row, "configured": configured, "state": state})
    for schema, entry in entries.items():
        if schema not in held:
            record = record_of(entry)
            rows.append(
                {
                    "schema": schema,
                    "database_name": None,
                    "tables": 0,
                    "source": record,
                    "configured": record,
                    "state": ADDED,
                }
            )
    return rows


@router.get("/sources/available/tables", response_model=AvailableTables)
def list_available_tables(
    data_source: str = Query(
        min_length=1, description="The data source's name in Hopsworks."
    ),
    database: str | None = Query(
        default=None, description="The database of the data source to list."
    ),
) -> dict[str, Any]:
    """The databases a Hopsworks data source lists and, of ``database`` or
    of the only one it lists, the tables a source may select, each with
    whether the data source's entry in ``ontology.yaml`` selects it now,
    and the tables that entry names beyond them.
    The system's own tables are left out and, in the project's online
    database, the tables that hold no data of the project's: an app's, an
    agent's, the platform's. 404 for a data source Hopsworks does not list,
    422 for a database it does not list, 502 when Hopsworks cannot list
    it."""
    name = data_source.strip()
    stage = _stage()
    databases = _databases(stage, name)
    wanted = (database or "").strip() or None
    _check_database(name, wanted, databases)
    if wanted is None and len(databases) == 1:
        wanted = databases[0]
    answer: dict[str, Any] = {
        "data_source": name,
        "databases": databases,
        "database": wanted,
        "tables": [],
        "unlisted": [],
    }
    if wanted is None:
        return answer
    listed = _listed(
        lambda: stage.tables(DataSourceEntry(name, None, wanted)),
        f"tables of data source {name}",
    )
    entry = next(
        (
            found
            for found in _config().sources
            if isinstance(found, DataSourceEntry) and found.data_source == name
        ),
        None,
    )
    if entry is not None and entry.database not in (None, wanted):
        entry = None
    if entry is not None:
        entry = _in_database(entry, [wanted])
    names = [table.table for table in listed]
    answer["tables"] = sorted(
        (
            {
                "name": (
                    table.table
                    if names.count(table.table) == 1
                    else f"{table.schema}.{table.table}"
                ),
                "schema": table.schema,
                "selected": entry is not None
                and stage.selects(entry, table.schema, table.table),
            }
            for table in listed
        ),
        key=lambda table: table["name"],
    )
    if entry is not None and entry.tables is not None:
        answer["unlisted"] = [
            named
            for named in entry.tables
            if not any(
                stage.selects(
                    replace(entry, tables=(named,)), table.schema, table.table
                )
                for table in listed
            )
        ]
    return answer


@router.get("/sources/available/feature-groups", response_model=AvailableFeatureGroups)
def list_available_feature_groups() -> dict[str, Any]:
    """Every feature group of the system's feature store but its spine
    groups, by name and version, each with whether the ``feature_groups``
    entry of ``ontology.yaml`` selects it now. 502 when Hopsworks cannot
    list them."""
    entry = next(
        (found for found in _config().sources if isinstance(found, FeatureGroupsEntry)),
        None,
    )
    picked = (
        set()
        if entry is None or entry.feature_groups is None
        else {(ref.name, ref.version) for ref in entry.feature_groups}
    )

    def selected(name: str, version: int) -> bool:
        if entry is None:
            return False
        if entry.feature_groups is None:
            return not excluded(entry.exclude, name)
        return (name, version) in picked

    groups = _listed(_stage().every_group, "feature groups")
    return {
        "feature_groups": [
            {
                "name": group.name,
                "version": group.version,
                "kind": group.kind,
                "selected": selected(group.name, group.version),
            }
            for group in sorted(groups, key=lambda group: (group.name, group.version))
        ]
    }


@router.post("/sources", response_model=SourcesWritten)
def add_source(body: DataSourceBody | FeatureGroupsBody) -> dict[str, Any]:
    """Add a source to ``ontology.yaml`` and start the ingest job, which
    mounts each table of a data source as an external feature group,
    creating the data source's Trino catalog when the project has none, and
    files the source's tables in the catalog; the compile job follows it
    while semantic compilation is switched on. Answers the entries the file
    has now, and whether an ingest run was started. 404 for a data source
    Hopsworks does not list; 409 for a source the file names already, whose
    tables ``PUT /api/sources`` changes, and while the file keeps changing;
    422 for a database or a table the data source does not list, a table
    name that fits several, every table of a data source that lists several
    databases with none named, a feature group the feature store does not
    have, and an entry the file's contract refuses."""
    from auto_ontology.hopsworks.ontology_yaml import source_schemas, with_source

    entry = _entry(body)
    _check(_stage(), entry)

    def change(document: dict[str, Any]) -> None:
        if entry.schema in source_schemas(document):
            raise HTTPException(
                status_code=409,
                detail=f"ontology.yaml already names the source {entry.schema}: "
                "change its tables instead",
            )
        with_source(document, entry)

    return {"sources": _update(change), "ingest": _start_ingest()}


@router.put("/sources", response_model=SourcesWritten)
def change_source(body: DataSourceBody | FeatureGroupsBody) -> dict[str, Any]:
    """Replace the entry of a source ``ontology.yaml`` names, the data
    source of the body's name or the feature groups, with the body: its
    database, its tables and what it leaves out. The ingest job is started.
    A table the new entry selects is added to the catalog as in
    ``POST /api/sources``. A table it selects no longer is deleted from the
    catalog with its columns, their descriptions, tags and entity columns;
    the Terms and column attributes compiled for it stay in the ontology
    without it, and its feature group stays in Hopsworks. Answers the
    entries the file has now, and whether an ingest run was started. 404
    for a source the file does not name, or a data source Hopsworks does
    not list; 409 while the file keeps changing; 422 as
    ``POST /api/sources``, and for an entry that selects nothing, since
    ``DELETE /api/sources`` removes a source."""
    from auto_ontology.hopsworks.ontology_yaml import source_schemas, with_source

    entry = _entry(body)
    if entry.schema not in {found.schema for found in _config().sources}:
        raise HTTPException(
            status_code=404, detail=f"ontology.yaml names no source {entry.schema}"
        )
    _check(_stage(), entry)

    def change(document: dict[str, Any]) -> None:
        if entry.schema not in source_schemas(document):
            raise HTTPException(
                status_code=404, detail=f"ontology.yaml names no source {entry.schema}"
            )
        with_source(document, entry)

    return {"sources": _update(change), "ingest": _start_ingest()}


@router.delete("/sources", response_model=SourcesWritten)
def remove_source(
    schema: str = Query(
        min_length=1,
        description=(
            "The source's catalog schema: the data source's name, or `feature_groups`."
        ),
    ),
) -> dict[str, Any]:
    """Remove a source from ``ontology.yaml`` and start the ingest job,
    which removes its schema from the catalog: its tables and columns with
    their descriptions, tags and entity columns, its Term families, the
    column attributes of its tables, and the Terms only its tables
    represent; a Term a table of another source represents stays. The
    feature groups a data source over the project's online database stood
    for (``source.implied_by``) go with it. Nothing is deleted in
    Hopsworks. The compile job, which follows the ingest while semantic
    compilation is switched on, publishes the semantic layer's generated
    definitions again without the tables. Answers the entries the file has
    now, and whether an ingest run was started. 404 for a source the file
    does not name; 409 for its only source, which is not removed, and
    while the file keeps changing."""
    from auto_ontology.hopsworks.ontology_yaml import source_schemas, without_source

    wanted = schema.strip()

    def change(document: dict[str, Any]) -> None:
        schemas = source_schemas(document)
        if wanted not in schemas:
            raise HTTPException(
                status_code=404, detail=f"ontology.yaml names no source {wanted}"
            )
        if len(schemas) == 1:
            raise HTTPException(
                status_code=409,
                detail=f"{wanted} is the system's only source and is not removed: "
                "nothing would be compiled for an empty catalog, and the "
                "semantic layer would keep serving its tables. Add another "
                "source first.",
            )
        without_source(document, wanted)

    return {"sources": _update(change), "ingest": _start_ingest()}


@router.post("/sources/ingest", response_model=IngestStarted)
def run_ingest() -> dict[str, Any]:
    """Start the ingest job now, so that the sources ``ontology.yaml`` names
    are taken in without waiting for its next scheduled run. Nothing is
    started while a run of it is queued or under way, or for a job under
    its name that is not this system's: the answer says which."""
    return {"ingest": _start_ingest()}
