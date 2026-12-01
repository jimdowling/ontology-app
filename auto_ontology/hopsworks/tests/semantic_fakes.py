# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Shared fakes of the semantic layer side (plan D48): the wwi example's
schema as the ontology holds it after compile, a strong model that proposes
the wwi measures, and a semantic project of the ``hopsworks`` client.

:class:`FakeSemanticProject` stores definition files with sha256 ETags,
answers a validation and a compile with what its ``check`` makes of the
files, keeps builds, serves the newest valid build in ``FOLLOW`` and the
promoted one in ``PINNED``, and gives each valid build an artifact. It
parses no YAML of its own beyond what the artifact needs; whether the
semantic layer accepts a definition is the business of the loadtests.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import yaml

from auto_ontology.hopsworks import semantic_generate as g

C = g.SourceColumn


def _table(
    name: str,
    term: str,
    key: str,
    columns: list[g.SourceColumn],
    **more: Any,
) -> g.SourceTable:
    return g.SourceTable(
        name, 1, (C(key, "int"), *columns), primary_key=(key,), term=term, **more
    )


def wwi_schema() -> g.Schema:
    """The seven feature groups of the wwi example (spike S1, ``fgs.json``),
    with the column attributes compile gives them and the semantic foreign
    keys it finds."""
    return g.Schema(
        tables=(
            _table(
                "sales_orders",
                "Sales Order",
                "order_id",
                [
                    C("customer_id", "int"),
                    C("order_date", "date", "Order Date", "When it was ordered."),
                    C("salesperson", "string", "Salesperson"),
                    C("status", "string", "Status", samples=("Delivered",)),
                ],
            ),
            _table(
                "sales_order_lines",
                "Order Line",
                "order_line_id",
                [
                    C("order_id", "int"),
                    C("product_id", "int"),
                    C("quantity", "int", "Quantity"),
                    C("unit_price", "decimal(10,2)", "Unit Price"),
                ],
            ),
            _table(
                "sales_customers",
                "Customer",
                "customer_id",
                [
                    C("name", "string", "Customer Name"),
                    C("category", "string", "Category"),
                    C("city_id", "int"),
                    C("account_opened", "date", "Account Opened"),
                    C("credit_limit", "decimal(10,2)", "Credit Limit"),
                ],
            ),
            _table(
                "sales_cities",
                "City",
                "city_id",
                [
                    C("name", "string", "City Name"),
                    C("state_province_id", "int"),
                    C("population", "int", "Population"),
                ],
            ),
            _table(
                "sales_state_provinces",
                "State Province",
                "state_province_id",
                [
                    C("name", "string", "State Name"),
                    C("code", "string", "Code"),
                    C("country", "string", "Country"),
                    C("sales_territory", "string", "Sales Territory"),
                ],
            ),
            _table(
                "sales_products",
                "Product",
                "product_id",
                [
                    C("name", "string", "Product Name"),
                    C("category", "string", "Category"),
                    C("unit_price", "decimal(10,2)", "Unit Price"),
                    C("stock_on_hand", "int", "Stock On Hand"),
                ],
            ),
            _table(
                "sales_crm_accounts",
                "CRM Account",
                "account_id",
                [
                    C("company_name", "string", "Company Name"),
                    C("country", "string", "Country"),
                    C("account_manager", "string", "Account Manager"),
                ],
            ),
        ),
        joins=(
            g.Join("sales_order_lines", "order_id", "sales_orders", "order_id"),
            g.Join("sales_order_lines", "product_id", "sales_products", "product_id"),
            g.Join("sales_orders", "customer_id", "sales_customers", "customer_id"),
            g.Join("sales_customers", "city_id", "sales_cities", "city_id"),
            g.Join(
                "sales_cities",
                "state_province_id",
                "sales_state_provinces",
                "state_province_id",
            ),
        ),
    )


@dataclass
class FakeModel:
    """The strong model: a :class:`~auto_ontology.hopsworks.semantic_generate.TableProposal`
    per table by name, and one reply for the ratio and derived metrics."""

    tables: dict[str, g.TableProposal] = field(default_factory=dict)
    metrics: g.MetricProposals | None = None
    asked: list[str] = field(default_factory=list)

    def __call__(self, messages: list[Any], schema: type[Any]) -> Any:
        text = str(messages[-1].content)
        if schema is g.MetricProposals:
            self.asked.append("metrics")
            return self.metrics or g.MetricProposals(metrics=[])
        table = text.splitlines()[0].removeprefix("Table: ")
        self.asked.append(table)
        return self.tables.get(table) or g.TableProposal(
            measures=[], time=None, time_reason=None
        )


def measure(name: str, agg: str, expr: str, label: str = "") -> g.ProposedMeasure:
    return g.ProposedMeasure(
        name=name,
        label=label or name.replace("_", " ").capitalize(),
        description=f"The {agg} of {expr}.",
        agg=agg,
        expr=expr,
    )


