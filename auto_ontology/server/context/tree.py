# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The files the chat agent reads beside the graph, as it reads them: the
``context/`` and ``views/`` trees of the newest project copy
(:mod:`auto_ontology.store.outline`), which it sees as ``/context/`` and
``/views/``. A copy holds only what every member may read, and is never
written again."""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Any

from auto_ontology.store import outline, project_copy
from auto_ontology.store.files import CHECKPOINT_PREFIX

TREES = (outline.CONTEXT, outline.VIEWS)
#: Bytes of a file shown; the views of a large ontology stay well under it.
MAX_BYTES = 2_000_000


class Refused(ValueError):
    """A path outside the two trees."""


def _copies() -> Path:
    from auto_ontology.hopsworks import config, ontology_store

    return ontology_store.project_copy_root(config.load())


def _newest(root: Path | None) -> Path | None:
    found = project_copy.latest(_copies() if root is None else root)
    if found is None or not any((found / tree).is_dir() for tree in TREES):
        return None
    return found


def _generation(copy: Path) -> int | None:
    head = copy.name.removeprefix(CHECKPOINT_PREFIX).split("-", 1)[0]
    return int(head) if head.isdigit() else None


def listing(root: Path | None = None) -> dict[str, Any]:
    """``generation``, that of the newest copy holding the trees, and
    ``files``, each with its ``path`` (``context/...`` or ``views/...``) and
    ``size`` in bytes, sorted by path. No generation and no files before such
    a copy is built."""
    copy = _newest(root)
    if copy is None:
        return {"generation": None, "files": []}
    files = [
        {"path": found.relative_to(copy).as_posix(), "size": found.stat().st_size}
        for tree in TREES
        if (copy / tree).is_dir()
        for found in (copy / tree).rglob("*")
        if found.is_file()
    ]
    return {
        "generation": _generation(copy),
        "files": sorted(files, key=lambda file: file["path"]),
    }


def read(path: str, root: Path | None = None) -> str | None:
    """The text of the file at ``path`` in the newest copy, cut at
    :data:`MAX_BYTES`; ``None`` when there is none. Raises :class:`Refused`
    for a path outside ``context/`` and ``views/``."""
    parts = PurePosixPath(path).parts
    if len(parts) < 2 or parts[0] not in TREES or ".." in parts:
        raise Refused(f"{path} is not a file under context/ or views/")
    copy = _newest(root)
    if copy is None:
        return None
    found = copy.joinpath(*parts)
    if not found.is_file():
        return None
    with found.open("rb") as file:
        return file.read(MAX_BYTES).decode("utf-8", errors="replace")
