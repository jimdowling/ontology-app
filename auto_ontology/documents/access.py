# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""What a project member other than the system's owner may read of the
project's files, as HopsFS decides it for the member's own HopsFS user
``<project>__<username>``.

The app lists and reads the project's files as its login, the owner, who
may read what another member may not. What the dataset API reports of a
file cannot tell what that member may read: on a file with ACL entries the
group bits of its mode are the ACL's mask, and a named entry may grant a
member less. So Hopsworks is asked
(``POST /project/{id}/factories/files/access``), which checks each path
with a HopsFS client of the member's own, their groups, the path's ACL
entries and execute on every directory above it included: read on a file,
read and execute on a directory. A path the owner's login cannot see is
answered as one the member may not read, and so is every path for a user
who is no longer a member of the project.

Nothing is guessed: when Hopsworks cannot be asked or does not answer, the
path is refused (:class:`AccessUnknown`).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import Any

from auto_ontology.documents.guard import PathRefused
from auto_ontology.documents.sources import FileInfo

#: Paths one question to Hopsworks names at most (``ProjectFiles.MAX_ACCESS_PATHS``).
PAGE = 1000
#: Hopsworks's error code for a user who is not a member of the project
#: (``RESTCodes.ProjectErrorCode.TEAM_MEMBER_NOT_FOUND``).
_NOT_A_MEMBER = "150023"

#: ``(member, paths) -> readable by path``: whether the member may read each
#: file, or list each directory, of up to :data:`PAGE` project paths.
Ask = Callable[[str, list[str]], dict[str, bool]]


class Unreadable(PathRefused):
    """The member may not read the file, or list the directory, at a path."""


class AccessUnknown(PathRefused):
    """Hopsworks could not say whether the member may read a path."""


def ask_hopsworks(member: str, paths: list[str]) -> dict[str, bool]:
    """:data:`Ask` through the files access endpoint, as the process's
    login; a path its answer leaves out is not readable. Raises what the
    client raises, and ``ValueError`` for an answer of another shape."""
    from hopsworks_common import client

    instance = client._get_instance()
    try:
        answer = instance._send_request(
            "POST",
            ["project", instance._project_id, "factories", "files", "access"],
            headers={"content-type": "application/json"},
            data=json.dumps({"member": member, "paths": paths}),
        )
    except Exception as error:
        if str(getattr(error, "error_code", "")) == _NOT_A_MEMBER:
            return dict.fromkeys(paths, False)
        raise
    if not isinstance(answer, dict) or not isinstance(answer.get("items"), list):
        raise ValueError(f"the files access endpoint answered {answer!r}")
    found = {
        item.get("path"): item.get("readable") is True
        for item in answer["items"]
        if isinstance(item, dict)
    }
    return {path: found.get(path, False) for path in paths}


class MemberAccess:
    """``member``'s access to the project's files, which ``files``, the
    owner's :class:`~auto_ontology.documents.sources.DatasetFiles`, lists;
    each path is asked of Hopsworks once, through ``ask``. A refusal
    addresses the member as "you" unless not ``addressed``, which names
    them."""

    def __init__(
        self,
        files: Any,
        member: str,
        *,
        ask: Ask | None = None,
        addressed: bool = True,
    ) -> None:
        self._files = files
        self._member = member
        self._ask = ask or ask_hopsworks
        self._who = ("You", "you") if addressed else (member, member)
        self._known: dict[str, bool] = {}

    def screen(self, found: Sequence[FileInfo]) -> list[FileInfo]:
        """Those of ``found`` the member may read, a file, or list, a
        directory. Raises :class:`AccessUnknown` when Hopsworks cannot
        say."""
        asked = list(dict.fromkeys(i.path for i in found if i.path not in self._known))
        for start in range(0, len(asked), PAGE):
            page = asked[start : start + PAGE]
            try:
                self._known.update(self._ask(self._member, page))
            except Exception as error:
                raise AccessUnknown(
                    f"Hopsworks could not say whether {self._who[1]} may read "
                    f"{page[0]}: {error}"
                ) from error
        return [info for info in found if self._known.get(info.path, False)]

    def denied(self, path: str, top: str) -> bool:
        """Whether Hopsworks answered, of the paths asked so far, that the
        member may not read ``path``, or list ``top``, a directory above it,
        or a directory between them; ``False`` for a path not asked, as
        when Hopsworks could not say."""
        while self._known.get(path) is not False:
            if path == top or "/" not in path:
                return False
            path = path.rsplit("/", 1)[0]
        return True

    def allows(self, info: FileInfo) -> bool:
        """Whether the member may read ``info``, a file, or list it, a
        directory. Raises :class:`AccessUnknown` as :meth:`screen` does."""
        return bool(self.screen([info]))

    def readable(self, path: str) -> FileInfo | None:
        """The file or directory at ``path``, project-relative, when the
        member may read or list it; ``None`` when nothing is there. Raises
        :class:`Unreadable` when they may not, and :class:`AccessUnknown`
        when Hopsworks cannot say."""
        found = self._files.stat(path)
        if found is not None and not self.allows(found):
            action = "list" if found.directory else "read"
            raise Unreadable(f"{self._who[0]} cannot {action} {path}")
        return found
