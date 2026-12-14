# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""The schema steps under a table prefix, in a process of its own: the schema
reads ``ONTOLOGY_TABLE_PREFIX`` once, at import, and the test session's tables
have none.

    ONTOLOGY_TABLE_PREFIX=<prefix> python -m auto_ontology.dal.tests.prefixed_migration <ddl> [<step id>]

Migrates the database ``MYSQL_*`` names through ``<ddl>``: ``direct``, or
``app`` for :class:`~auto_ontology.dal.migrations.AppTablesDDL` over a
stand-in of the Hopsworks app that runs what the platform runs. The step
named is refused, as the platform refused one. Prints, as one line of JSON,
the steps the run applied (null when it failed), its error, the steps
``schema_version`` holds after it, the command history's columns and check
constraints, the columns of the documents' requests with their types, and
why reading those requests fails, null when it does not.
"""

from __future__ import annotations

import json
import sys
from typing import Any

from auto_ontology.dal import migrations
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store


class _Platform:
    """A Hopsworks app's tables API: it refuses a table without the app's
    prefix and runs a definition or an alteration as it is given."""

    def __init__(self) -> None:
        self._direct = migrations.DirectDDL()

    def _require_prefix(self, name: str) -> None:
        if not name.startswith(s.TABLE_PREFIX):
            raise ValueError(f"{name} does not start with {s.TABLE_PREFIX}")

    def create_table(self, name: str, definition: str, in_memory: bool = False) -> str:
        self._require_prefix(name)
        self._direct.create_table(name, definition)
        return name

    def alter_table(self, name: str, alteration: str) -> None:
        self._require_prefix(name)
        self._direct.alter_table(name, alteration)

    def get_table(self, name: str) -> dict[str, Any]:
        return {"name": name, "in_memory": True, "on_disk": False}


class _Refusing:
    def __init__(self, ddl: migrations.DDL, step: migrations.Step) -> None:
        self._ddl = ddl
        self._step = step

    def _refuse(self, name: str, sql: str) -> None:
        if (name, sql) == (self._step.table, self._step.sql):
            raise RuntimeError(f"refused {self._step.id}")

    def create_table(self, name: str, definition: str) -> None:
        self._refuse(name, definition)
        self._ddl.create_table(name, definition)

    def alter_table(self, name: str, alteration: str) -> None:
        self._refuse(name, alteration)
        self._ddl.alter_table(name, alteration)


def _command_history(column: str, table: str, where: str = "") -> list[str]:
    rows = store().query_read(
        f"SELECT {column} AS name FROM information_schema.{table} "
        f"WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :name{where}",
        {"name": s.command_history.name},
    )
    return sorted(row["name"] for row in rows)


def _requests_columns() -> dict[str, str]:
    rows = store().query_read(
        "SELECT COLUMN_NAME AS name, COLUMN_TYPE AS type "
        "FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :name",
        {"name": s.document_requests.name},
    )
    return {row["name"]: str(row["type"]) for row in rows}


def _requests_error() -> str | None:
    from auto_ontology.dal import document_requests

    try:
        document_requests.requests()
    except Exception as failure:
        return str(failure)
    return None


def main(ddl_name: str, refused: str | None = None) -> dict[str, Any]:
    ddl: migrations.DDL = (
        migrations.AppTablesDDL(_Platform())
        if ddl_name == "app"
        else migrations.DirectDDL()
    )
    if refused is not None:
        [step] = [step for step in migrations.steps() if step.id == refused]
        ddl = _Refusing(ddl, step)
    applied: list[str] | None = None
    error = None
    try:
        applied = migrations.migrate(ddl)
    except Exception as failure:
        error = str(failure)
    return {
        "applied": applied,
        "error": error,
        "recorded": sorted(migrations.applied_steps()),
        "columns": _command_history("COLUMN_NAME", "COLUMNS"),
        "checks": _command_history(
            "CONSTRAINT_NAME",
            "TABLE_CONSTRAINTS",
            " AND CONSTRAINT_TYPE = 'CHECK'",
        ),
        "requests_columns": _requests_columns(),
        "requests_error": _requests_error(),
    }


if __name__ == "__main__":
    print(json.dumps(main(*sys.argv[1:])))
