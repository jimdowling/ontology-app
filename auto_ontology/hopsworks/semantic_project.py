# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""A semantic project of the ``hopsworks`` client, as publication and the
mirror use it (plans D40, D41).

The client of HWORKS-3965 has the calls they need on ``SemanticProject``:
``validate(files=)`` with unsaved files, ``list_files``, ``read_file``,
``save_file(path, content, etag=)``, ``delete_file`` and ``get_artifact``. A
system's environment may hold a client from before them; :class:`Project`
then sends the same requests through the client's REST connection
(``hopsworks-ee`` ``SemanticLayerResource`` and ``SemanticSessionResource``).
Everything else is the client's own call in every version.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

#: The states of a build that is over (``SemanticBuild.status``).
FINAL = frozenset({"VALID", "INVALID", "FAILED"})
_PRECONDITION_FAILED = 412
_NOT_FOUND = 404
_JSON = "application/json"
_YAML = "application/yaml"

#: ``(method, path parts, **options) -> response``, as the client's
#: ``_send_request``.
Send = Callable[..., Any]


class FileChanged(Exception):
    """A save or a delete named a version of a file that is no longer the
    stored one (HTTP 412): someone else wrote it."""


@dataclass(frozen=True)
class Issue:
    level: str
    rule: str | None
    message: str | None
    file: str | None = None
    element: str | None = None

    def __str__(self) -> str:
        where = " ".join(part for part in (self.file, self.element) if part)
        head = " ".join(part for part in (self.level, self.rule) if part)
        return f"{head} {where}: {self.message}" if where else f"{head}: {self.message}"


@dataclass(frozen=True)
class Build:
    """A build, or what a validation found: ``id`` is ``None`` for a
    validation, which stores nothing."""

    id: int | None
    status: str
    issues: tuple[Issue, ...] = field(default_factory=tuple)

    @property
    def errors(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.level == "ERROR"]


@dataclass(frozen=True)
class StoredFile:
    path: str
    etag: str | None
    content: str | None = None


def status_of(error: BaseException) -> int | None:
    """The HTTP status of an error of the client: its own, or its
    response's."""
    for owner in (error, getattr(error, "response", None)):
        code = getattr(owner, "status_code", None)
        if isinstance(code, int):
            return code
    return None


def _field(item: Any, name: str) -> Any:
    if isinstance(item, Mapping):
        return item.get(name)
    return getattr(item, name, None)


def _issue(item: Any) -> Issue:
    return Issue(
        level=str(_field(item, "level") or "ERROR").upper(),
        rule=_field(item, "rule"),
        message=_field(item, "message"),
        file=_field(item, "file"),
        element=_field(item, "element"),
    )


def _build(item: Any) -> Build:
    issues = _field(item, "issues") or ()
    found = _field(item, "id")
    return Build(
        int(found) if found is not None else None,
        str(_field(item, "status") or "").upper(),
        tuple(_issue(issue) for issue in issues),
    )


def _client_send() -> Send:
    from hopsworks_common import client

    return client._get_instance()._send_request


