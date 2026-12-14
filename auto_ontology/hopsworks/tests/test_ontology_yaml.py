# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The running app's changes to ``ontology.yaml``: under its lock, checked
against the contract, and renamed only over the version read."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from auto_ontology.hopsworks import config, ontology_yaml, system_record
from auto_ontology.hopsworks.config import (
    ConfigError,
    DataSourceEntry,
    DocumentsEntry,
    FeatureGroupRef,
    FeatureGroupsEntry,
)
from auto_ontology.hopsworks.ontology_yaml import (
    KeptChanging,
    entry_document,
    source_document,
    source_schemas,
    with_source,
    without_source,
)
from auto_ontology.hopsworks.tests.system_files import system_directory
from auto_ontology.hopsworks.tests.test_config import DOCUMENT

GLOSSARY = {"path": "Resources/wwi_documents/wwi_glossary.pdf", "kinds": ["glossary"]}


def _add(document: dict) -> None:
    document["documents"] = [*(document.get("documents") or []), GLOSSARY]


def test_a_change_is_written_and_read_as_it_is_now(tmp_path, monkeypatch) -> None:
    directory = system_directory(tmp_path, monkeypatch)
    assert config.current().documents == ()

    written = ontology_yaml.update(_add)

    assert [entry.path for entry in written.documents] == [GLOSSARY["path"]]
    stored = yaml.safe_load((directory / "ontology.yaml").read_text())
    assert stored["documents"] == [GLOSSARY]
    assert config.current().documents == written.documents
    assert not (directory / ontology_yaml.LOCK).exists()
    assert sorted(p.name for p in directory.iterdir()) == [
        "ontology.yaml",
        "system.yaml",
    ]


def test_a_change_the_contract_refuses_writes_nothing(tmp_path, monkeypatch) -> None:
    directory = system_directory(tmp_path, monkeypatch)
    before = (directory / "ontology.yaml").read_text()

    def mixed(document: dict) -> None:
        document["documents"] = [{"path": "Resources/x", "kinds": ["other", "guide"]}]

    with pytest.raises(ConfigError, match="other stands alone"):
        ontology_yaml.update(mixed)
    assert (directory / "ontology.yaml").read_text() == before


def test_a_file_that_keeps_changing_or_a_held_lock_is_refused(
    tmp_path, monkeypatch
) -> None:
    directory = system_directory(tmp_path, monkeypatch)
    path = directory / "ontology.yaml"
    reads: list[int] = []

    def changing(found: Path) -> str:
        reads.append(1)
        return path.read_text() + f"# read {len(reads)}\n"

    monkeypatch.setattr(ontology_yaml, "text", changing)
    before = path.read_text()
    with pytest.raises(KeptChanging, match="kept changing"):
        ontology_yaml.update(_add)
    assert path.read_text() == before

    monkeypatch.undo()
    directory = system_directory(tmp_path / "held", monkeypatch)
    (directory / ontology_yaml.LOCK).write_text("another writer")
    monkeypatch.setattr(system_record, "_STALE_WRITE_LOCK", 3600.0)
    monkeypatch.setattr(
        system_record.time, "monotonic", iter(range(0, 10_000, 20)).__next__
    )
    with pytest.raises(KeptChanging, match="held by another writer"):
        ontology_yaml.update(_add)


def test_an_entry_is_written_without_its_defaults() -> None:
    assert entry_document(DocumentsEntry("Resources/a", ("other",))) == {
        "path": "Resources/a",
        "kinds": ["other"],
    }
    assert entry_document(
        DocumentsEntry(
            "Resources/b",
            ("glossary", "guide"),
            ("*.pdf",),
            ("*draft*",),
            "en",
            True,
            ("orders",),
            recursive=False,
            removed=("wwi_old.pdf",),
            added_by="curator",
        )
    ) == {
        "path": "Resources/b",
        "kinds": ["glossary", "guide"],
        "include": ["*.pdf"],
        "exclude": ["*draft*"],
        "recursive": False,
        "language": "en",
        "scan": True,
        "role_addresses": ["orders"],
        "removed": ["wwi_old.pdf"],
        "added_by": "curator",
    }


def test_a_source_is_written_without_its_defaults_and_read_back_as_given() -> None:
    entries = (
        DataSourceEntry("sales_mysql", ("orders", "sales.order_lines")),
        DataSourceEntry("crm_pg", None, "crm", ("tmp_*",)),
        FeatureGroupsEntry((FeatureGroupRef("web_events", 2),)),
    )

    documents = [source_document(entry) for entry in entries]

    assert documents == [
        {"data_source": "sales_mysql", "tables": ["orders", "sales.order_lines"]},
        {
            "data_source": "crm_pg",
            "database": "crm",
            "tables": "all",
            "exclude": ["tmp_*"],
        },
        {"feature_groups": [{"name": "web_events", "version": 2}]},
    ]
    assert source_document(FeatureGroupsEntry(None)) == {"feature_groups": "all"}
    assert source_document(FeatureGroupsEntry(None, ("scratch",))) == {
        "feature_groups": "all",
        "exclude": ["scratch"],
    }
    assert config.parse({**DOCUMENT, "sources": documents}).sources == entries


def test_a_source_takes_the_place_of_every_item_filed_under_its_schema() -> None:
    document = {
        "sources": [
            {"feature_groups": [{"name": "web_events", "version": 2}]},
            {"data_source": " sales_mysql ", "tables": "all"},
            {"feature_groups": [{"name": "clicks"}]},
        ]
    }
    assert source_schemas(document) == ["feature_groups", "sales_mysql"]

    with_source(document, FeatureGroupsEntry(None))
    with_source(document, DataSourceEntry("sales_mysql", ("orders",)))
    with_source(document, DataSourceEntry("crm_pg", None, "crm"))

    assert document["sources"] == [
        {"feature_groups": "all"},
        {"data_source": "sales_mysql", "tables": ["orders"]},
        {"data_source": "crm_pg", "database": "crm", "tables": "all"},
    ]

    without_source(document, "feature_groups")
    without_source(document, "hr_oracle")

    assert source_schemas(document) == ["sales_mysql", "crm_pg"]