def wwi_model() -> FakeModel:
    """What the strong model proposes for wwi: revenue and units on the
    order lines, and revenue per order across them."""
    return FakeModel(
        tables={
            "sales_order_lines": g.TableProposal(
                measures=[
                    measure("revenue", "sum", "quantity * unit_price", "Revenue"),
                    measure("units", "sum", "quantity", "Units"),
                ],
                time=None,
                time_reason=None,
            )
        },
        metrics=g.MetricProposals(
            metrics=[
                g.ProposedMetric(
                    name="revenue_per_order",
                    label="Revenue per order",
                    description="Revenue over orders, the basket size.",
                    kind="ratio",
                    numerator="revenue",
                    denominator="order_count",
                    expr=None,
                    metrics=[],
                )
            ]
        ),
    )


def build_graph(
    ontology: Any, schema: g.Schema, store: str
) -> dict[tuple[str, str], str]:
    """``schema`` in the bound graph as ingest and compile leave it, each
    table the feature group of id its position in ``schema``; the column ids
    by table and column."""
    from auto_ontology.dal.tags import PII_TAG_NAME, TARGET_COLUMN

    database = ontology.database(store)
    source = ontology.schema(database, "sales_mysql")
    columns: dict[tuple[str, str], str] = {}
    attributes: dict[tuple[str, str], str] = {}
    pii = None
    for position, table in enumerate(schema.tables, start=1):
        table_id = ontology.table(
            source,
            table.name,
            pk=list(table.primary_key),
            feature_group=table.name,
            feature_group_version=table.version,
            feature_group_id=position,
            feature_store=table.feature_store or store,
        )
        term = ontology.term(table.term or table.name, represents=[table_id])
        for ordinal, column in enumerate(table.columns, start=1):
            column_id = ontology.column(
                table_id,
                column.name,
                data_type=column.data_type,
                ordinal_position=ordinal,
                sample_values=json.dumps(list(column.samples))
                if column.samples
                else None,
            )
            columns[(table.name, column.name)] = column_id
            attributes[(table.name, column.name)] = ontology.attribute(
                column.label or f"{column.name} key",
                term_id=term,
                column_id=column_id,
                description=column.description,
            )
            if column.pii:
                pii = pii or ontology.tag(PII_TAG_NAME)
                ontology.label(pii, TARGET_COLUMN, column_id)
    for join in schema.joins:
        ontology.semantic_fk(
            columns[(join.table, join.column)],
            attributes[(join.target, join.target_column)],
        )
    return columns


# ---------------------------------------------------------------------------
# A semantic project of the hopsworks client
# ---------------------------------------------------------------------------


class FakeSemanticLayerError(Exception):
    """What the client raises for a refused request, with its status and the
    gateway's code."""

    def __init__(
        self, status_code: int, message: str = "", error_code: str | None = None
    ) -> None:
        super().__init__(message or f"HTTP {status_code}")
        self.status_code = status_code
        self.error_code = error_code


class FakeBuildException(Exception):
    """The client's ``SemanticBuildException``: an INVALID or FAILED build."""

    def __init__(self, build: FakeBuild) -> None:
        super().__init__(f"build {build.id} is {build.status}")
        self.build = build
        self.issues = list(build.issues or [])


@dataclass
class FakeIssue:
    level: str
    rule: str
    message: str
    file: str | None = None
    element: str | None = None
    line: int | None = None
    column: int | None = None


@dataclass
class FakeBuild:
    id: int | None
    status: str
    issues: list[FakeIssue] | None = None
    error_count: int = 0
    warning_count: int = 0


@dataclass
class FakeFile:
    path: str
    etag: str | None = None
    content: str | None = None
    size: int | None = None


@dataclass
class FakeServing:
    build_id: int | None
    stale: bool = False


