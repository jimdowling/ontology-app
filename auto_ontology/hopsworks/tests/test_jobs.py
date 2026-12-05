# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Arguments for the pipeline job runs the app starts."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from auto_ontology.hopsworks import jobs
from auto_ontology.hopsworks.jobs import run_arguments

JOB = SimpleNamespace(config={"defaultArgs": "--config Resources/sales/ontology.yaml"})


def test_a_run_without_arguments_uses_the_job_defaults() -> None:
    assert run_arguments(JOB, None) is None


def test_extra_arguments_keep_the_config_default() -> None:
    assert (
        run_arguments(JOB, "--source sales_mysql")
        == "--config Resources/sales/ontology.yaml --source sales_mysql"
    )


def test_a_job_without_defaults_gets_the_arguments_alone() -> None:
    assert run_arguments(SimpleNamespace(config={}), "--semantic") == "--semantic"


@pytest.mark.parametrize(
    ("state", "argument", "expected"),
    [
        ("RUNNING", None, True),
        ("RUNNING", "--semantic", True),
        ("RUNNING", "--all", False),
        ("FINISHED", "--semantic", False),
    ],
)
def test_a_run_counts_by_its_state_and_an_argument_it_carries(
    monkeypatch: pytest.MonkeyPatch, state: str, argument: str | None, expected: bool
) -> None:
    older = SimpleNamespace(state="RUNNING", submission_time="1", args="--all")
    latest = SimpleNamespace(
        state=state, submission_time="2", args="--config c.yaml --semantic"
    )
    job = SimpleNamespace(get_executions=lambda: [latest, older])
    monkeypatch.setattr(jobs, "_job", lambda step: job)

    assert jobs.is_running("reset", argument=argument) is expected


@pytest.mark.parametrize(
    ("cron", "later"),
    [
        ("0 0 2 * * ?", "0 30 2 * * ?"),
        ("0 0 2 ? * MON", "0 30 2 ? * MON"),
        ("0 45 6 * * ?", "0 15 7 * * ?"),
        ("0 45 23 * * ?", None),
        ("0 0/15 * * * ?", None),
        ("bad", None),
    ],
)
def test_the_documents_job_runs_half_an_hour_after_ingest(
    cron: str, later: str | None
) -> None:
    assert jobs.half_an_hour_after(cron) == later


def test_a_missing_documents_job_is_made_from_ingest_recorded_and_started_once(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import yaml

    from auto_ontology.hopsworks.tests.system_files import (
        NEXT_RUN,
        ingest_job,
        job_api,
        system_directory,
    )

    directory = system_directory(tmp_path, monkeypatch)
    api = job_api(monkeypatch, ingest_job())

    made = jobs.documents_job(create=True, start=True)

    assert made == jobs.DocumentsJob(
        "sales-ontology-documents",
        exists=True,
        created=True,
        started=True,
        schedule="0 30 2 * * ?",
        next_run=NEXT_RUN,
    )
    job = api.jobs["sales-ontology-documents"]
    ingest = api.jobs["sales-ontology-ingest"]
    assert job.config["appPath"].endswith("/sales-ontology/jobs/documents.py")
    assert job.config["appName"] == "sales-ontology-documents"
    for key in ("environmentName", "defaultArgs", "resourceConfig"):
        assert job.config[key] == ingest.config[key]
    assert len(job.executions) == 1
    written = yaml.safe_load((directory / "ontology.yaml").read_text())
    assert written["jobs"]["documents"] == "sales-ontology-documents"
    assert written["jobs"]["ingest"] == "sales-ontology-ingest"
    record = yaml.safe_load((directory / "system.yaml").read_text())
    assert record["features"]["pipelines"] == [
        {
            "name": "documents",
            "job": {
                "name": "sales-ontology-documents",
                "schedule": "0 30 2 * * ?",
                "creator": "meb10000",
            },
        }
    ]

    again = jobs.documents_job(create=True, start=True)
    assert (again.created, again.started) == (False, False)
    assert api.created == ["sales-ontology-documents"]
    assert len(job.executions) == 1
    assert jobs._job("documents") is job


def test_without_an_ingest_job_or_a_request_to_create_nothing_is_made(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.hopsworks.tests.system_files import job_api, system_directory

    system_directory(tmp_path, monkeypatch)
    api = job_api(monkeypatch)

    assert jobs.documents_job(start=True) == jobs.DocumentsJob(
        "sales-ontology-documents"
    )
    refused = jobs.documents_job(create=True, start=True)
    assert (refused.exists, refused.created) == (False, False)
    assert "no ingest job" in (refused.error or "")
    assert api.created == []
