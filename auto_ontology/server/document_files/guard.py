# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""Which project paths the app lists, reads and makes documents entries of.

The app lists and reads the project's files as its login, the system's
owner, and the documents job reads an entry's files as the owner too, so a
member who may add documents could otherwise have the owner's private files
indexed and then read their passages. A path is therefore refused when it
is not a project-relative path, when it is in a member's home other than
the owner's, or when it is the system directory or in it, which holds the
graph store, the chats, the analytics and the dashboard's results. A
directory entry read with its subdirectories is refused as well when it
holds the system directory or every member's home.
"""

from __future__ import annotations

from dataclasses import dataclass

USERS = "Users"


class PathRefused(ValueError):
    """The path is not one the app may list, read or index."""


@dataclass(frozen=True)
class Guard:
    """The guard of a system whose directory is ``system`` in the project,
    such as ``Users/meb10000/sales-ontology``, and whose owner is the
    member ``owner``; either ``None`` when it is not known, which leaves
    no member's home open."""

    system: str | None
    owner: str | None

    @property
    def owner_home(self) -> str | None:
        """``Users/<owner>``."""
        return f"{USERS}/{self.owner}" if self.owner else None

    def browsable(self, path: str) -> str:
        """``path`` normalised, a directory the app may list, the project's
        root as ``""`` and ``Users``, which it lists as the owner's home
        alone. Raises :class:`PathRefused`."""
        found = normalised(path, root=True)
        if found in ("", USERS):
            return found
        return self.readable(found)

    def readable(self, path: str) -> str:
        """``path`` normalised, a file or directory the app may read.
        Raises :class:`PathRefused`."""
        found = normalised(path)
        parts = found.split("/")
        if parts[0] == USERS:
            home = "/".join(parts[:2])
            if len(parts) < 2 or home != self.owner_home:
                raise PathRefused(
                    f"{found} is in a member's home; only the system owner's "
                    "home is read"
                )
        if self.system and _at_or_under(found, self.system):
            raise PathRefused(
                f"{found} is in the system's own directory, which holds its "
                "graph, chats and analytics"
            )
        return found

    def entry(self, path: str, recursive: bool = True) -> str:
        """``path`` normalised, one the app may make a documents entry of,
        read with its subdirectories when ``recursive``. Raises
        :class:`PathRefused`."""
        found = normalised(path)
        if found == USERS:
            raise PathRefused("Users holds every member's home")
        found = self.readable(found)
        if recursive and self.system and _at_or_under(self.system, found):
            raise PathRefused(
                f"{found} holds the system's own directory; choose its "
                "subdirectories, or leave out its subdirectories"
            )
        return found

    def listed(self, parent: str, path: str) -> bool:
        """Whether ``path``, an item of the listing of ``parent``, is shown:
        of ``Users`` only the owner's home, and nothing refused."""
        if parent == USERS:
            return path == self.owner_home
        if path == USERS:
            return True
        try:
            self.readable(path)
        except PathRefused:
            return False
        return True


def _at_or_under(path: str, directory: str) -> bool:
    return path == directory or path.startswith(directory + "/")


def normalised(path: str, *, root: bool = False) -> str:
    """``path`` relative to the project, without a leading or trailing
    ``/``; ``""`` for the project's root when ``root``. Raises
    :class:`PathRefused` for a URL, an empty path and one with ``.`` or
    ``..`` in it."""
    found = (path or "").strip().strip("/")
    if not found and root:
        return ""
    parts = found.split("/")
    if "://" in found or any(part in ("", ".", "..") for part in parts):
        raise PathRefused(
            f"{path!r} is not a path in the project, such as Resources/handbooks"
        )
    return found


def owner_of(system: str | None) -> str | None:
    """The member whose home holds the system directory ``system``, the
    system's owner, whose login the app runs with."""
    parts = (system or "").split("/")
    return parts[1] if len(parts) > 2 and parts[0] == USERS else None


def configured() -> Guard:
    """The guard of the system the process runs for."""
    from auto_ontology.hopsworks.config import system_directory
    from auto_ontology.hopsworks.current_files import project_path

    system = project_path(system_directory())
    return Guard(system, owner_of(system))
