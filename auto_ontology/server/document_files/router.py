# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""Adding documents from the app: the project's files, what a selection of
them makes, what the system's fast model says they are, and ``ontology.yaml``'s
``documents`` entries, with the documents job that reads them.

Every file is listed and read as the app's login, the system's owner, and
every path goes through the path guard
(:mod:`auto_ontology.documents.guard`) first: 403 with the reason for a path
written otherwise than as the project's datasets name it, in another
member's home, or in the system's own directory or the directories in it
that hold what it serves. A path a member chooses from, counts, has
classified or adds is guarded for that member
(:meth:`~auto_ontology.documents.guard.Guard.for_member`): a member other
than the owner is refused the owner's home too, as Hopsworks refuses them
it, and, 403 too, a file they may not read or a directory they may not
list as their own HopsFS user, as Hopsworks answers it, and a path
Hopsworks cannot say they may (:mod:`auto_ontology.documents.access`). A
file or directory a directory's listing finds that the guard refuses, or
the member may not read, is left out of what the listing counts, samples
and offers, and a directory left out is not listed. A directory's listing
stops at :data:`~auto_ontology.documents.estimate.MAX_FILES` files and says
so. An ``include`` or ``exclude`` pattern is refused 422, as written, by
the rules of :func:`~auto_ontology.hopsworks.config.pattern_problem`, one
that starts or ends with whitespace among them.

The entries are read by every member who reads the catalog, each with the
documents it owns and, for an entry that can be listed, the files it
selects that the documents job has not read yet (``new``) or that changed
since (``changed``, by size or modification time, as the job first tells).
Changing them, and starting the job, is a Data owner's (``document:manage``):
the owner's job reads what is added, with the system's models. An entry is
written into ``ontology.yaml`` under its lock
(:mod:`~auto_ontology.hopsworks.ontology_yaml`), 409 while the file keeps
changing, 422 for one its contract refuses; the documents job is then
created from the ingest job when the system has none
(:func:`~auto_ontology.hopsworks.jobs.documents_job`) and started. A job
under the documents job's name that is not this system's is refused 409,
before anything is written, and never started. One whose default
arguments, or the ingest job's it is made of, do not name one
``ontology.yaml`` with ``--config`` is neither made, set up nor started,
and the answer's ``job.error`` says why.

Removing documents (``POST /api/documents/remove``) is a Data owner's too:
it changes the entries so that none selects the files any more, as removing
an entry does, and the documents job's next run, started at once, takes
their passages and what they stated out.

Deleting documents' files (``POST /api/documents/delete``, HWORKS-4183) is
the system's owner's alone, since the documents job deletes them from the
project as its login, the owner: another Data owner asking would delete with
the owner's rights what Hopsworks may refuse them. The request is recorded
(:func:`~auto_ontology.dal.document_requests.ask_delete`) with what of each
document stays in the system without its file, its passages and what it
stated in the ontology, both or neither, and the inode id of the file at its
path, once ``ontology.yaml`` no longer holds the files' own entries; the
job's next run, started at once, deletes those files and takes out what
does not stay.

Each route is plain ``def``: FastAPI runs it on a worker thread, away from
the event loop, as the dataset and jobs API calls block.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from auto_ontology.documents.access import MemberAccess
from auto_ontology.documents.classify import (
    MAX_PATHS,
    Parser,
    PatternsRefused,
    classify,
    default_ask,
    patterns,
    samples,
)
from auto_ontology.documents.estimate import MAX_FILES, count
from auto_ontology.documents.guard import USERS, Guard, PathRefused, configured
from auto_ontology.documents.reader import format_of
from auto_ontology.documents.model import document_id
from auto_ontology.documents.sources import (
    DatasetFiles,
    FileInfo,
    entry_of,
    guarded,
    leaving,
    selects,
)
from auto_ontology.documents.store import same_modified
from auto_ontology.documents.model import EntryKinds
from auto_ontology.hopsworks.config import (
    AUTO_KINDS,
    ConfigError,
    DocumentsEntry,
    kinds_problem,
    pattern_problem,
)
from auto_ontology.dal import entry_kinds
from auto_ontology.server import graph_binding
from auto_ontology.server.authz import current_caller, may_read_values
from auto_ontology.server.models import AppClassification

logger = logging.getLogger(__name__)

router = APIRouter()

#: Items of a directory listed in one page.
PAGE = 1000

_ask = default_ask
_parser = Parser


def _files() -> Any:
    return DatasetFiles()


def _guard() -> Guard:
    return configured()


def _member(request: Request, files: Any) -> tuple[Guard, MemberAccess | None]:
    """The path guard for the caller, and, for a member other than the
    system's owner, their access to what ``files``, the owner's, lists."""
    guard = _guard()
    username = current_caller(request).username
    access = None if username == guard.owner else MemberAccess(files, username)
    return guard.for_member(username), access


def _store() -> Any:
    """The system's document store as the app's login; ``None`` when it
    cannot be made."""
    from auto_ontology.server.documents import router as documents

    return documents._store()


def _rows() -> dict[str, Any] | None:
    """The documents job's rows by document id; ``None`` when the documents
    feature group cannot be read."""
    from auto_ontology.server.documents import router as documents

    store = documents._store()
    if store is None:
        return None
    try:
        return store.documents()
    except Exception:
        logger.warning("Cannot read the documents feature group", exc_info=True)
        return None


def _config() -> Any:
    from auto_ontology.hopsworks.config import current

    return current()


# region Models