def etag_of(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


#: ``files -> issues``: what the fake layer finds in a project's files.
Check = Callable[[Mapping[str, str]], list[FakeIssue]]


def no_issues(files: Mapping[str, str]) -> list[FakeIssue]:
    return []


class FakeSemanticProject:
    """A semantic project, with the calls of HWORKS-3965 (``validate`` with
    files, the file calls, ``get_artifact``) unless ``legacy``."""

    def __init__(
        self,
        name: str = "wwi",
        *,
        check: Check = no_issues,
        mode: str = "FOLLOW",
        files: Mapping[str, str] | None = None,
        relations: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> None:
        self.id = 7
        self.project_id = 119
        self.name = name
        self.root_path = f"/Projects/p/Resources/ontology/{name}/semantic"
        self.deployment_mode = mode
        self.check = check
        self.files: dict[str, str] = dict(files or {})
        self.relations = dict(relations or {})
        self.builds: list[FakeBuild] = []
        self.artifacts: dict[int, dict[str, Any]] = {}
        self.current_build_id: int | None = None
        self.calls: list[tuple[Any, ...]] = []
        #: Hooks a test sets to change what the next call sees.
        self.before_save: Callable[[str], None] | None = None
        self.before_compile: Callable[[], None] | None = None
        self.compile_error: Exception | None = None
        self.failing_metrics: dict[str, str] = {}
        self.served_after: int = 0
        self._next_build = 100

    # -- files --------------------------------------------------------------

    def list_files(self) -> list[FakeFile]:
        self.calls.append(("list_files",))
        return [
            FakeFile(path, etag_of(text), size=len(text.encode()))
            for path, text in sorted(self.files.items())
        ]

    def read_file(self, path: str) -> FakeFile:
        self.calls.append(("read_file", path))
        if path not in self.files:
            raise FakeSemanticLayerError(404, f"no file {path}")
        text = self.files[path]
        return FakeFile(path, etag_of(text), text, len(text.encode()))

    def save_file(self, path: str, content: str, etag: str | None = None) -> FakeFile:
        self.calls.append(("save_file", path, etag))
        if self.before_save is not None:
            hook, self.before_save = self.before_save, None
            hook(path)
        stored = self.files.get(path)
        if etag is None and stored is not None:
            raise FakeSemanticLayerError(412, f"{path} exists")
        if (
            etag is not None
            and etag != "*"
            and (stored is None or etag_of(stored) != etag)
        ):
            raise FakeSemanticLayerError(412, f"{path} changed")
        self.files[path] = content
        return FakeFile(path, etag_of(content), content, len(content.encode()))

    def delete_file(self, path: str, etag: str) -> None:
        self.calls.append(("delete_file", path, etag))
        stored = self.files.get(path)
        if stored is None or (etag != "*" and etag_of(stored) != etag):
            raise FakeSemanticLayerError(412, f"{path} changed")
        del self.files[path]

    def validate(self, files: Mapping[str, str | None] | None = None) -> FakeBuild:
        self.calls.append(("validate", sorted((files or {}).items())))
        laid = dict(self.files)
        for path, text in (files or {}).items():
            if text is None:
                laid.pop(path, None)
            else:
                laid[path] = text
        issues = self.check(laid)
        errors = sum(issue.level == "ERROR" for issue in issues)
        return FakeBuild(
            None,
            "INVALID" if errors else "VALID",
            issues,
            errors,
            len(issues) - errors,
        )

    # -- builds -------------------------------------------------------------

    def compile(self, wait: bool = True) -> FakeBuild:
        self.calls.append(("compile",))
        if self.before_compile is not None:
            hook, self.before_compile = self.before_compile, None
            hook()
        build = self._build()
        if self.compile_error is not None:
            error, self.compile_error = self.compile_error, None
            raise error
        if build.status != "VALID":
            raise FakeBuildException(build)
        return build

    def _build(self) -> FakeBuild:
        issues = self.check(self.files)
        errors = sum(issue.level == "ERROR" for issue in issues)
        build = FakeBuild(
            self._next_build, "INVALID" if errors else "VALID", issues, errors
        )
        self._next_build += 1
        self.builds.append(build)
        if build.status == "VALID":
            self.artifacts[build.id] = {
                "formatVersion": 2,
                "format": "DBT",
                "files": [
                    {"path": path, "content": text}
                    for path, text in sorted(self.files.items())
                ],
                "relations": dict(self.relations),
                "timeSpines": {},
                "issues": [],
            }
            if self.deployment_mode == "FOLLOW":
                self.current_build_id = build.id
        return build

    def get_builds(self) -> list[FakeBuild]:
        self.calls.append(("get_builds",))
        return [
            FakeBuild(b.id, b.status, None, b.error_count, b.warning_count)
            for b in reversed(self.builds)
        ]

    def get_build(self, build_id: int) -> FakeBuild:
        return next(b for b in self.builds if b.id == build_id)

    def promote(self, build_id: int) -> FakeSemanticProject:
        self.calls.append(("promote", build_id))
        self.current_build_id = build_id
        return self

    def get_artifact(self, build_id: int | None = None) -> dict[str, Any]:
        self.calls.append(("get_artifact", build_id))
        found = build_id if build_id is not None else self.current_build_id
        if found not in self.artifacts:
            raise FakeSemanticLayerError(404, f"no artifact of build {found}")
        return self.artifacts[found]

    # -- the gateway --------------------------------------------------------

    def serving(self) -> FakeServing:
        self.calls.append(("serving",))
        if self.served_after > 0:
            self.served_after -= 1
            older = [b.id for b in self.builds if b.status == "VALID"][:-1]
            return FakeServing(older[-1] if older else None)
        return FakeServing(self.current_build_id)

    def query(self, **request: Any) -> list[dict[str, Any]]:
        self.calls.append(("query", request))
        for metric in request.get("metrics") or ():
            if metric in self.failing_metrics:
                raise FakeSemanticLayerError(502, self.failing_metrics[metric])
        return [{metric: 1 for metric in request.get("metrics") or ()}]


def parsed(text: str) -> dict[str, Any]:
    return yaml.safe_load(text) or {}


def relations(schema: g.Schema) -> dict[str, dict[str, Any]]:
    """The artifact's relations of the models the generator makes of
    ``schema``, with the feature group ids :func:`build_graph` gives."""
    return {
        g.element_name(table.name): {
            "catalog": "delta",
            "schema": "ontmount_featurestore",
            "table": f"{table.name}_{table.version}",
            "columns": {c.name: c.data_type for c in table.columns},
            "featureGroupId": position,
            "eventTime": table.event_time,
        }
        for position, table in enumerate(schema.tables, start=1)
    }
