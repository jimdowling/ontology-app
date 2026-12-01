# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""The catalogs and mounts ``system.yaml`` records (plan D49)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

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
    assert record.created_mounts() == {("sales_orders", 1)}
    assert not list(tmp_path.glob(".system.yaml*"))


def test_a_system_without_its_system_yaml_records_nothing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    record = SystemRecord(tmp_path)
    record.catalog("c", "d", True)
    record.mount("f", 1, 1, "d", "t", True)
    assert record.created_mounts() == set()
    assert not (tmp_path / "system.yaml").exists()
    assert caplog.text.count("are not recorded") == 1