class ProjectFile(BaseModel):
    path: str
    name: str
    dir: bool
    size: int
    modified: datetime | None = None


class ProjectFileList(BaseModel):
    data: list[ProjectFile]
    #: How many items the guard shows; ``None`` when the listing was not
    #: read to its end.
    count: int | None
    #: Whether the guard shows items after this page.
    has_more: bool


class Selection(BaseModel):
    """A file, or a directory with its subdirectories unless not
    ``recursive``, and the shell patterns matched against a file's path
    below it, where ``*`` also matches ``/``."""

    path: str
    recursive: bool = True
    include: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)


class FileCount(BaseModel):
    """What a selection takes, as
    :class:`~auto_ontology.documents.estimate.Count` says."""

    path: str
    files: int
    matched: int
    readable: int
    bytes: int
    passages_estimate: int
    by_extension: dict[str, int]
    matched_sample: list[str]
    left_out_sample: list[str]
    truncated: bool


class FileCountResponse(BaseModel):
    data: FileCount


class ClassifyBody(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=MAX_PATHS)
    #: False sends the model each file's name and path only.
    read_text: bool = True


class FileClass(BaseModel):
    path: str
    kinds: list[str]
    reason: str
    #: Whether the model was sent the beginning of its text, not only its
    #: name: false for every file when ``read_text`` is, and for one that
    #: could not be read.
    read: bool


class FileClassList(BaseModel):
    data: list[FileClass]


class PatternsBody(BaseModel):
    path: str
    recursive: bool = True
    request: str = Field(min_length=1, max_length=500)


class FilePatterns(BaseModel):
    include: list[str]
    exclude: list[str]
    explanation: str
    count: FileCount


class FilePatternsResponse(BaseModel):
    data: FilePatterns


class EntryBody(BaseModel):
    """A ``documents`` entry of ``ontology.yaml``."""

    path: str
    kinds: list[str]
    recursive: bool = True
    include: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)
    scan: bool = False
    language: str | None = None
    role_addresses: list[str] = Field(default_factory=list)


class EntriesBody(BaseModel):
    """Entries to add, each in place of one of its path; ``run`` starts the
    documents job once they are written."""

    entries: list[EntryBody] = Field(min_length=1, max_length=MAX_PATHS)
    run: bool = True


class AvailableFile(BaseModel):
    path: str
    size: int
    modified: datetime | None = None
    #: ``new`` or ``changed``.
    change: str


class EntryView(EntryBody):
    """An entry, the ids of the documents it owns that the path guard
    lets the app read, and, for one that could be listed, the files it
    selects that the documents job reads on its next run; ``files`` counts
    what was listed, null when it could not be (``error`` says why). An
    entry the guard refuses has no document. ``directory`` says whether its
    path is a directory, as its listing found it, else as its name says:
    one without the extension of a format the documents job reads. An
    entry whose kinds say ``auto`` has ``app_classification``, what the app
    made of it, and, once a run classified it, the kinds its files are read
    as in ``kinds``."""

    document_ids: list[str] = Field(default_factory=list)
    available: list[AvailableFile] = Field(default_factory=list)
    files: int | None = None
    truncated: bool = False
    error: str | None = None
    directory: bool = True
    app_classification: AppClassification | None = None


class DocumentsJobView(BaseModel):
    """The system's documents job: whether it exists, whether the request
    created and started it, whether a run of it is queued or under way, its
    quartz schedule and next run (null when it is not scheduled), and why
    it could not be made or started."""

    name: str
    exists: bool
    created: bool = False
    started: bool = False
    running: bool = False
    schedule: str | None = None
    next_run: datetime | None = None
    error: str | None = None


class EntryList(BaseModel):
    data: list[EntryView]
    job: DocumentsJobView


class EntriesWritten(BaseModel):
    data: list[EntryBody]
    job: DocumentsJobView | None = None


class DocumentsJobStarted(BaseModel):
    job: DocumentsJobView


#: Files one removal names at most, as one bulk decision of questions.
MAX_REMOVE = 200


class RemoveBody(BaseModel):
    """Documents to take out of the index and the ontology, by ``ids`` or
    ``paths``, 1 to 200 in all; ``dry_run`` says what removing them would
    take out, and changes nothing."""

    model_config = ConfigDict(extra="forbid")

    ids: list[str] = Field(default_factory=list, max_length=MAX_REMOVE)
    paths: list[str] = Field(default_factory=list, max_length=MAX_REMOVE)
    dry_run: bool = False

    @model_validator(mode="after")
    def _named(self) -> RemoveBody:
        if not 1 <= len(self.ids) + len(self.paths) <= MAX_REMOVE:
            raise ValueError(f"name 1 to {MAX_REMOVE} documents by id or path")
        return self


class FileRemoval(BaseModel):
    """One document asked for, by the id or path it was asked by
    (``asked``): whether it ``leaves``, which no entry selects it from now
    on, and why not when it does not; with ``dry_run``, its passages that
    leave the passages feature group and the vector index."""

    asked: str
    id: str | None = None
    path: str | None = None
    leaves: bool
    reason: str | None = None
    passages: int | None = None


class RemovalCounts(BaseModel):
    """What removing the documents that leave takes out: their passages,
    and the statements that leave the graph by kind, with ``statements``
    their sum; ``certified`` statements stay though only they stated them,
    losing their source and keeping their certification; ``shared`` ones
    stay with a source fewer, other documents stating them too; ``kept``
    ones stay, a person having rejected or edited them."""

    files: int
    passages: int
    removed: dict[str, int]
    statements: int
    certified: int
    shared: int
    kept: int


