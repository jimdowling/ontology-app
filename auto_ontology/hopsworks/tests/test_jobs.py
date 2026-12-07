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
        ("0 45 23 * * ?", "0 15 0 * * ?"),
        ("0 30 23 ? * *", "0 0 0 ? * *"),
        ("0 45 23 ? * SUN", "0 15 0 ? * MON"),
        ("0 45 23 ? * SAT", "0 15 0 ? * SUN"),
        ("0 45 23 ? * mon,FRI", "0 15 0 ? * TUE,SAT"),
        ("0 45 23 ? * 7", "0 15 0 ? * 1"),
        ("0 45 23 ? * 1,4 *", "0 15 0 ? * 2,5 *"),
        ("0 45 22 15 * ?", "0 15 23 15 * ?"),
        ("0 45 23 15 * ?", None),
        ("0 45 23 ? * MON-FRI", None),
        ("0 45 23 ? * 6#3", None),
        ("0 45 23 ? 12 MON", None),
        ("0 45 23 * * ? 2026", None),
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
        running=True,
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
    assert (again.created, again.started, again.running) == (False, False, True)
    assert api.created == ["sales-ontology-documents"]
    assert len(job.executions) == 1
    assert jobs._job("documents") is job

    job.executions[0].state = "FINISHED"
    assert jobs.documents_job().running is False


