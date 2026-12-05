# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Starting the ontology's Hopsworks jobs from the app.

The ingest, compile, embed, reset, import, resolve and documents jobs are
named in ``ontology.yaml`` as it is now, so a job named after the app
started is found; each that writes the graph publishes it itself. A job the
app starts runs as the app's starter, with that member's credentials.
Starting a job that already has an execution queued or running does
nothing, so repeated edits collapse into one embed run and a second Compile
click does not start a second compile.

A system built without documents has no documents job. When documents are
added in the app, :func:`documents_job` creates ``<slug>-documents`` from
the ingest job's configuration (the same environment, cores, memory and
default arguments, running ``jobs/documents.py`` beside ``jobs/ingest.py``),
scheduled half an hour after ingest when ingest is scheduled, as the
ontology build schedules it, and records it in ``ontology.yaml``'s ``jobs``
and ``system.yaml``'s ``features.pipelines``.
"""

from __future__ import annotations

import copy
import logging
import shlex
from dataclasses import dataclass
from datetime import datetime
from typing import Any

logger = logging.getLogger(__name__)

#: Execution states that mean a run is pending or under way.
ACTIVE_STATES = frozenset(
    {
        "INITIALIZING",
        "INITIALIZATION_FAILED",
        "SUBMITTED",
        "RUNNING",
        "AGGREGATING_LOGS",
        "STARTING_APP_MASTER",
        "APP_MASTER_START_FAILED",
        "PENDING",
        "NEW",
        "NEW_SAVING",
        "ACCEPTED",
        "STOPPING",
    }
)


class UnknownJobError(KeyError):
    """``ontology.yaml`` names no job for that pipeline step."""


def _api() -> Any:
    from auto_ontology.hopsworks.client import login

    return login().get_job_api()


def _job(step: str) -> Any:
    from auto_ontology.hopsworks.config import current

    name = current().jobs.get(step)
    if not name:
        raise UnknownJobError(step)
    return _api().get_job(name)


def _latest(job: Any) -> Any | None:
    executions = job.get_executions()
    if not executions:
        return None
    return max(executions, key=lambda execution: execution.submission_time or "")


def _latest_state(job: Any) -> str | None:
    latest = _latest(job)
    return None if latest is None else str(latest.state).upper()


def is_running(step: str, *, argument: str | None = None) -> bool:
    """Whether ``step``'s job has an execution queued or running, and with
    ``argument``, one run with that argument. False on any error."""
    try:
        latest = _latest(_job(step))
        if latest is None or str(latest.state).upper() not in ACTIVE_STATES:
            return False
        return argument is None or argument in shlex.split(latest.args or "")
    except Exception:
        logger.exception("Could not read the state of the %s job", step)
        return False


def run_arguments(job: Any, args: str | None) -> str | None:
    """``args`` after the job's default arguments, which carry ``--config``.

    Hopsworks runs an execution with its own arguments *instead of* the
    defaults, so extra arguments must repeat them.
    """
    defaults = ((job.config or {}).get("defaultArgs") or "").strip()
    if not args:
        return None
    return f"{defaults} {args}".strip()


def start_pipeline_job(step: str, args: str | None = None) -> bool:
    """Start ``step``'s job unless it already has an active execution.

    Returns whether a run was started. Raises :class:`UnknownJobError` for a
    step ``ontology.yaml`` does not name, and whatever the hopsworks client
    raises when the job cannot be started.
    """
    return _start(_job(step), step, args)


def _start(job: Any, step: str, args: str | None = None) -> bool:
    if _latest_state(job) in ACTIVE_STATES:
        logger.info("The %s job is already active; not starting another run", step)
        return False
    job.run(args=run_arguments(job, args), await_termination=False)
    logger.info("Started the %s job", step)
    return True


DOCUMENTS = "documents"
INGEST = "ingest"


@dataclass(frozen=True)
class DocumentsJob:
    """The system's documents job as :func:`documents_job` left it: whether
    it ``exists``, whether the call ``created`` and ``started`` it, its
    quartz ``schedule`` and ``next_run`` (``None`` when it is not
    scheduled), and ``error``, why it could not be made or started."""

    name: str
    exists: bool = False
    created: bool = False
    started: bool = False
    schedule: str | None = None
    next_run: datetime | None = None
    error: str | None = None


def half_an_hour_after(cron: str) -> str | None:
    """The quartz ``cron`` expression half an hour later, for one that fires
    at a fixed minute of a fixed hour before 23:30; ``None`` for any other,
    which no shift of two fields can follow."""
    fields = cron.split()
    if len(fields) < 6 or not (fields[1].isdigit() and fields[2].isdigit()):
        return None
    minutes = int(fields[2]) * 60 + int(fields[1]) + 30
    if minutes >= 24 * 60:
        return None
    fields[1], fields[2] = str(minutes % 60), str(minutes // 60)
    return " ".join(fields)


def _from_ingest(api: Any, config: Any, name: str) -> Any:
    """``name`` created from the ingest job's configuration, scheduled half
    an hour after it. Raises :class:`UnknownJobError` without an
    ingest job, ``ValueError`` for one that does not run the system's
    ``jobs/ingest.py``, and what the client raises."""
    ingest = api.get_job(config.jobs.get(INGEST) or f"{config.name}-{INGEST}")
    if ingest is None:
        raise UnknownJobError(INGEST)
    settings = copy.deepcopy(ingest.config or {})
    app = str(settings.get("appPath") or "")
    if not app.endswith("/ingest.py"):
        raise ValueError(f"the ingest job runs {app or 'nothing'}, not jobs/ingest.py")
    settings["appPath"] = app.removesuffix("ingest.py") + "documents.py"
    if "appName" in settings:
        settings["appName"] = name
    job = api.create_job(name, settings)
    found = getattr(ingest, "job_schedule", None)
    cron = (
        half_an_hour_after(found.cron_expression)
        if found is not None and getattr(found, "enabled", True)
        else None
    )
    if cron is not None:
        job.schedule(cron)
    return job


def _record(api: Any, name: str, cron: str | None) -> None:
    """Name the job in ``ontology.yaml``'s ``jobs`` and ``system.yaml``'s
    ``features.pipelines``, with its creator, whom a scheduled run runs as."""
    from auto_ontology.hopsworks import ontology_yaml
    from auto_ontology.hopsworks.config import system_directory
    from auto_ontology.hopsworks.current_files import text
    from auto_ontology.hopsworks.system_record import SystemRecord

    def named(document: dict[str, Any]) -> None:
        document["jobs"] = {**(document.get("jobs") or {}), DOCUMENTS: name}

    ontology_yaml.update(named)
    creator = getattr(api.get_job(name), "creator", None)
    if isinstance(creator, dict):
        creator = creator.get("username")
    job = {"name": name, "schedule": cron, "creator": creator}
    SystemRecord(system_directory(), text=text).record_pipeline(
        DOCUMENTS, {key: value for key, value in job.items() if value}
    )


def _scheduled(job: Any) -> tuple[str | None, datetime | None]:
    found = getattr(job, "job_schedule", None)
    if found is None or not getattr(found, "enabled", True):
        return None, None
    return found.cron_expression, getattr(found, "next_execution_date_time", None)


def documents_job(*, create: bool = False, start: bool = False) -> DocumentsJob:
    """The system's documents job, named in ``ontology.yaml`` or else
    ``<slug>-documents``; with ``create``, created from the ingest job's
    configuration when it does not exist, and named in ``ontology.yaml``
    when it is not; with ``start``, started unless it has an active
    execution. Never raises: what failed is the answer's ``error``."""
    from auto_ontology.hopsworks.config import current

    config = current()
    name = config.jobs.get(DOCUMENTS) or f"{config.name}-{DOCUMENTS}"
    created = started = False
    try:
        api = _api()
        job = api.get_job(name)
        if job is None and create:
            job = _from_ingest(api, config, name)
            created = True
        if job is None:
            return DocumentsJob(name)
        if create and config.jobs.get(DOCUMENTS) != name:
            _record(api, name, _scheduled(job)[0])
        if start:
            started = _start(job, DOCUMENTS)
    except Exception as error:
        logger.exception("Could not make or start the documents job %s", name)
        return DocumentsJob(name, exists=created, created=created, error=_reason(error))
    schedule, next_run = _scheduled(job)
    return DocumentsJob(name, True, created, started, schedule, next_run)


def _reason(error: Exception) -> str:
    if isinstance(error, UnknownJobError):
        return (
            "the system has no ingest job to make the documents job from; "
            "rebuild the system with the ontology factory"
        )
    return f"{type(error).__name__}: {error}"