class Removal(BaseModel):
    dry_run: bool
    files: list[FileRemoval]
    #: With ``dry_run`` only.
    counts: RemovalCounts | None = None


class RemovalResponse(BaseModel):
    data: Removal
    #: The documents job the removal started; never with ``dry_run``.
    job: DocumentsJobView | None = None


class DeleteBody(BaseModel):
    """Documents whose files to delete from the project, by ``ids`` or
    ``paths``, 1 to 200 in all. ``extracted`` names what was extracted from
    them that goes with the files: ``passages``, their passages in the
    passages feature group and the vector index, with their page ledger and
    their row; and ``statements``, what they stated in the ontology. What
    it leaves out stays in the system without the file. ``dry_run`` says
    what would go, and changes nothing."""

    model_config = ConfigDict(extra="forbid")

    ids: list[str] = Field(default_factory=list, max_length=MAX_REMOVE)
    paths: list[str] = Field(default_factory=list, max_length=MAX_REMOVE)
    extracted: list[Literal["passages", "statements"]] = Field(default_factory=list)
    dry_run: bool = False

    @model_validator(mode="after")
    def _named(self) -> DeleteBody:
        if not 1 <= len(self.ids) + len(self.paths) <= MAX_REMOVE:
            raise ValueError(f"name 1 to {MAX_REMOVE} documents by id or path")
        return self


class FileDeletion(BaseModel):
    """One document asked for, by the id or path it was asked by
    (``asked``): whether its file ``deletes``, and why not when it does not;
    ``kept`` is what stays of it, less than asked when an earlier deletion
    of the same file let more go; with ``dry_run`` and its passages going,
    how many leave the passages feature group and the vector index."""

    asked: str
    id: str | None = None
    path: str | None = None
    deletes: bool
    reason: str | None = None
    kept: list[str] | None = None
    passages: int | None = None


class Deletion(BaseModel):
    dry_run: bool
    #: What extracted from the files goes with them, as asked.
    extracted: list[str]
    files: list[FileDeletion]
    #: With ``dry_run`` only: ``files`` are the files that delete, and the
    #: other counts are of what was asked to go with them, zero for the rest.
    counts: RemovalCounts | None = None


class DeletionResponse(BaseModel):
    data: Deletion
    #: The documents job the deletion started; never with ``dry_run``.
    job: DocumentsJobView | None = None


# endregion


def _refused(error: PathRefused) -> HTTPException:
    return HTTPException(status_code=403, detail=str(error))


@contextmanager
def _refusing() -> Iterator[None]:
    """403 for a path the guard refuses, or that the member may not read
    or Hopsworks cannot say they may."""
    try:
        yield
    except PathRefused as error:
        raise _refused(error) from error


def _checked(include: list[str], exclude: list[str], entry: str | None = None) -> None:
    """422 for a pattern of ``include`` or ``exclude`` that
    :func:`~auto_ontology.hopsworks.config.pattern_problem` refuses as
    written; the answer names ``entry``, a path, when given."""
    for key, listed in (("include", include), ("exclude", exclude)):
        for pattern in listed:
            problem = pattern_problem(pattern)
            if problem is not None:
                raise HTTPException(
                    status_code=422,
                    detail=problem
                    if entry is None
                    else f"documents entry {entry!r}: {key}: {problem}",
                )


def _selection(
    guard: Guard, access: MemberAccess | None, selected: Selection
) -> DocumentsEntry:
    with _refusing():
        path = guard.entry(selected.path, selected.recursive)
        if access is not None:
            access.readable(path)
    _checked(selected.include, selected.exclude)
    return DocumentsEntry(
        path,
        ("other",),
        include=tuple(selected.include),
        exclude=tuple(selected.exclude),
        recursive=selected.recursive,
    )


def _listed(
    files: Any,
    guard: Guard,
    entry: DocumentsEntry,
    access: MemberAccess | None = None,
) -> list[FileInfo]:
    """``entry``'s listing with at most one file more than
    :data:`~auto_ontology.documents.estimate.MAX_FILES`, of the files and
    directories below its path the guard lets the app read, and ``access``
    the member. Raises what ``access`` raises."""
    return files.list(
        entry.path,
        entry.recursive,
        limit=MAX_FILES,
        keep=lambda info: guard.refusal(info.path) is None,
        screen=None if access is None else access.screen,
    )


def _counted(
    files: Any, guard: Guard, access: MemberAccess | None, entry: DocumentsEntry
) -> dict[str, Any]:
    return asdict(count(entry, _listed(files, guard, entry, access), MAX_FILES))


def _added_by(files: Any, guard: Guard, entry: DocumentsEntry) -> MemberAccess | None:
    """The access of the member who added ``entry``, when not the owner:
    the documents job reads of it only what they may read."""
    if entry.added_by is None or entry.added_by == guard.owner:
        return None
    return MemberAccess(files, entry.added_by, addressed=False)


def _job(**asked: bool) -> dict[str, Any]:
    """The documents job as :func:`~auto_ontology.hopsworks.jobs.documents_job`
    leaves it; 409 for a job under its name that is not this system's."""
    from auto_ontology.hopsworks.jobs import documents_job

    found = documents_job(**asked)
    if found.conflict:
        raise HTTPException(status_code=409, detail=found.error)
    return asdict(found)


def _project_file(info: FileInfo) -> dict[str, Any]:
    return {
        "path": info.path,
        "name": info.path.rsplit("/", 1)[-1],
        "dir": info.directory,
        "size": info.size,
        "modified": info.modified,
    }


