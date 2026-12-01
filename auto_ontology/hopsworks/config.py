# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""``ontology.yaml``: one ontology system's configuration.

The ontology factory writes the file next to the app's launcher; its shape is
the contract in HWORKS-3744_api.md section 3, at schema version 2 (plan D35):
a system's sources are feature groups, either the tables of a SQL data source,
which the ingest job mounts, or feature groups picked by name and version, or
every feature group of the feature store (``feature_groups: all``).
``tables: all`` and ``feature_groups: all`` take an ``exclude`` list of
shell-style patterns (``*``, ``?``, ``[...]``, as :func:`fnmatch.fnmatchcase`
matches them): names come in families, a staging or backup set, and an exact
name is a pattern too. :func:`load` finds it, validates it and caches it for
the process.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

import yaml

_HOPSFS_MOUNT = Path("/hopsfs")

SCHEMA_VERSION = 2

#: The catalog schema the feature groups picked by name are filed under; a
#: data source's tables are filed under the data source's name.
FEATURE_GROUPS_SCHEMA = "feature_groups"

SEMANTIC_MODES = ("FOLLOW", "PINNED")

#: Keys of schema version 1 that version 2 does not have.
_RETIRED_KEYS = ("mount_tables", "schemas", "table_regex")


@dataclass(frozen=True)
class DataSourceEntry:
    """Tables of a SQL data source, mounted as external feature groups.

    ``tables`` is ``None`` for every table the data source lists in
    ``database``, less those ``exclude`` matches, by name or as
    ``<schema>.<table>``. A table is named as the data source lists it, or as
    ``<schema or database>.<table>`` where the name alone fits several.
    ``database`` is the database to list; without it, the only one the data
    source lists, or the one holding each named table.
    """

    data_source: str
    tables: tuple[str, ...] | None
    database: str | None = None
    exclude: tuple[str, ...] = ()

    @property
    def schema(self) -> str:
        return self.data_source


@dataclass(frozen=True)
class FeatureGroupRef:
    name: str
    version: int


@dataclass(frozen=True)
class FeatureGroupsEntry:
    """Feature groups picked by name and version, or with ``feature_groups``
    ``None`` every feature group of the feature store whose name ``exclude``
    does not match.

    ``implied_by`` names the ``data_source`` entry over the project's own
    online database whose ``tables: all`` stands for ``feature_groups: all``
    where ``ontology.yaml`` has no ``feature_groups`` entry
    (:class:`~auto_ontology.hopsworks.sources_stage.SourcesStage`).
    """

    feature_groups: tuple[FeatureGroupRef, ...] | None
    exclude: tuple[str, ...] = ()
    implied_by: str | None = None

    @property
    def schema(self) -> str:
        return FEATURE_GROUPS_SCHEMA


SourceEntry = DataSourceEntry | FeatureGroupsEntry


@dataclass(frozen=True)
class SemanticProjectConfig:
    name: str
    mode: str = "FOLLOW"


@dataclass(frozen=True)
class ModelConfig:
    mode: str
    deployment: str | None = None
    model: str | None = None


@dataclass(frozen=True)
class EmbeddingConfig(ModelConfig):
    dimension: int = 2048
    request: str = "v1-prefix"


@dataclass(frozen=True)
class OntologyConfig:
    name: str
    app: str
    feature_store: str | None
    embedding: EmbeddingConfig
    #: The strong role (``REASONING``): SQL generation and compilation.
    llm: ModelConfig
    #: The cheap role (``NON_REASONING``); ``None`` gives it ``llm``.
    llm_fast: ModelConfig | None = None
    #: One entry per data source, and at most one of picked feature groups.
    sources: tuple[SourceEntry, ...] = ()
    semantic_project: SemanticProjectConfig | None = None
    jobs: dict[str, str] = field(default_factory=dict)
    pii_detection: bool = False
    distinct_value_probing: bool = True
    semantic_compilation: bool = True
    #: The cluster's Platform Intelligence model describes the features of a
    #: table when it is mounted. It is sent sample rows of the table, before
    #: personal data has been detected in it.
    describe_tables: bool = False
    #: Entity resolution may resolve columns tagged as personal data.
    entity_resolution_pii: bool = False
    #: What every feature group of this system is named after: the slug with
    #: ``_`` for ``-`` unless given.
    feature_group_stem: str = ""

    def __post_init__(self) -> None:
        if not self.feature_group_stem:
            object.__setattr__(self, "feature_group_stem", self.name.replace("-", "_"))
        if self.semantic_project is None:
            object.__setattr__(
                self,
                "semantic_project",
                SemanticProjectConfig(name=_valid_project_name(self.name)),
            )


class ConfigError(ValueError):
    """``ontology.yaml`` is missing, unreadable or does not match the contract."""


def _valid_project_name(name: str) -> str:
    valid = re.sub(r"[^a-z0-9_]+", "_", name.lower()).strip("_")
    return valid if valid[:1].isalpha() else f"s_{valid}"