class Project:
    """``sdk``, a ``SemanticProject`` of the ``hopsworks`` client, with the
    calls of HWORKS-3965 whatever the client's version.

    ``send`` stands in for the client's REST connection, which is taken when
    a call needs it otherwise.
    """

    def __init__(self, sdk: Any, *, send: Send | None = None) -> None:
        self.sdk = sdk
        self._send = send

    # -- what it is ---------------------------------------------------------

    @property
    def id(self) -> int:
        return int(self.sdk.id)

    @property
    def name(self) -> str:
        return str(self.sdk.name)

    @property
    def deployment_mode(self) -> str:
        return str(getattr(self.sdk, "deployment_mode", None) or "FOLLOW").upper()

    @property
    def current_build_id(self) -> int | None:
        found = getattr(self.sdk, "current_build_id", None)
        return int(found) if found is not None else None

    def _has(self, call: str) -> bool:
        return callable(getattr(self.sdk, call, None))

    def _request(self, method: str, *tail: Any, **options: Any) -> Any:
        send = self._send or _client_send()
        project = getattr(self.sdk, "project_id", None)
        if project is None:
            from hopsworks_common import client

            project = client._get_instance()._project_id
        path = ["project", project, "semantic", "projects", self.id, *tail]
        return send(method, path, **options)

    # -- definition files ---------------------------------------------------

    def validate(self, files: Mapping[str, str | None]) -> Build:
        """What a compile would find in the stored files with ``files`` laid
        over them, storing nothing."""
        if self._has("validate"):
            return _build(self.sdk.validate(files=dict(files)))
        return _build(
            self._request(
                "POST",
                "validate",
                headers={"content-type": _JSON},
                data=json.dumps({"files": dict(files)}),
            )
        )

    def list_files(self) -> list[StoredFile]:
        if self._has("list_files"):
            found = self.sdk.list_files()
        else:
            found = (self._request("GET", "files") or {}).get("files") or []
        return [StoredFile(str(_field(f, "path")), _field(f, "etag")) for f in found]

    def read_file(self, path: str) -> StoredFile | None:
        """The stored file at ``path``, ``None`` when there is none."""
        try:
            if self._has("read_file"):
                found = self.sdk.read_file(path)
                return StoredFile(path, found.etag, found.content)
            response = self._request("GET", "files", *path.split("/"), stream=True)
        except Exception as error:
            if status_of(error) == _NOT_FOUND:
                return None
            raise
        etag = (response.headers.get("ETag") or "").strip('"') or None
        return StoredFile(path, etag, response.content.decode("utf-8"))

    def save_file(self, path: str, content: str, etag: str | None) -> StoredFile:
        """Create the file (``etag`` ``None``) or replace the version
        ``etag`` names. Raises :class:`FileChanged` when that is not the
        stored one."""
        try:
            if self._has("save_file"):
                saved = self.sdk.save_file(path, content, etag=etag)
                return StoredFile(path, saved.etag, content)
            saved = self._request(
                "PUT",
                "files",
                *path.split("/"),
                headers={"content-type": _YAML, **_precondition(etag)},
                data=content.encode("utf-8"),
            )
        except Exception as error:
            if status_of(error) == _PRECONDITION_FAILED:
                raise FileChanged(f"{path} changed since it was read") from error
            raise
        return StoredFile(path, (saved or {}).get("etag"), content)

    def delete_file(self, path: str, etag: str) -> None:
        """Delete the version ``etag`` names. Raises :class:`FileChanged`
        when that is not the stored one."""
        try:
            if self._has("delete_file"):
                self.sdk.delete_file(path, etag)
                return
            self._request(
                "DELETE", "files", *path.split("/"), headers=_precondition(etag)
            )
        except Exception as error:
            if status_of(error) == _PRECONDITION_FAILED:
                raise FileChanged(f"{path} changed since it was read") from error
            raise

    # -- builds -------------------------------------------------------------

    def compile(self) -> Build:
        """Compile the stored files and wait for the build to end: ``VALID``,
        ``INVALID`` or ``FAILED``. Raises what the client raises when it
        cannot tell, such as a timeout: the outcome is then unknown."""
        try:
            return _build(self.sdk.compile(wait=True))
        except Exception as error:
            build = getattr(error, "build", None)
            if build is None:
                raise
            found = _build(build)
            issues = getattr(error, "issues", None)
            if issues and not found.issues:
                found = Build(found.id, found.status, tuple(_issue(i) for i in issues))
            return found

    def builds(self) -> list[Build]:
        """The retained builds, newest first, without their issues."""
        return [_build(build) for build in self.sdk.get_builds()]

    def build(self, build_id: int) -> Build:
        return _build(self.sdk.get_build(build_id))

    def promote(self, build_id: int) -> None:
        self.sdk.promote(build_id)

    def artifact(self, build_id: int) -> dict[str, Any]:
        """The compiled document of the valid build ``build_id``: its files
        and the relation of each semantic model."""
        if self._has("get_artifact"):
            return dict(self.sdk.get_artifact(build_id))
        send = self._send or _client_send()
        return dict(send("GET", ["semantic", "builds", build_id, "artifact"]) or {})

    # -- the gateway --------------------------------------------------------

    def serving_build(self) -> int | None:
        """The build the gateway answers this process from."""
        found = self.sdk.serving().build_id
        return int(found) if found is not None else None

    def refuses(self, metric: str) -> str | None:
        """Why the served build cannot answer one query of ``metric``, at
        most one row, or ``None`` when it does."""
        try:
            self.sdk.query(metrics=[metric], limit=1, dataframe_type="python")
        except Exception as error:
            return str(error) or type(error).__name__
        return None


def _precondition(etag: str | None) -> dict[str, str]:
    """``If-None-Match: *`` to create, ``If-Match`` to replace ``etag``."""
    if etag is None:
        return {"If-None-Match": "*"}
    if etag == "*":
        return {"If-Match": "*"}
    return {"If-Match": '"' + etag.strip('"') + '"'}