def _shown(
    files: Any,
    guard: Guard,
    access: MemberAccess | None,
    directory: str,
    offset: int,
    limit: int,
) -> tuple[list[FileInfo], int | None, bool]:
    """Items ``offset`` to ``offset + limit`` of what the guard shows of
    ``directory``, and ``access`` lets the member read, how many it shows,
    and whether it shows items after them. The listing is read only until
    an item after them is shown, and then how many it shows is ``None``:
    the pages not read may hold items the guard hides. 404 for nothing
    there."""
    shown: list[FileInfo] = []
    read = 0
    while True:
        page = files.children(directory, read, PAGE)
        if page is None:
            if read == 0:
                raise HTTPException(
                    status_code=404, detail=f"Nothing is at {directory}"
                )
            ended = True
            break
        items, total = page
        kept = [info for info in items if guard.listed(directory, info.path)]
        shown += kept if access is None or not kept else access.screen(kept)
        read += len(items)
        ended = not items or read >= total
        if ended or len(shown) > offset + limit:
            break
    more = len(shown) > offset + limit
    return shown[offset : offset + limit], len(shown) if ended else None, more


@router.get("/project-files", response_model=ProjectFileList)
def list_project_files(
    request: Request,
    path: str = Query(default="", description="A directory of the project."),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=PAGE),
) -> dict:
    """One page of a directory of the project, as the app's login lists it,
    to choose documents from: files and directories, the project's root
    for an empty path; ``has_more``, whether items follow the page, and
    ``count``, how many it shows, null when the listing stopped before its
    end once it found an item after the page. A path the guard refuses is
    left out of a listing, and ``Users`` lists the owner's home alone, to
    the owner; to any other member it is not listed, nor what their own
    HopsFS user may not read (:mod:`auto_ontology.documents.access`). 403
    for such a path, 404 for nothing there."""
    files = _files()
    guard, access = _member(request, files)
    with _refusing():
        directory = guard.browsable(path)
        if access is not None and directory not in ("", USERS):
            access.readable(directory)
    if directory == USERS:
        home = files.stat(guard.owner_home) if guard.owner_home else None
        homes = [] if home is None else [home]
        return {
            "data": [_project_file(info) for info in homes[offset : offset + limit]],
            "count": len(homes),
            "has_more": offset + limit < len(homes),
        }
    with _refusing():
        shown, total, more = _shown(files, guard, access, directory, offset, limit)
    return {
        "data": [_project_file(info) for info in shown],
        "count": total,
        "has_more": more,
    }


@router.post("/documents/files/count", response_model=FileCountResponse)
def count_files(request: Request, body: Selection) -> dict:
    """What the file or directory ``path`` holds of the files a documents
    entry with these ``recursive``, ``include`` and ``exclude`` reads: the
    files listed, those the patterns select, the readable ones among them
    with their bytes and extensions, the passages a first run makes of
    them, estimated from their sizes, and up to 20 paths of what is read
    and of what is left out. A file or directory below ``path`` the path
    guard refuses, or the caller may not read, is left out of all of it.
    403 for a guarded path, or one the caller may not read."""
    files = _files()
    guard, access = _member(request, files)
    entry = _selection(guard, access, body)
    with _refusing():
        return {"data": _counted(files, guard, access, entry)}


@router.post("/documents/classify", response_model=FileClassList)
def classify_files(request: Request, body: ClassifyBody) -> dict:
    """What the system's fast model says each file is: ``glossary``,
    ``guide``, both or ``other``, with a short reason. It is sent each
    file's path and, unless ``read_text`` is false, the first 2,000
    characters of its text as the documents job reads it, before personal
    identifiers are removed; ``read`` says whether it was. A file it did not
    answer for is left out. 403
    for a guarded path, or one the caller may not read; 409 when the model
    does not answer."""
    files = _files()
    guard, access = _member(request, files)
    with _refusing():
        paths = list(dict.fromkeys(guard.readable(path) for path in body.paths))
        for path in paths if access is not None else ():
            access.readable(path)
    found = samples(paths, files.read, read_text=body.read_text, parser=_parser)
    answer = classify(found, _ask)
    if answer is None:
        raise HTTPException(
            status_code=409,
            detail="The system's fast model did not answer; choose what each "
            "file is yourself",
        )
    return {"data": answer}


@router.post("/documents/patterns", response_model=FilePatternsResponse)
def files_patterns(request: Request, body: PatternsBody) -> dict:
    """The ``include`` and ``exclude`` patterns the system's fast model
    makes of ``request``, a description in words of which files of the
    directory to read, with what they select. The model is sent the
    description and the paths of up to 500 files below the directory that
    the caller may read, not their content. 403 for a guarded path, or one
    the caller may not read; 409 when the model does not answer, or answers
    a pattern an entry cannot take, or more than 20 in a list, which
    refuses the whole answer."""
    files = _files()
    guard, access = _member(request, files)
    entry = _selection(
        guard, access, Selection(path=body.path, recursive=body.recursive)
    )
    with _refusing():
        listed = _listed(files, guard, entry, access)
    names = [info.path[len(entry.path) + 1 :] for info in listed[:MAX_FILES]]
    try:
        answer = patterns(entry.path, body.request, names, _ask)
    except PatternsRefused as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if answer is None:
        raise HTTPException(
            status_code=409,
            detail="The system's fast model did not answer; write the patterns "
            "yourself",
        )
    chosen = DocumentsEntry(
        entry.path,
        entry.kinds,
        include=tuple(answer.include),
        exclude=tuple(answer.exclude),
        recursive=entry.recursive,
    )
    return {
        "data": {
            **answer.model_dump(),
            "count": asdict(count(chosen, listed, MAX_FILES)),
        }
    }