def _source_entries(raw: Any) -> tuple[SourceEntry, ...]:
    """``sources`` as entries: one per data source, the picked feature groups
    of every ``feature_groups`` item in one."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ConfigError("sources must be a list")
    entries: list[SourceEntry] = []
    picked: list[FeatureGroupRef] = []
    every: tuple[str, ...] | None = None
    for item in raw:
        if not isinstance(item, dict):
            raise ConfigError(f"a source must be a mapping, not {item!r}")
        retired = sorted(set(item) & set(_RETIRED_KEYS))
        if retired:
            raise ConfigError(f"sources[].{retired[0]} is not in schema version 2")
        if ("data_source" in item) == ("feature_groups" in item):
            raise ConfigError(
                "a source names either a data_source or feature_groups, not "
                f"{sorted(item)}"
            )
        if "feature_groups" in item:
            if item["feature_groups"] == "all":
                if every is not None:
                    raise ConfigError("feature_groups: all is listed twice")
                every = _exclude(item, "feature_groups: all")
                continue
            if "exclude" in item:
                raise ConfigError("exclude goes with feature_groups: all")
            if not isinstance(item["feature_groups"], list | None):
                raise ConfigError("feature_groups must be a list or 'all'")
            for group in item["feature_groups"] or ():
                if not isinstance(group, dict) or "name" not in group:
                    raise ConfigError(f"a picked feature group needs a name: {group!r}")
                picked.append(
                    FeatureGroupRef(str(group["name"]), int(group.get("version", 1)))
                )
            continue
        name = str(item["data_source"]).strip()
        tables = item.get("tables")
        if tables == "all":
            selected = None
        elif isinstance(tables, list) and all(isinstance(t, str) for t in tables):
            selected = tuple(tables)
            if "exclude" in item:
                raise ConfigError(f"data source {name}: exclude goes with tables: all")
        else:
            raise ConfigError(f"data source {name}: tables must be a list or 'all'")
        if name == FEATURE_GROUPS_SCHEMA:
            raise ConfigError(
                f"a data source may not be called {FEATURE_GROUPS_SCHEMA!r}: "
                "the picked feature groups are filed under that name"
            )
        if any(e.schema == name for e in entries):
            raise ConfigError(f"data source {name} is listed twice")
        entries.append(
            DataSourceEntry(
                name,
                selected,
                item.get("database") or None,
                _exclude(item, f"data source {name}") if selected is None else (),
            )
        )
    if every is not None:
        if picked:
            raise ConfigError(
                "feature_groups: all takes every feature group: pick none beside it"
            )
        entries.append(FeatureGroupsEntry(None, every))
    elif picked:
        if len(set(picked)) != len(picked):
            raise ConfigError("a feature group is picked twice")
        entries.append(FeatureGroupsEntry(tuple(picked)))
    return tuple(entries)


def _exclude(item: dict[str, Any], what: str) -> tuple[str, ...]:
    found = item.get("exclude")
    if found is None:
        return ()
    if not isinstance(found, list) or not all(
        isinstance(name, str) and name.strip() for name in found
    ):
        raise ConfigError(f"{what}: exclude must be a list of names or patterns")
    return tuple(name.strip() for name in found)


def _semantic_project(raw: Any, system: str) -> SemanticProjectConfig:
    raw = raw or {}
    if not isinstance(raw, dict):
        raise ConfigError("semantic_project must be a mapping")
    mode = str(raw.get("mode") or "FOLLOW").upper()
    if mode not in SEMANTIC_MODES:
        raise ConfigError(f"semantic_project.mode must be FOLLOW or PINNED, not {mode}")
    return SemanticProjectConfig(
        name=str(raw.get("name") or _valid_project_name(system)), mode=mode
    )


def _resolve(path: str) -> Path | None:
    candidate = Path(path)
    if candidate.is_file():
        return candidate
    if not candidate.is_absolute():
        mounted = _HOPSFS_MOUNT / candidate
        if mounted.is_file():
            return mounted
    return None


def _download(path: str) -> Path:
    from auto_ontology.hopsworks.client import login

    project = login()
    target = Path(os.environ.get("TMPDIR", "/tmp")) / "ontology-config"
    target.mkdir(parents=True, exist_ok=True)
    local = project.get_dataset_api().download(path, str(target), overwrite=True)
    return Path(local)


def config_path() -> str:
    """Where the config lives: ``--config`` (via ``ONTOLOGY_CONFIG``) or ``./ontology.yaml``."""
    return os.environ.get("ONTOLOGY_CONFIG", "ontology.yaml")


def system_directory() -> Path:
    """The absolute directory of ``ontology.yaml``. The app reads
    ``./ontology.yaml`` in the system directory and a job names it by its
    project-relative path, so both resolve to the same directory under
    ``/hopsfs``."""
    path = config_path()
    located = _resolve(path) or Path(path)
    return located.resolve().parent


def graph_path() -> Path:
    """Where the earlier layout's graph job published its projection of the
    ontology in RonDB: ``relate.db`` beside ``ontology.yaml``, absolute.

    Nothing writes it any more. A system directory that holds one was built
    with the earlier layout, which the app and the jobs refuse
    (:class:`~auto_ontology.store.errors.LegacyStoreError`).
    """
    return system_directory() / "relate.db"


def store_root() -> Path:
    """The root of the system's graph store, which holds its checkpoints:
    ``relate/graph`` beside ``ontology.yaml``, absolute (plan D11)."""
    return system_directory() / "relate" / "graph"


_LLM_MODES = ("gateway", "external", "local")
#: ``deployment`` is a Python predictor deployment of the project, which
#: answers KServe ``:predict`` rather than the OpenAI API.
_EMBEDDING_MODES = (*_LLM_MODES, "deployment")


def _mode(block: dict[str, Any], key: str, modes: tuple[str, ...] = _LLM_MODES) -> str:
    mode = block["mode"]
    if mode not in modes:
        raise ConfigError(
            f"{key}.mode must be {', '.join(modes[:-1])} or {modes[-1]}, not {mode!r}"
        )
    if mode == "gateway" and not block.get("model"):
        raise ConfigError(f"{key}.model must name the model in gateway mode")
    if mode == "deployment" and not block.get("deployment"):
        raise ConfigError(
            f"{key}.deployment must name the deployment in deployment mode"
        )
    if mode == "deployment" and not block.get("dimension"):
        raise ConfigError(
            f"{key}.dimension must be the size of the deployment's vectors in "
            "deployment mode"
        )
    return mode


def _model(document: dict[str, Any], key: str) -> ModelConfig:
    block = document[key]
    if not isinstance(block, dict):
        raise ConfigError(f"{key} must be a mapping")
    return ModelConfig(
        mode=_mode(block, key),
        deployment=block.get("deployment"),
        model=block.get("model"),
    )


def parse(document: dict[str, Any]) -> OntologyConfig:
    """Validate a loaded ``ontology.yaml``. Raises :class:`ConfigError` on any mismatch."""
    try:
        if document.get("schema_version") == 1:
            raise ConfigError(
                "ontology.yaml is at schema version 1, whose sources the "
                "ontology read through its own connections; this version reads "
                "them as Hopsworks feature groups. Rebuild the system with the "
                "ontology factory."
            )
        if document.get("schema_version") != SCHEMA_VERSION:
            raise ConfigError(
                f"unsupported schema_version {document.get('schema_version')!r}"
            )
        if "mount_tables" in document:
            raise ConfigError(
                "mount_tables is not in schema version 2: every table is mounted"
            )
        # A system built while the vectors were feature groups names them
        # here; its stem is still what its entity feature groups are named
        # after.
        groups = document.get("feature_groups") or {}
        embedding = document["embedding"]
        embedding_mode = _mode(embedding, "embedding", _EMBEDDING_MODES)
        llm = _model(document, "llm")
        llm_fast = (
            _model(document, "llm_fast")
            if document.get("llm_fast") is not None
            else None
        )
        if embedding.get("request", "v1-prefix") not in ("v1-prefix", "v2-embed"):
            raise ConfigError(
                f"embedding.request {embedding['request']!r} is not v1-prefix or v2-embed"
            )
        return OntologyConfig(
            name=document["name"],
            app=document["app"],
            feature_store=document.get("feature_store"),
            embedding=EmbeddingConfig(
                mode=embedding_mode,
                deployment=embedding.get("deployment"),
                model=embedding.get("model"),
                dimension=int(embedding.get("dimension", 2048)),
                request=embedding.get("request", "v1-prefix"),
            ),
            llm=llm,
            llm_fast=llm_fast,
            sources=_source_entries(document.get("sources")),
            semantic_project=_semantic_project(
                document.get("semantic_project"), document["name"]
            ),
            jobs=dict(document.get("jobs") or {}),
            pii_detection=bool(document.get("pii_detection", False)),
            distinct_value_probing=bool(document.get("distinct_value_probing", True)),
            semantic_compilation=bool(document.get("semantic_compilation", True)),
            describe_tables=bool(document.get("describe_tables", False)),
            entity_resolution_pii=bool(document.get("entity_resolution_pii", False)),
            feature_group_stem=str(groups.get("data_objects") or "").removesuffix(
                "_data_objects"
            ),
        )
    except KeyError as missing:
        raise ConfigError(f"ontology.yaml is missing {missing}") from None


@cache
def load() -> OntologyConfig:
    """The process's config. Raises :class:`ConfigError` when it cannot be found or parsed."""
    path = config_path()
    local = _resolve(path)
    if local is None:
        try:
            local = _download(path)
        except Exception as exc:
            raise ConfigError(
                f"cannot find {path} locally, under /hopsfs, or through the dataset API: {exc}"
            ) from exc
    try:
        document = yaml.safe_load(local.read_text())
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"cannot read {local}: {exc}") from exc
    if not isinstance(document, dict):
        raise ConfigError(f"{local} does not hold a mapping")
    return parse(document)
