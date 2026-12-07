# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The previews of commands the app made, held for their Apply
(HWORKS-3744): an apply writes only the operations of a preview this
process made, for the same member, in the same view of the same system.

They are held in the process's memory, at most :data:`HELD` of them, the
oldest dropped first, each for :data:`TTL_SECONDS`: the app runs as one
replica, and a restart forgets them, so the member asks again. An Apply
takes its preview (:meth:`Previews.claim`): from then until the write is
accepted or fails, the preview is applying, which neither another Apply nor
a Cancel takes, and neither its age nor the bound drops.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from auto_ontology.server.commands.operations import Planned

TTL_SECONDS = 15 * 60
HELD = 200

GONE = (
    "This preview is not held any more: a preview is kept for 15 minutes, for "
    "the member who asked and the view it was asked in, and not across a "
    "restart of the app. Nothing was changed: ask again to see what the "
    "command would do now."
)


BEING_APPLIED = (
    "This command is being applied: its outcome shows in the history once "
    "the write is accepted or has failed."
)


class Gone(LookupError):
    """No preview of this member and view has the id, or it expired."""


class Applying(LookupError):
    """The preview is being applied."""


@dataclass(frozen=True)
class Preview:
    member: str | None
    system: str
    tab: str
    command: str
    operations: tuple[Planned, ...]


class Previews:
    """The previews held, by a random id, and those being applied; safe to
    share between threads."""

    def __init__(
        self,
        *,
        ttl_seconds: float = TTL_SECONDS,
        held: int = HELD,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = ttl_seconds
        self._held = held
        self._clock = clock
        self._lock = threading.Lock()
        self._previews: OrderedDict[str, tuple[float, Preview]] = OrderedDict()
        self._applying: dict[str, tuple[float, Preview]] = {}

    def keep(self, preview: Preview) -> str:
        """Hold ``preview``; returns its id."""
        preview_id = secrets.token_urlsafe(16)
        with self._lock:
            now = self._clock()
            self._expire(now)
            while len(self._previews) >= self._held:
                self._previews.popitem(last=False)
            self._previews[preview_id] = (now, preview)
        return preview_id

    def get(
        self, preview_id: str, *, member: str | None, system: str, tab: str
    ) -> Preview:
        """The preview ``preview_id`` made for ``member`` in the view ``tab``
        of ``system``. Raises :class:`Gone` for one never made, expired,
        dropped, or made for another member, view or system."""
        with self._lock:
            return self._held_one(preview_id, member, system, tab)[1]

    def claim(
        self, preview_id: str, *, member: str | None, system: str, tab: str
    ) -> Preview:
        """Take the held preview ``preview_id`` for its Apply: it is applying
        until :meth:`release` or :meth:`finish`. Raises :class:`Applying`
        while it is applying, and :class:`Gone` as :meth:`get` does."""
        with self._lock:
            found = self._held_one(preview_id, member, system, tab)
            del self._previews[preview_id]
            self._applying[preview_id] = found
            return found[1]

    def take(
        self, preview_id: str, *, member: str | None, system: str, tab: str
    ) -> Preview:
        """Drop the held preview ``preview_id`` and return it, for its
        Cancel. Raises as :meth:`claim` does."""
        with self._lock:
            found = self._held_one(preview_id, member, system, tab)
            del self._previews[preview_id]
            return found[1]

    def release(self, preview_id: str) -> None:
        """Hold the applying preview ``preview_id`` again, as old as it was:
        its write failed."""
        with self._lock:
            found = self._applying.pop(preview_id, None)
            if found is not None:
                self._previews[preview_id] = found

    def finish(self, preview_id: str) -> None:
        """Forget the preview ``preview_id``, applying or held."""
        with self._lock:
            self._applying.pop(preview_id, None)
            self._previews.pop(preview_id, None)

    def held(self, *, member: str | None, system: str, tab: str) -> set[str]:
        """The ids of the previews held for ``member`` in the view ``tab`` of
        ``system``, not being applied."""
        with self._lock:
            self._expire(self._clock())
            return _ids(self._previews, (member, system, tab))

    def applying(self, *, member: str | None, system: str, tab: str) -> set[str]:
        """The ids of the previews of ``member`` in the view ``tab`` of
        ``system`` being applied."""
        with self._lock:
            return _ids(self._applying, (member, system, tab))

    def drop_thread(self, *, member: str | None, system: str, tab: str) -> None:
        """Drop every preview held for ``member`` in the view ``tab`` of
        ``system``; those being applied are applied."""
        with self._lock:
            for preview_id in _ids(self._previews, (member, system, tab)):
                del self._previews[preview_id]

    def _held_one(
        self, preview_id: str, member: str | None, system: str, tab: str
    ) -> tuple[float, Preview]:
        self._expire(self._clock())
        thread = (member, system, tab)
        applying = self._applying.get(preview_id)
        if applying is not None and _thread(applying[1]) == thread:
            raise Applying(BEING_APPLIED)
        found = self._previews.get(preview_id)
        if found is None or _thread(found[1]) != thread:
            raise Gone(GONE)
        return found

    def _expire(self, now: float) -> None:
        for preview_id, (made, _) in list(self._previews.items()):
            if now - made >= self._ttl:
                del self._previews[preview_id]


def _thread(preview: Preview) -> tuple[str | None, str, str]:
    return preview.member, preview.system, preview.tab


def _ids(
    kept: Mapping[str, tuple[float, Preview]], thread: tuple[str | None, str, str]
) -> set[str]:
    return {preview_id for preview_id, (_, p) in kept.items() if _thread(p) == thread}