def _available(
    entry: DocumentsEntry,
    entries: tuple[DocumentsEntry, ...],
    listed: list[FileInfo],
    rows: dict[str, Any],
) -> list[dict[str, Any]]:
    by_path = {row.path: row for row in rows.values()}
    found = []
    for info in listed:
        if format_of(info.path) is None or not selects(entry, info.path):
            continue
        if entry_of(info.path, entries) is not entry:
            continue
        row = by_path.get(info.path)
        if row is None:
            change = "new"
        elif row.size_bytes != info.size or (
            info.modified is not None
            and not same_modified(row.modified_at, info.modified)
        ):
            change = "changed"
        else:
            continue
        found.append(
            {
                "path": info.path,
                "size": info.size,
                "modified": info.modified,
                "change": change,
            }
        )
    return found


def _view(
    entry: DocumentsEntry,
    entries: tuple[DocumentsEntry, ...],
    rows: dict[str, Any] | None,
    guard: Guard,
    classified: dict[str, EntryKinds],
    reads_passages: bool,
) -> dict[str, Any]:
    from auto_ontology.hopsworks.ontology_yaml import entry_document

    view: dict[str, Any] = EntryBody.model_validate(entry_document(entry)).model_dump()
    view["directory"] = format_of(entry.path) is None
    try:
        guard.entry(entry.path, entry.recursive)
    except PathRefused as error:
        return {**view, "error": str(error)}
    if entry.kinds == AUTO_KINDS:
        found = classified.get(entry.path)
        view["app_classification"] = AppClassification.of(
            found, reads_passages=reads_passages
        )
        if found is not None:
            view["kinds"] = list(found.read_as)
    view["document_ids"] = sorted(
        row.document_id
        for row in (rows or {}).values()
        if entry_of(row.path, entries) is entry and guard.refusal(row.path) is None
    )
    files = _files()
    access = _added_by(files, guard, entry)
    try:
        if access is not None:
            access.readable(entry.path)
        listed = _listed(files, guard, entry, access)
    except Exception as error:
        logger.warning("Cannot list %s", entry.path, exc_info=True)
        return {**view, "error": f"not listed: {error}"}
    view["files"] = min(len(listed), MAX_FILES)
    view["truncated"] = len(listed) > MAX_FILES
    if listed:
        # A file's listing is the file itself; a directory's, what is below it.
        view["directory"] = listed[0].path != entry.path
    if rows is not None:
        view["available"] = _available(entry, entries, listed[:MAX_FILES], rows)
    return view


@router.get("/documents/entries", response_model=EntryList)
def list_entries(request: Request) -> dict:
    """``ontology.yaml``'s ``documents`` entries, each with whether its path
    is a directory, the documents it owns that the path guard lets the app
    read (``GET /api/documents`` describes them), none for an entry it
    refuses, whose ``error`` says why, and, listed now, the files it
    selects that the documents job reads on its next run: ``new`` ones and
    ``changed`` ones, of an entry a member other than the owner added only
    those that member may read. ``job`` is the documents job, with whether a run of
    it is under way, its schedule and next run, or with ``error``, a job
    under its name that is not this system's. No file is available when the documents feature group cannot
    be read. An entry whose kinds say ``auto`` has ``app_classification``,
    unless the guard refuses it: ``waiting`` for the documents run that
    classifies it, ``classified`` with the kinds its files are read as and
    the reason, the model's own for a file only to a caller who may read
    the passages, or ``unclassified``, read as ``other`` until an owner
    chooses its files' kinds."""
    from auto_ontology.hopsworks.jobs import documents_job

    config = _config()
    rows = _rows()
    guard = _guard()
    entries = config.documents
    classified = entry_kinds.classified()
    reads_passages = may_read_values(current_caller(request))
    return {
        "data": [
            _view(entry, entries, rows, guard, classified, reads_passages)
            for entry in entries
        ],
        "job": asdict(documents_job()),
    }


def _written(written: Any) -> list[dict[str, Any]]:
    from auto_ontology.hopsworks.ontology_yaml import entry_document

    return [entry_document(entry) for entry in written.documents]


def _update(change: Any) -> Any:
    from auto_ontology.hopsworks.ontology_yaml import KeptChanging, update

    try:
        return update(change)
    except ConfigError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except KeptChanging as error:
        raise HTTPException(
            status_code=409,
            detail=f"ontology.yaml kept changing; try again ({error})",
        ) from error


