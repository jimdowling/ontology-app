# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""What a project member other than the system's owner may read of the
project's files, as HopsFS decides it for the member's HopsFS user
``<project>__<username>``, judged from what the dataset API tells the app's
login, the owner, of each file and directory: its group and its mode.

The app lists and reads the project's files as the owner, who may read what
the member choosing documents may not: a file only its owner may read, or a
directory closed to its dataset's group. Hopsworks puts every member of a
project in one of each dataset's two groups, the dataset's own or its read
group (``HdfsUsersController``), gives what is moved or copied into a
dataset the dataset's group (``DatasetController``), and gives the read
group an ACL entry on everything in the dataset, which the group bits of a
mode cap, being the ACL's mask. So a member may do with a file or directory
whose group is its dataset's what the group bits of its mode allow, and with
any other what its other bits allow. Reading a file takes read on it,
listing a directory read and execute on it, and either execute on each
directory above it in its dataset; the project's own directory grants both
to everyone.

The dataset API names an item's owner by display name, so a member's own
item is judged as any other's: one only its owner may read is left out,
which the owner's login could not read either. An ACL entry written with a
HopsFS client, rather than by Hopsworks, is not in what the dataset API
reports, and is not seen.
"""

from __future__ import annotations

from typing import Any

from auto_ontology.documents.guard import PathRefused
from auto_ontology.documents.sources import FileInfo


class Unreadable(PathRefused):
    """The member may not read the file, or list the directory, at a path."""


class MemberAccess:
    """A member's access to the project's files, judged from what ``files``,
    the owner's :class:`~auto_ontology.documents.sources.DatasetFiles`,
    reports; each path is asked for once."""

    def __init__(self, files: Any) -> None:
        self._files = files
        self._stats: dict[str, FileInfo | None] = {}

    def allows(self, info: FileInfo) -> bool:
        """Whether the member may read ``info``, a file, or list it, a
        directory, given that they reach the directory that holds it."""
        return self._may(info, "rx" if info.directory else "r")

    def readable(self, path: str) -> FileInfo | None:
        """The file or directory at ``path``, project-relative, when the
        member may read or list it; ``None`` when nothing is there. Raises
        :class:`Unreadable` when they may not, or may not open a directory
        above it."""
        parts = path.split("/")
        for depth in range(1, len(parts)):
            above = self._stat("/".join(parts[:depth]))
            if above is None:
                return None
            if not self._may(above, "x"):
                raise Unreadable(f"You cannot open {above.path}, which holds {path}")
        found = self._stat(path)
        if found is not None and not self.allows(found):
            action = "list" if found.directory else "read"
            raise Unreadable(f"You cannot {action} {path}")
        return found

    def _may(self, info: FileInfo, actions: str) -> bool:
        dataset = info.path.split("/", 1)[0]
        root = info if info.path == dataset else self._stat(dataset)
        own = root is not None and info.group is not None and info.group == root.group
        granted = granted_by(info.mode, group=own)
        return all(action in granted for action in actions)

    def _stat(self, path: str) -> FileInfo | None:
        if path not in self._stats:
            self._stats[path] = self._files.stat(path)
        return self._stats[path]


def granted_by(mode: str | None, *, group: bool) -> str:
    """What ``mode``, such as ``rwxrwx--T``, grants its group, or everyone
    else unless ``group``: of ``r``, ``w`` and ``x``; nothing for a mode
    not known."""
    if mode is None or len(mode) < 9:
        return ""
    bits = mode[3:6] if group else mode[6:9]
    # A sticky bit shows in the last place, t with execute and T without.
    return "".join(
        action
        for action, bit in zip("rwx", bits, strict=True)
        if bit == action or (action == "x" and bit == "t")
    )
