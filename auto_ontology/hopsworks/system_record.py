# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""What the jobs record in the system's ``system.yaml`` (plan D49).

Under ``sources``, each Trino catalog and each mounted feature group the
system uses, with whether the system created it or found it; under
``semantic_project``, the system's semantic project by its id and root::

    sources:
      catalogs:
        - {catalog: proj__sales_mysql, data_source: sales_mysql, created: true}
      mounts:
        - {feature_group: sales_orders, version: 1, id: 1043,
           data_source: sales_mysql, table: ontmount.sales_orders, created: true}
    semantic_project:
      {id: 2052, name: sales_ontology, root: Resources/ontology/sales/semantic,
       created: true}

Teardown deletes only what was created, and finds the semantic project by its
id; the stage extends only the mounts it created. The file is changed as every writer of it changes it
(``hopsworks.cli.system_doc``): under its directory's write lock, read, changed,
written to a temporary file and renamed only while it is still the version
read. A system whose ``system.yaml`` is not where ``ontology.yaml`` is, as
when the job downloaded its configuration, records nothing and says so once.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import socket
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

FILE = "system.yaml"
SEMANTIC_PROJECT = "semantic_project"
_WRITE_LOCK = ".system.yaml.lock"
_STALE_WRITE_LOCK = 30.0
_ATTEMPTS = 5


class SystemRecord:
    """The ``sources`` block of ``system.yaml`` in ``directory``."""

    def __init__(self, directory: Path) -> None:
        self._path = directory / FILE
        self._warned = False

    def created_mounts(self) -> set[tuple[str, int]]:
        """``(feature group, version)`` of every mount the system created."""
        return {
            (str(mount["feature_group"]), int(mount["version"]))
            for mount in self._block().get("mounts") or ()
            if mount.get("created")
        }

    def recorded_mounts(self) -> set[tuple[str, int]]:
        """``(feature group, version)`` of every mount the system recorded,
        created or found."""
        return {
            (str(mount["feature_group"]), int(mount["version"]))
            for mount in self._block().get("mounts") or ()
        }

    def catalog(self, name: str, data_source: str, created: bool) -> None:
        self._keep(
            "catalogs",
            {"catalog": name, "data_source": data_source, "created": created},
            ("catalog",),
        )

    def mount(
        self,
        name: str,
        version: int,
        feature_group_id: int,
        data_source: str,
        table: str,
        created: bool,
    ) -> None:
        self._keep(
            "mounts",
            {
                "feature_group": name,
                "version": version,
                "id": feature_group_id,
                "data_source": data_source,
                "table": table,
                "created": created,
            },
            ("feature_group", "version"),
        )

    def semantic_project(self) -> dict[str, Any] | None:
        """The recorded semantic project: ``id``, ``name``, ``root`` and
        ``created``; ``None`` before one is recorded."""
        found = self._document().get(SEMANTIC_PROJECT)
        return dict(found) if isinstance(found, dict) else None

    def record_semantic_project(
        self, project_id: int, name: str, root: str, created: bool
    ) -> None:
        """Record the system's semantic project; one recorded as created
        stays created."""
        if not self._exists():
            return

        def change(doc: dict[str, Any]) -> None:
            before = doc.get(SEMANTIC_PROJECT) or {}
            doc[SEMANTIC_PROJECT] = {
                "id": project_id,
                "name": name,
                "root": root,
                "created": created
                or (bool(before.get("created")) and before.get("id") == project_id),
            }

        _update(self._path, change)

    def _document(self) -> dict[str, Any]:
        text = _text(self._path)
        return (yaml.safe_load(text) if text else None) or {}

    def _block(self) -> dict[str, Any]:
        return self._document().get("sources") or {}

    def _exists(self) -> bool:
        if self._path.is_file():
            return True
        if not self._warned:
            logger.warning(
                "%s does not exist; the catalogs, mounts and semantic project are not "
                "recorded",
                self._path,
            )
            self._warned = True
        return False

    def _keep(self, kind: str, entry: dict[str, Any], key: tuple[str, ...]) -> None:
        """Add ``entry`` to the ``kind`` list, or update the one with its
        ``key``; one that says ``created`` stays created."""
        if not self._exists():
            return

        def change(doc: dict[str, Any]) -> None:
            entries = doc.setdefault("sources", {}).setdefault(kind, [])
            for stored in entries:
                if all(stored.get(part) == entry[part] for part in key):
                    created = bool(stored.get("created")) or entry["created"]
                    stored.update(entry, created=created)
                    return
            entries.append(entry)

        _update(self._path, change)


def _text(path: Path) -> str | None:
    try:
        return path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        return None


def _sha256(text: str | None) -> str | None:
    return None if text is None else hashlib.sha256(text.encode("utf-8")).hexdigest()


def _update(path: Path, change: Callable[[dict[str, Any]], None]) -> None:
    """Apply ``change`` to the document at ``path`` as ``system_doc.update``
    does. Raises ``RuntimeError`` when the file kept changing under it."""
    for _ in range(_ATTEMPTS):
        with _write_lock(path.parent):
            text = _text(path)
            doc = (yaml.safe_load(text) if text else None) or {}
            change(doc)
            new = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=100)
            fd, tmp = tempfile.mkstemp(
                dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="") as out:
                    out.write(new)
                    out.flush()
                    os.fsync(out.fileno())
                if _sha256(_text(path)) == _sha256(text):
                    os.replace(tmp, path)
                    return
            finally:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(tmp)
    raise RuntimeError(f"{path} kept changing while it was being written")


@contextlib.contextmanager
def _write_lock(directory: Path, wait: float = 15.0) -> Iterator[None]:
    path = directory / _WRITE_LOCK
    deadline = time.monotonic() + wait
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            with contextlib.suppress(FileNotFoundError):
                if time.time() - path.stat().st_mtime > _STALE_WRITE_LOCK:
                    path.unlink()
                    continue
            if time.monotonic() > deadline:
                raise RuntimeError(f"{path} is held by another writer") from None
            time.sleep(0.05)
            continue
        os.write(fd, f"auto-ontology@{socket.gethostname()}:{os.getpid()}".encode())
        os.close(fd)
        break
    try:
        yield
    finally:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()


def configured_record() -> SystemRecord:
    """The record of the system the process runs for."""
    from auto_ontology.hopsworks.config import system_directory

    return SystemRecord(system_directory())