@router.post("/documents/entries", response_model=EntriesWritten)
def add_entries(request: Request, body: EntriesBody) -> dict:
    """Add the entries to ``ontology.yaml``'s ``documents``, each in place of
    one of its path, and, with ``run``, start the documents job, created
    first from the ingest job's configuration when the system has none;
    otherwise the job reads them on its next scheduled run. Every file
    they select is indexed for search, and a glossary's or guide's
    statements are extracted into the ontology. A file removed before
    (``POST /api/documents/remove``) that an added entry selects is read
    again: the patterns the removal wrote into the other entries to leave
    it out go, and every pattern a person wrote stays. What the
    app classified an entry at an added entry's path as goes. Answers the entries written
    and the job. Added by a member other than the system's owner, whose
    login the documents job reads with, an entry names them in
    ``added_by``, and the job reads of it only what they may read when it
    runs. 403 for a guarded path, or one the caller may not read, 409 while
    ``ontology.yaml`` keeps changing or for a job under the documents job's
    name that is not this system's, 422 for an entry its contract
    refuses."""
    from auto_ontology.hopsworks.ontology_yaml import entry_document, readded

    files = _files()
    guard, access = _member(request, files)
    entries: list[DocumentsEntry] = []
    for item in body.entries:
        refused = kinds_problem(item.kinds)
        if refused is not None:
            raise HTTPException(status_code=422, detail=refused)
        with _refusing():
            path = guard.entry(item.path, item.recursive)
            if access is not None:
                access.readable(path)
        _checked(item.include, item.exclude, path)
        entry = DocumentsEntry(
            path,
            tuple(item.kinds),
            include=tuple(item.include),
            exclude=tuple(item.exclude),
            language=item.language or None,
            scan=item.scan,
            role_addresses=tuple(item.role_addresses),
            recursive=item.recursive,
            added_by=None if access is None else current_caller(request).username,
        )
        entries.append(entry)
    added = [entry_document(entry) for entry in entries]
    paths = {entry.path for entry in entries}
    _job()

    def change(document: dict[str, Any]) -> None:
        kept = [
            readded(entry, entries)
            for entry in document.get("documents") or ()
            if str((entry or {}).get("path", "")).strip().strip("/") not in paths
        ]
        document["documents"] = [*kept, *added]

    written = _update(change)
    entry_kinds.forget(paths)
    return {"data": _written(written), "job": _job(create=True, start=body.run)}


@router.delete("/documents/entries", response_model=EntriesWritten)
def remove_entry(
    path: str = Query(description="The path of the entry to remove."),
) -> dict:
    """Remove the entry of ``path`` from ``ontology.yaml``'s ``documents``:
    the documents job's next run takes the passages and statements of its
    files out, unless another entry covers them, and what the app
    classified it as goes. Answers the entries left.
    404 for no such entry, 409 while ``ontology.yaml`` keeps changing."""
    wanted = path.strip().strip("/")
    if not any(entry.path == wanted for entry in _config().documents):
        raise HTTPException(status_code=404, detail=f"No documents entry is {wanted}")

    def change(document: dict[str, Any]) -> None:
        entries = document.get("documents") or []
        kept = [
            entry
            for entry in entries
            if str((entry or {}).get("path", "")).strip().strip("/") != wanted
        ]
        if len(kept) == len(entries):
            raise HTTPException(
                status_code=404, detail=f"No documents entry is {wanted}"
            )
        document["documents"] = kept

    written = _update(change)
    entry_kinds.forget([wanted])
    return {"data": _written(written)}


@router.post("/documents/run", response_model=DocumentsJobStarted)
def run_documents() -> dict:
    """Start the documents job now, created first from the ingest job's
    configuration when the system has none, so that the files the entries
    select are read without waiting for its next scheduled run. Nothing
    is started while a run of it is open, queued or under way and to read
    the entries again before it ends; one that read them for the last time
    has a run started even while it is still running
    (:mod:`auto_ontology.jobs.documents`). 409 for a job under its name
    that is not this system's."""
    return {"job": _job(create=True, start=True)}


class _DryRun(Exception):
    """Leaves the write of a dry run, which discards it, with what it did."""

    def __init__(self, found: Any) -> None:
        super().__init__("dry run")
        self.found = found


def _uncounted() -> HTTPException:
    """503: a dry run cannot say which passages would go while the documents
    feature groups cannot be read, which is never a count of none."""
    return HTTPException(
        status_code=503,
        detail=(
            "The documents' passages cannot be counted right now, since the "
            "documents feature groups cannot be read: try again shortly"
        ),
    )