def test_a_request_while_another_submits_its_run_starts_no_second_execution(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second request arrives while the first submits the execution of the
    run it asked for, before Hopsworks lists it: one execution is made.
    The first submission failing gives the start back to the next
    request."""
    from auto_ontology.infra.mysql import store_configured
    from auto_ontology.hopsworks.tests.system_files import (
        ingest_job,
        job_api,
        system_directory,
    )

    if not store_configured():
        pytest.skip("MYSQL_* not set")
    system_directory(tmp_path, monkeypatch)
    api = job_api(monkeypatch, ingest_job())
    jobs.documents_job(create=True)
    job = api.jobs["sales-ontology-documents"]
    submit = job.run
    during: list[jobs.DocumentsJob] = []
    asked: list[bool] = []

    def submitting(args: str | None = None, await_termination: bool = True) -> None:
        if not asked:
            asked.append(True)
            during.append(jobs.documents_job(start=True))
        submit(args, await_termination)

    monkeypatch.setattr(job, "run", submitting)

    first = jobs.documents_job(start=True)

    assert (first.started, during[0].started, during[0].error) == (True, False, None)
    assert len(job.executions) == 1

    job_api(monkeypatch, ingest_job(), job)
    job.executions.clear()

    def refused(args: str | None = None, await_termination: bool = True) -> None:
        raise ConnectionError("no room for the execution")

    monkeypatch.setattr(job, "run", refused)
    failed = jobs.documents_job(start=True)
    assert (failed.started, "no room for the execution" in failed.error) == (
        False,
        True,
    )
    monkeypatch.setattr(job, "run", submit)
    assert jobs.documents_job(start=True).started is True
    assert len(job.executions) == 1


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


def test_executions_that_cannot_be_read_say_no_run_and_no_error(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.hopsworks.tests.system_files import (
        ingest_job,
        job_api,
        system_directory,
    )

    system_directory(tmp_path, monkeypatch)
    api = job_api(monkeypatch, ingest_job())
    jobs.documents_job(create=True, start=True)
    job = api.jobs["sales-ontology-documents"]

    def unreadable() -> list[object]:
        raise ConnectionError("executions failed")

    monkeypatch.setattr(job, "get_executions", unreadable)

    found = jobs.documents_job()
    assert (found.exists, found.running, found.error) == (True, False, None)


def _failing_once(monkeypatch: pytest.MonkeyPatch, target: object, name: str) -> None:
    """``target.name`` raises on its first call and works after."""
    original = getattr(target, name)
    calls: list[int] = []

    def failing(*args: object, **kwargs: object) -> object:
        calls.append(1)
        if len(calls) == 1:
            raise ConnectionError(f"{name} failed")
        return original(*args, **kwargs)

    monkeypatch.setattr(target, name, failing)


@pytest.mark.parametrize("step", ["create", "schedule", "name", "record"])
def test_a_setup_that_failed_after_any_step_is_completed_by_the_next_request(
    tmp_path, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    import yaml

    from auto_ontology.hopsworks import ontology_yaml, system_record
    from auto_ontology.hopsworks.tests.system_files import (
        FakeJob,
        ingest_job,
        job_api,
        system_directory,
    )

    directory = system_directory(tmp_path, monkeypatch)
    api = job_api(monkeypatch, ingest_job())
    target, name = {
        "create": (api, "create_job"),
        "schedule": (FakeJob, "schedule"),
        "name": (ontology_yaml, "update"),
        "record": (system_record.SystemRecord, "record_pipeline"),
    }[step]
    _failing_once(monkeypatch, target, name)

    failed = jobs.documents_job(create=True, start=True)
    assert f"{name} failed" in (failed.error or ""), failed

    done = jobs.documents_job(create=True, start=True)
    assert done.error is None, done
    assert (done.exists, done.schedule) == (True, "0 30 2 * * ?")
    job = api.jobs["sales-ontology-documents"]
    assert api.created == ["sales-ontology-documents"]
    assert len(job.executions) == 1
    written = yaml.safe_load((directory / "ontology.yaml").read_text())
    assert written["jobs"]["documents"] == "sales-ontology-documents"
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


def test_a_setup_that_is_done_writes_nothing(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.hopsworks.tests.system_files import (
        ingest_job,
        job_api,
        system_directory,
    )

    directory = system_directory(tmp_path, monkeypatch)
    job_api(monkeypatch, ingest_job())
    jobs.documents_job(create=True)
    written = {
        name: (directory / name).stat().st_mtime_ns
        for name in ("ontology.yaml", "system.yaml")
    }
    again = jobs.documents_job(create=True)
    assert again.error is None
    assert {name: (directory / name).stat().st_mtime_ns for name in written} == written


def test_an_ingest_schedule_the_documents_job_cannot_follow_is_an_error_each_time(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.hopsworks.tests.system_files import (
        ingest_job,
        job_api,
        system_directory,
    )

    system_directory(tmp_path, monkeypatch)
    api = job_api(monkeypatch, ingest_job("0 45 23 ? * MON-FRI"))
    for _ in range(2):
        made = jobs.documents_job(create=True, start=True)
        assert (made.exists, made.schedule) == (True, None)
        assert "'0 45 23 ? * MON-FRI'" in (made.error or "")
        assert "schedule sales-ontology-documents by hand" in (made.error or "")
    assert api.jobs["sales-ontology-documents"].job_schedule is None
    assert len(api.jobs["sales-ontology-documents"].executions) == 1


def test_a_daily_ingest_at_23_45_schedules_the_documents_job_after_midnight(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.hopsworks.tests.system_files import (
        ingest_job,
        job_api,
        system_directory,
    )

    system_directory(tmp_path, monkeypatch)
    job_api(monkeypatch, ingest_job("0 45 23 * * ?"))
    made = jobs.documents_job(create=True)
    assert (made.error, made.schedule) == (None, "0 15 0 * * ?")


CONFIG = "Users/meb10000/sales-ontology/ontology.yaml"
#: Default arguments that do not name one ontology.yaml with a --config
#: that is not blank: none, an empty or blank one, and two, one of them
#: abbreviated as argparse takes it.
UNNAMED = [
    "",
    "--scan-pages 50",
    "--config ''",
    "--config=",
    "--config '  '",
    f"--config {CONFIG} --config {CONFIG}",
    f"--config {CONFIG} --conf {CONFIG}",
]


@pytest.mark.parametrize("named", [True, False])
@pytest.mark.parametrize("args", UNNAMED)
def test_a_found_documents_job_without_one_config_is_never_set_up_or_started(
    tmp_path, monkeypatch: pytest.MonkeyPatch, args: str, named: bool
) -> None:
    """Named in ontology.yaml or found under its default name, the wwi
    system's documents job whose launcher would load another ontology.yaml,
    or refuse to start, is neither scheduled, recorded nor run."""
    from auto_ontology.hopsworks.tests.system_files import (
        FakeJob,
        ingest_job,
        job_api,
        system_directory,
    )
    from auto_ontology.hopsworks.tests.test_config import DOCUMENT

    ingest = ingest_job()
    assert ingest.config["defaultArgs"] == f"--config {CONFIG}"
    names = {**DOCUMENT["jobs"], "documents": "sales-ontology-documents"}
    directory = system_directory(
        tmp_path, monkeypatch, **({"jobs": names} if named else {})
    )
    found = FakeJob(
        "sales-ontology-documents",
        {
            **ingest.config,
            "appPath": ingest.config["appPath"].replace("ingest.py", "documents.py"),
            "defaultArgs": args,
        },
    )
    api = job_api(monkeypatch, ingest, found)
    before = {
        name: (directory / name).read_text()
        for name in ("ontology.yaml", "system.yaml")
    }

    answer = jobs.documents_job(create=True, start=True)

    assert (answer.exists, answer.started, answer.conflict) == (True, False, True)
    assert "not this system's documents job" in (answer.error or "")
    assert (found.executions, found.job_schedule) == ([], None)
    assert api.created == []
    assert {name: (directory / name).read_text() for name in before} == before


@pytest.mark.parametrize("args", UNNAMED)
def test_no_documents_job_is_made_of_an_ingest_job_without_one_config(
    tmp_path, monkeypatch: pytest.MonkeyPatch, args: str
) -> None:
    from auto_ontology.hopsworks.tests.system_files import (
        ingest_job,
        job_api,
        system_directory,
    )

    directory = system_directory(tmp_path, monkeypatch)
    ingest = ingest_job()
    ingest.config["defaultArgs"] = args
    api = job_api(monkeypatch, ingest)
    before = (directory / "system.yaml").read_text()

    answer = jobs.documents_job(create=True, start=True)

    assert (answer.exists, answer.created, answer.started) == (False, False, False)
    assert "not this system's ingest job" in (answer.error or "")
    assert api.created == []
    assert (directory / "system.yaml").read_text() == before


@pytest.mark.parametrize("args", ["--config ''", "--config=", "--config '  '"])
def test_a_found_job_with_the_ingest_jobs_blank_config_is_not_the_systems(
    tmp_path, monkeypatch: pytest.MonkeyPatch, args: str
) -> None:
    """The same blank --config on both is no ontology.yaml of the wwi
    system's: its launcher would load the environment's."""
    from auto_ontology.hopsworks.tests.system_files import (
        FakeJob,
        ingest_job,
        job_api,
        system_directory,
    )

    system_directory(tmp_path, monkeypatch)
    ingest = ingest_job()
    ingest.config["defaultArgs"] = args
    found = FakeJob(
        "sales-ontology-documents",
        {
            **ingest.config,
            "appPath": ingest.config["appPath"].replace("ingest.py", "documents.py"),
        },
    )
    job_api(monkeypatch, ingest, found)

    answer = jobs.documents_job(create=True, start=True)

    assert answer.conflict and not answer.started
    assert (found.executions, found.job_schedule) == ([], None)


@pytest.mark.parametrize(
    ("defaults", "args"),
    [
        *((unnamed, None) for unnamed in UNNAMED),
        *((unnamed, "--scan-pages 50") for unnamed in UNNAMED),
        (f"--config {CONFIG}", f"--config {CONFIG}"),
        (f"--config {CONFIG}", "--conf Users/meb10000/other/ontology.yaml"),
        ("", "--config ''"),
    ],
)
def test_the_shared_launcher_submits_no_documents_run_without_one_config(
    monkeypatch: pytest.MonkeyPatch, defaults: str, args: str | None
) -> None:
    """Started by step name, the wwi system's documents job whose defaults,
    or the arguments given after them, do not name one ontology.yaml with
    a --config that is not blank submits no run its launcher would refuse."""
    from auto_ontology.hopsworks.tests.system_files import FakeJob

    job = FakeJob("sales-ontology-documents", {"defaultArgs": defaults})
    monkeypatch.setattr(jobs, "_job", lambda step: job)

    with pytest.raises(jobs.SetupError, match="do not name one ontology.yaml"):
        jobs.start_pipeline_job("documents", args)

    assert job.executions == []


def _documents_of_ingest(
    tmp_path, monkeypatch: pytest.MonkeyPatch, **changed: str
) -> tuple[object, object]:
    """The wwi system, whose ontology.yaml names its documents job, and the
    jobs API with the ingest job and a job under the documents job's name
    made of it, with ``changed`` settings: the API and that job."""
    from auto_ontology.hopsworks.tests.system_files import (
        FakeJob,
        ingest_job,
        job_api,
        system_directory,
    )
    from auto_ontology.hopsworks.tests.test_config import DOCUMENT

    names = {**DOCUMENT["jobs"], "documents": "sales-ontology-documents"}
    system_directory(tmp_path, monkeypatch, jobs=names)
    ingest = ingest_job()
    found = FakeJob(
        "sales-ontology-documents",
        {
            **ingest.config,
            "appPath": ingest.config["appPath"].replace("ingest.py", "documents.py"),
            "appName": "sales-ontology-documents",
            **changed,
        },
    )
    return job_api(monkeypatch, ingest, found), found


#: Another system's script, or its --config, under the documents job's name.
REUSED = [
    {"appPath": "/Projects/sales/Users/meb10000/returns-ontology/jobs/documents.py"},
    {"appPath": "/Projects/sales/Users/meb10000/sales-ontology/jobs/compile.py"},
    {"defaultArgs": "--config Users/meb10000/returns-ontology/ontology.yaml"},
]


@pytest.mark.parametrize("changed", REUSED)
def test_a_recorded_documents_jobs_name_taken_by_another_job_is_never_run(
    tmp_path, monkeypatch: pytest.MonkeyPatch, changed: dict[str, str]
) -> None:
    """ontology.yaml names the wwi system's documents job, which was
    deleted and its name reused by a job running another script or another
    system's ontology.yaml: no read, setup or start schedules, records or
    runs it."""
    api, found = _documents_of_ingest(tmp_path, monkeypatch, **changed)
    directory = tmp_path / "sales-ontology"
    before = {
        name: (directory / name).read_text()
        for name in ("ontology.yaml", "system.yaml")
    }

    for asked in (
        {},
        {"create": True},
        {"start": True},
        {"create": True, "start": True},
    ):
        answer = jobs.documents_job(**asked)
        assert (answer.exists, answer.started, answer.conflict) == (True, False, True)
        assert "not this system's documents job" in (answer.error or ""), asked
    with pytest.raises(jobs.SetupError, match="not this system's documents job"):
        jobs.start_pipeline_job("documents")

    assert (found.executions, found.job_schedule) == ([], None)
    assert api.created == []
    assert {name: (directory / name).read_text() for name in before} == before


@pytest.mark.parametrize("changed", REUSED)
def test_no_documents_job_is_made_of_or_scheduled_after_a_reused_ingest_name(
    tmp_path, monkeypatch: pytest.MonkeyPatch, changed: dict[str, str]
) -> None:
    """The name of the wwi system's ingest job taken by a job running
    another script or another system's ontology.yaml: no documents job is
    made of it, nor the system's own scheduled half an hour after it."""
    from auto_ontology.hopsworks.tests.system_files import ingest_job, job_api

    api, found = _documents_of_ingest(tmp_path, monkeypatch)
    reused = ingest_job()
    reused.config.update(changed)
    api.jobs["sales-ontology-ingest"] = reused

    answer = jobs.documents_job(create=True, start=True)

    assert "not this system's ingest job" in (answer.error or "")
    assert found.job_schedule is None
    assert answer.started and not answer.conflict

    job_api(monkeypatch, reused)
    made = jobs.documents_job(create=True, start=True)
    assert (made.exists, made.created) == (False, False)
    assert "not this system's ingest job" in (made.error or "")


def test_a_recorded_documents_job_starts_without_the_ingest_job(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api, found = _documents_of_ingest(tmp_path, monkeypatch)
    del api.jobs["sales-ontology-ingest"]

    answer = jobs.documents_job(create=True, start=True)

    assert (answer.error, answer.started, answer.schedule) == (None, True, None)
    assert len(found.executions) == 1


def test_the_recorded_documents_job_of_the_system_is_set_up_and_started(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, found = _documents_of_ingest(tmp_path, monkeypatch)

    answer = jobs.documents_job(create=True, start=True)

    assert (answer.error, answer.conflict, answer.started) == (None, False, True)
    assert (answer.schedule, len(found.executions)) == ("0 30 2 * * ?", 1)


@pytest.mark.parametrize("args", [None, "--scan-pages 50"])
def test_the_shared_launcher_starts_a_documents_run_with_its_one_config(
    tmp_path, monkeypatch: pytest.MonkeyPatch, args: str | None
) -> None:
    from auto_ontology.hopsworks.tests.system_files import pipeline_job

    _, job = _documents_of_ingest(tmp_path, monkeypatch)
    compile_job = pipeline_job("compile")
    monkeypatch.setattr(
        jobs, "_job", lambda step: job if step == "documents" else compile_job
    )

    assert jobs.start_pipeline_job("documents", args)
    assert jobs.start_pipeline_job("compile", "--publish-only")

    checked = f"--config {CONFIG} {args}" if args else f"--config {CONFIG}"
    assert [e.args for e in job.executions] == [checked]
    assert [e.args for e in compile_job.executions] == [
        f"--config {CONFIG} --publish-only"
    ]


def test_the_shared_launcher_submits_the_arguments_it_checked(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wwi system's documents job's defaults lose their ontology.yaml
    between the launcher's check and the run it submits: the run is given
    the defaults it checked, not left to take the job's new ones."""
    from auto_ontology.hopsworks.tests.system_files import FakeJob

    _, job = _documents_of_ingest(tmp_path, monkeypatch)
    monkeypatch.setattr(jobs, "_job", lambda step: job)

    def changed_meanwhile(found: FakeJob) -> None:
        found.config["defaultArgs"] = "--config ''"

    monkeypatch.setattr(jobs, "_latest_state", changed_meanwhile)

    assert jobs.start_pipeline_job("documents")

    assert [e.args for e in job.executions] == [f"--config {CONFIG}"]


#: The steps whose jobs the app starts by the name ontology.yaml records.
STEPS = ["ingest", "compile", "embed", "reset", "resolve", "translate", "documents"]


def _recorded(
    tmp_path, monkeypatch: pytest.MonkeyPatch, step: str, **changed: str
) -> object:
    """The wwi system, whose ontology.yaml records a job for every step,
    and under ``step``'s name a job as the ontology build makes it, with
    ``changed`` settings."""
    from auto_ontology.hopsworks.tests.system_files import (
        job_api,
        pipeline_job,
        system_directory,
    )

    names = {name: f"sales-ontology-{name}" for name in STEPS}
    system_directory(tmp_path, monkeypatch, jobs=names)
    found = pipeline_job(step)
    found.config.update(changed)
    job_api(monkeypatch, found)
    return found


def _taken(step: str, how: str) -> dict[str, str]:
    """The settings of a job that took ``step``'s name: another system's
    launcher of the step, another launcher of the wwi system, or the step's
    launcher with another system's ontology.yaml."""
    other = "reset" if step != "reset" else "compile"
    return {
        "other system": {
            "appPath": f"/Projects/sales/Users/meb10000/returns-ontology/jobs/{step}.py"
        },
        "other script": {
            "appPath": f"/Projects/sales/Users/meb10000/sales-ontology/jobs/{other}.py"
        },
        "other config": {
            "defaultArgs": "--config Users/meb10000/returns-ontology/ontology.yaml"
        },
    }[how]


@pytest.mark.parametrize("how", ["other system", "other script", "other config"])
@pytest.mark.parametrize("step", STEPS)
def test_a_recorded_jobs_name_taken_by_another_job_is_never_started(
    tmp_path, monkeypatch: pytest.MonkeyPatch, step: str, how: str
) -> None:
    """Each step's job that ontology.yaml records was deleted and its name
    taken by a job running another script or another system's
    ontology.yaml: starting the step starts nothing and says what it runs."""
    found = _recorded(tmp_path, monkeypatch, step, **_taken(step, how))

    with pytest.raises(jobs.SetupError, match=f"not this system's {step} job"):
        jobs.start_pipeline_job(step)

    assert found.executions == []


@pytest.mark.parametrize("step", STEPS)
def test_each_recorded_job_of_the_system_is_started(
    tmp_path, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    found = _recorded(tmp_path, monkeypatch, step)

    assert jobs.start_pipeline_job(step)
    assert len(found.executions) == 1


@pytest.mark.parametrize(
    ("app_path", "config"),
    [
        (
            "hdfs://namenode.service.consul:8020/Projects/sales/Users/meb10000/"
            "sales-ontology/jobs/compile.py",
            "/Projects/sales/Users/meb10000/sales-ontology/ontology.yaml",
        ),
        (
            "/Projects/sales/Users/meb10000/sales-ontology/jobs/compile.py",
            "/hopsfs/Users/meb10000/sales-ontology/ontology.yaml",
        ),
    ],
)
def test_a_job_naming_the_systems_files_by_another_spelling_is_the_systems(
    tmp_path, monkeypatch: pytest.MonkeyPatch, app_path: str, config: str
) -> None:
    found = _recorded(
        tmp_path,
        monkeypatch,
        "compile",
        appPath=app_path,
        defaultArgs=f"--config {config}",
    )

    assert jobs.start_pipeline_job("compile")
    assert len(found.executions) == 1


def test_another_projects_copy_of_the_system_directory_is_not_the_systems(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found = _recorded(
        tmp_path,
        monkeypatch,
        "compile",
        appPath="/Projects/returns/Users/meb10000/sales-ontology/jobs/compile.py",
    )

    with pytest.raises(jobs.SetupError, match="not this system's compile job"):
        jobs.start_pipeline_job("compile")
    assert found.executions == []


def test_the_system_is_where_ontology_yaml_is_on_hopsfs(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The app reads the wwi system's ontology.yaml in Users/meb10000 on
    the HopsFS mount: its jobs run there, in the project it logged in to.
    Off the mount it cannot tell, and starts nothing."""
    from auto_ontology.hopsworks import client, current_files
    from auto_ontology.hopsworks.tests.system_files import (
        PROJECT,
        SYSTEM,
        FakeJobApi,
        pipeline_job,
        system_directory,
    )

    system_directory(tmp_path / "Users" / "meb10000", monkeypatch)
    monkeypatch.setattr(current_files, "HOPSFS_MOUNT", tmp_path)
    monkeypatch.setattr(client, "_project", SimpleNamespace(name=PROJECT))
    assert jobs._system() == (PROJECT, SYSTEM)

    found = pipeline_job("ingest")
    monkeypatch.setattr(jobs, "_api", lambda: FakeJobApi({found.name: found}))
    assert jobs.start_pipeline_job("ingest")

    monkeypatch.setattr(current_files, "HOPSFS_MOUNT", tmp_path / "elsewhere")
    assert jobs._system() is None
    with pytest.raises(jobs.SetupError, match="not on HopsFS"):
        jobs.start_pipeline_job("ingest")
    assert len(found.executions) == 1
