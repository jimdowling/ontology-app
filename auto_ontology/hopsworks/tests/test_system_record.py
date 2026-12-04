# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""The catalogs and mounts ``system.yaml`` records (plan D49)."""

from __future__ import annotations

from pathlib import Path
from typing import get_type_hints

import pytest
import yaml

from auto_ontology.hopsworks.sources_stage import Record
from auto_ontology.hopsworks.system_record import SystemRecord


def test_catalogs_and_mounts_are_recorded_and_created_stays_created(
    tmp_path: Path,
) -> None:
    (tmp_path / "system.yaml").write_text(
        yaml.safe_dump({"system": {"name": "sales-ontology"}, "app": {"name": "x"}})
    )
    record = SystemRecord(tmp_path)
    record.catalog("ontmount__sales_mysql", "sales_mysql", True)
    record.mount("sales_orders", 1, 1043, "sales_mysql", "ontmount.sales_orders", True)
    record.mount("legacy", 3, 7, "sales_mysql", "ontmount.legacy", False)
    # A later run finds what an earlier one created.
    record.catalog("ontmount__sales_mysql", "sales_mysql", False)
    record.mount("sales_orders", 1, 1043, "sales_mysql", "ontmount.sales_orders", False)

    doc = yaml.safe_load((tmp_path / "system.yaml").read_text())
    assert doc["system"] == {"name": "sales-ontology"}
    assert doc["sources"] == {
        "catalogs": [
            {
                "catalog": "ontmount__sales_mysql",
                "data_source": "sales_mysql",
                "created": True,
            }
        ],
        "mounts": [
            {
                "feature_group": "sales_orders",
                "version": 1,
                "id": 1043,
                "data_source": "sales_mysql",
                "table": "ontmount.sales_orders",
                "created": True,
            },
            {
                "feature_group": "legacy",
                "version": 3,
                "id": 7,
                "data_source": "sales_mysql",
                "table": "ontmount.legacy",
                "created": False,
            },
        ],
    }
    assert record.created_mounts() == {("sales_orders", 1): 1043}
    assert not list(tmp_path.glob(".system.yaml*"))


def test_a_mount_recorded_under_another_id_is_no_longer_created(
    tmp_path: Path,
) -> None:
    (tmp_path / "system.yaml").write_text("name: sales\n")
    record = SystemRecord(tmp_path)
    record.mount("sales_orders", 1, 1043, "sales_mysql", "ontmount.sales_orders", True)
    # The group was replaced under its name and version, and found again.
    record.mount("sales_orders", 1, 2077, "sales_mysql", "ontmount.sales_orders", False)

    [mount] = yaml.safe_load((tmp_path / "system.yaml").read_text())["sources"][
        "mounts"
    ]
    assert (mount["id"], mount["created"]) == (2077, False)
    assert record.created_mounts() == {}


def test_a_system_without_its_system_yaml_records_nothing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    record = SystemRecord(tmp_path)
    record.catalog("c", "d", True)
    record.mount("f", 1, 1, "d", "t", True)
    assert record.created_mounts() == {}
    assert not (tmp_path / "system.yaml").exists()
    assert caplog.text.count("are not recorded") == 1


def test_the_semantic_project_is_recorded_by_its_id_and_root(tmp_path: Path) -> None:
    (tmp_path / "system.yaml").write_text("name: sales\nsources: {}\n")
    record = SystemRecord(tmp_path)
    root = "Resources/ontology/sales/semantic"

    record.record_semantic_project(2052, "sales_ontology", root, True)
    record.record_semantic_project(2052, "sales_ontology", root, False)
    assert record.semantic_project() == {
        "id": 2052,
        "name": "sales_ontology",
        "root": root,
        "created": True,
    }
    # Another project under the same name, found rather than created.
    record.record_semantic_project(2077, "sales_ontology", root, False)
    assert record.semantic_project()["created"] is False
    assert yaml.safe_load((tmp_path / "system.yaml").read_text())["name"] == "sales"


def test_without_its_system_yaml_no_semantic_project_is_recorded(
    tmp_path: Path,
) -> None:
    record = SystemRecord(tmp_path)
    record.record_semantic_project(1, "p", "Resources/ontology/p/semantic", True)
    assert record.semantic_project() is None
    assert not (tmp_path / "system.yaml").exists()


@pytest.mark.parametrize(
    "name", ["created_mounts", "recorded_mounts", "catalog", "mount"]
)
def test_the_record_is_what_the_sources_stage_takes_it_for(name: str) -> None:
    assert get_type_hints(getattr(SystemRecord, name)) == get_type_hints(
        getattr(Record, name)
    )