@router.post("/documents/remove", response_model=RemovalResponse)
def remove_documents(request: Request, body: RemoveBody) -> dict:
    """Take documents out of the index and the ontology: each file asked
    for, by its document id or path, leaves every ``documents`` entry. An
    entry of the file itself goes, and every other entry that selects it
    leaves it out with an ``exclude`` pattern that matches it alone, which
    its ``removed`` lists too, so no later run reads it; an entry added
    through ``POST /api/documents/entries`` that selects it takes those
    patterns out. The file stays in the project. The documents job is then
    started, unless a run is open, queued or under way and to read the
    entries again when it is done, which runs again with them
    (:mod:`auto_ontology.jobs.documents`); ``job.error`` says why the job
    could not be made or started. The run takes the files' passages out of
    the passages feature group and the vector index and what they stated
    out of the graph, as for a removed entry: a statement only they stated
    goes, one other documents state too loses them as a source, and a
    certified one stays, without its source and certified. ``GET
    /api/documents`` shows the files ``removing`` until then.

    ``files`` answers each id or path in the order asked: whether it
    ``leaves``, and why not (no such document, the path guard, a file
    ``POST /api/documents/delete`` deletes, or an entry that cannot take the
    pattern). A file no entry selects already leaves and changes nothing.

    With ``dry_run`` nothing changes, and ``counts`` says what the run would
    take out of the documents that leave, from that same removal run on the
    graph and then discarded: their passages, each file's in ``files``, and
    the statements that leave the graph by kind, with those that stay. A dry
    run holds the ontology's write while it runs: 423 while a job holds it,
    and 503 while the documents feature groups cannot be read, its passages
    not counted.
    403 for a member who may not manage documents, 409 while
    ``ontology.yaml`` keeps changing, 422 for no or more than 200 files."""
    from auto_ontology.dal import document_requests
    from auto_ontology.dal import documents as graph
    from auto_ontology.hopsworks.ontology_yaml import without_files

    entries = _config().documents
    guard = _guard()
    rows = _rows()
    if rows is None and body.dry_run:
        raise _uncounted()
    rows = rows or {}
    deleting = {
        identifier
        for identifier, asked in document_requests.requests().items()
        if asked.get("delete_requested_at") is not None
    }
    with graph_binding.reading(request):
        held = graph.document_paths()
    asked = [(asked, True) for asked in body.ids] + [
        (asked, False) for asked in body.paths
    ]
    files: list[dict[str, Any]] = []
    for name, by_id in asked:
        identifier = name if by_id else document_id(name.strip().strip("/"))
        row = rows.get(identifier)
        path = row.path if row is not None else held.get(identifier)
        if path is None:
            refused = "No document has this id or path"
        elif identifier in deleting:
            # No entry's pattern takes out what a deletion kept: the job keeps
            # it by the request, whatever the entries say.
            refused = (
                "Its file is deleted, or about to be: what stays of it leaves "
                "with POST /api/documents/delete"
            )
        else:
            refused = guarded(path, entries, guard)
        if path is not None and refused is None:
            try:
                leaving(path, entries)
            except ValueError as error:
                refused = str(error)
        files.append(
            {
                "asked": name,
                "id": identifier,
                "path": path,
                "leaves": refused is None,
                "reason": refused,
            }
        )
    leaves = {f["id"]: f["path"] for f in files if f["leaves"]}
    if body.dry_run:
        return {"data": _dry_run(request, files, leaves, rows)}
    job = None
    if leaves:
        _job()
        dropped: set[str] = set()

        def change(document: dict[str, Any]) -> None:
            dropped.clear()
            dropped.update(without_files(document, leaves.values())[0])

        _update(change)
        entry_kinds.forget(dropped)
        job = _job(create=True, start=True)
        logger.info(
            "Documents %s removed by %s",
            sorted(leaves.values()),
            current_caller(request).username,
        )
    return {"data": {"dry_run": False, "files": files}, "job": job}


def _dry_run(
    request: Request,
    files: list[dict[str, Any]],
    leaves: dict[str, str],
    rows: dict[str, Any],
) -> dict[str, Any]:
    """``files`` with the passages each that leaves would take out, and the
    counts of what removing them would do: the passages from the document
    store's own removal, the statements from the graph's, in a write that
    is then discarded."""
    passages, counts = _would_go(request, leaves, rows)
    for answer in files:
        if answer["leaves"]:
            answer["passages"] = passages.get(answer["id"], 0)
    return {"dry_run": True, "files": files, "counts": counts}


def _would_go(
    request: Request,
    documents: dict[str, str],
    rows: dict[str, Any],
    *,
    passages: bool = True,
    statements: bool = True,
) -> tuple[dict[str, int], dict[str, Any]]:
    """What taking ``documents`` out would take: each one's passages by its
    id, from the document store's own removal, and the counts of a
    removal, its statements from the graph's in a write that is then
    discarded; without ``passages`` or ``statements``, none of those. 503
    when the passages cannot be counted (:func:`_uncounted`)."""
    from auto_ontology.dal import documents as graph

    going: dict[str, int] = {}
    if passages and any(i in rows for i in documents):
        store = _store()
        if store is None:
            raise _uncounted()
        try:
            for identifier in documents:
                if identifier in rows:
                    going[identifier] = store.delete_document(identifier, dry_run=True)
        except Exception as error:
            logger.warning("Cannot count the documents' passages", exc_info=True)
            raise _uncounted() from error
    found = graph.Removal()
    if statements and documents:
        try:
            with graph_binding.writing(request), graph_binding.transaction():
                raise _DryRun(graph.take_out(documents))
        except _DryRun as dry:
            found = dry.found
    return going, {
        "files": len(documents),
        "passages": sum(going.values()),
        "removed": dict(found.removed),
        "statements": sum(found.removed.values()),
        "certified": found.certified,
        "shared": found.shared,
        "kept": found.kept,
    }


def _file_ids(paths: dict[str, str]) -> dict[str, int | None]:
    """The inode id of the file at each of ``paths``, by document id, as
    the dataset API answers now, which is the file the documents job
    deletes; ``None`` where no file is. 503 while it cannot answer."""
    files = _files()
    found: dict[str, int | None] = {}
    for identifier, path in paths.items():
        try:
            info = files.stat(path)
        except Exception as error:
            logger.warning("Cannot read %s", path, exc_info=True)
            raise HTTPException(
                status_code=503,
                detail=(
                    f"{path} cannot be read right now, so nothing was asked to "
                    "be deleted: try again shortly"
                ),
            ) from error
        found[identifier] = None if info is None or info.directory else info.id
    return found


def _own_entries() -> set[str] | None:
    """The paths of ``ontology.yaml``'s ``documents`` entries as it is now;
    ``None`` while it cannot be read."""
    from auto_ontology.hopsworks.config import ConfigError, read_now

    try:
        return {entry.path for entry in read_now().documents}
    except ConfigError:
        logger.warning("Cannot read ontology.yaml now", exc_info=True)
        return None


@router.post("/documents/delete", response_model=DeletionResponse)
def delete_documents(request: Request, body: DeleteBody) -> dict:
    """Delete the files of documents from the project: each file asked
    for, by its document id or path, is deleted by the documents job on its
    next run, as the system's owner, and is gone from the project for good.
    ``extracted`` says what of each document goes with its file: its
    ``passages``, out of the passages feature group and the vector index
    with its page ledger and its row, and its ``statements``, out of the
    ontology as for a removed document (one only it stated goes, one other
    documents state too loses it as a source, and a certified one stays,
    without its source and certified). What ``extracted`` leaves out stays
    in the system without the file, and no later run takes it out: a
    document asked for again, its file already deleted, loses what this
    request no longer keeps. Until the run, ``GET /api/documents`` shows
    each ``deleting``, and then ``deleted`` with what was ``kept`` while
    something is. An entry of a deleted file itself goes from
    ``ontology.yaml``; every other entry stays as it is, so a file put at
    the same path later is read as a new one. The documents job is started
    as for a removal, and ``job.error`` says why it could not be.

    ``files`` answers each id or path in the order asked: whether its file
    ``deletes``, and why not (no such document, or the path guard). A
    directory is never deleted, nor a file put at the path after the
    request: the job deletes only the file that was there when asked.

    With ``dry_run`` nothing changes, and ``counts`` says what would go:
    the files, and of what ``extracted`` names, their passages, each
    file's in ``files``, and the statements that leave the graph by kind,
    with those that stay. A dry run that counts statements holds the
    ontology's write while it runs: 423 while a job holds it. One that
    counts passages answers 503 while the documents feature groups cannot
    be read.

    403 for a member who may not manage documents, and for one other than
    the system's owner, as whom the job deletes the files; 409 while
    ``ontology.yaml`` keeps changing, and every request then stays as it
    was, and while another call is asking the deletion of one of the files;
    422 for no or more than 200 files; 503 while a file asked for cannot be
    read. A deletion an earlier call left pending, its request not
    recorded, is decided first for each document: recorded when
    ``ontology.yaml`` no longer holds an entry of the document itself, and
    dropped when it does."""
    from auto_ontology.dal import document_requests
    from auto_ontology.dal import documents as graph
    from auto_ontology.hopsworks.ontology_yaml import without_entries_at

    guard = _guard()
    caller = current_caller(request).username
    if guard.owner is None or caller != guard.owner:
        raise HTTPException(
            status_code=403,
            detail=(
                f"Only {guard.owner or 'the owner of the system'} deletes files "
                "through the app, since the documents job deletes them as the "
                "system's owner. Delete the file in Hopsworks instead, or take "
                "it out of the index with the remove action."
            ),
        )
    entries = _config().documents
    rows = _rows()
    if rows is None and body.dry_run and "passages" in body.extracted:
        raise _uncounted()
    rows = rows or {}
    asked = [(asked, True) for asked in body.ids] + [
        (asked, False) for asked in body.paths
    ]
    identifiers = [
        name if by_id else document_id(name.strip().strip("/")) for name, by_id in asked
    ]
    if not body.dry_run:
        # A deletion of one of them an earlier call left pending is decided
        # first, so that this one answers what stays of it.
        document_requests.reconcile_deletes(_own_entries, identifiers)
    asked_before = document_requests.requests()
    with graph_binding.reading(request):
        held = graph.document_paths()
    keeps = [keep for keep in document_requests.KEEPS if keep not in body.extracted]
    files: list[dict[str, Any]] = []
    for (name, _), identifier in zip(asked, identifiers, strict=True):
        row = rows.get(identifier)
        earlier = asked_before.get(identifier) or {}
        already = earlier.get("delete_requested_at") is not None
        path = (
            row.path
            if row is not None
            else held.get(identifier) or (earlier.get("path") if already else None)
        )
        refused = (
            "No document has this id or path"
            if path is None
            else guarded(path, entries, guard)
        )
        files.append(
            {
                "asked": name,
                "id": identifier,
                "path": path,
                "deletes": refused is None,
                "reason": refused,
                # What an earlier deletion of the file let go stays gone.
                "kept": [
                    keep
                    for keep in keeps
                    if not already or keep in (earlier.get("delete_keeps") or [])
                ]
                if refused is None
                else None,
            }
        )
    deletes = {f["id"]: f["path"] for f in files if f["deletes"]}
    if body.dry_run:
        passages, counts = _would_go(
            request,
            deletes,
            rows,
            passages="passages" in body.extracted,
            statements="statements" in body.extracted,
        )
        if "passages" in body.extracted:
            for answer in files:
                if answer["deletes"]:
                    answer["passages"] = passages.get(answer["id"], 0)
        return {
            "data": {
                "dry_run": True,
                "extracted": body.extracted,
                "files": files,
                "counts": counts,
            }
        }
    job = None
    if deletes:
        _job()
        file_ids = _file_ids(deletes)
        try:
            hold = document_requests.hold_delete(
                deletes, keeps, by=caller, file_ids=file_ids
            )
        except document_requests.DeletePending as pending:
            raise HTTPException(
                status_code=409,
                detail=(
                    "The deletion of a file asked for is being asked by another "
                    "call; try again shortly"
                ),
            ) from pending
        dropped: set[str] = set()

        def change(document: dict[str, Any]) -> None:
            dropped.clear()
            dropped.update(without_entries_at(document, deletes.values()))

        try:
            _update(change)
        except Exception:
            document_requests.drop_delete(hold)
            raise
        document_requests.complete_delete(hold)
        entry_kinds.forget(dropped)
        job = _job(create=True, start=True)
        logger.info(
            "Files %s to be deleted, keeping %s, asked by %s",
            sorted(deletes.values()),
            keeps or "nothing",
            caller,
        )
    return {
        "data": {"dry_run": False, "extracted": body.extracted, "files": files},
        "job": job,
    }
