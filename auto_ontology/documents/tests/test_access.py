# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""A member other than the system's owner reads the wwi order desk's files
as the group and mode bits the dataset API reports to the owner allow."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from auto_ontology.documents.access import MemberAccess, Unreadable, granted_by
from auto_ontology.documents.tests.fakes import Files, dataset_files

WHEN = datetime(2026, 12, 1, tzinfo=UTC)
DOCS = "Resources/wwi_documents"


def test_a_mode_grants_its_group_and_everyone_else_their_bits() -> None:
    assert granted_by("rwxrwx--T", group=True) == "rwx"
    assert granted_by("rwxrwx--T", group=False) == ""
    assert granted_by("rwxr-x--t", group=True) == "rx"
    assert granted_by("rwxr-x--t", group=False) == "x"
    assert granted_by("rw-r-----", group=True) == "r"
    assert granted_by("rw-------", group=True) == ""
    assert granted_by(None, group=True) == ""


def test_a_member_reads_by_the_group_bits_of_their_datasets_group_alone(
    monkeypatch,
) -> None:
    files = Files()
    for name in ("wwi_handbook.md", "wwi_salaries.md", "wwi_minutes.md"):
        files.put(f"{DOCS}/{name}", b"# Desk\n", WHEN)
    files.put(f"{DOCS}/board/wwi_board_pack.md", b"# Board\n", WHEN)
    files.put(f"{DOCS}/open/wwi_notice.md", b"# Notice\n", WHEN)
    files.modes[f"{DOCS}/wwi_salaries.md"] = ("sales__Resources", "rw-------")
    files.modes[f"{DOCS}/wwi_minutes.md"] = ("sales__board", "rw-r-----")
    files.modes[f"{DOCS}/board"] = ("sales__Resources", "rwx------")
    files.modes[f"{DOCS}/open"] = ("sales__board", "rwx---r-x")
    files.modes[f"{DOCS}/open/wwi_notice.md"] = ("sales__board", "rw----r--")
    listed, api = dataset_files(monkeypatch, files)
    access = MemberAccess(listed)

    assert access.readable(f"{DOCS}/wwi_handbook.md").path == (
        f"{DOCS}/wwi_handbook.md"
    )
    assert access.readable(f"{DOCS}/open/wwi_notice.md") is not None
    assert access.readable(f"{DOCS}/gone.md") is None
    with pytest.raises(Unreadable, match=f"You cannot read {DOCS}/wwi_salaries.md"):
        access.readable(f"{DOCS}/wwi_salaries.md")
    with pytest.raises(Unreadable, match=f"You cannot read {DOCS}/wwi_minutes.md"):
        access.readable(f"{DOCS}/wwi_minutes.md")
    with pytest.raises(Unreadable, match=f"You cannot list {DOCS}/board"):
        access.readable(f"{DOCS}/board")
    with pytest.raises(Unreadable, match=f"You cannot open {DOCS}/board, which"):
        access.readable(f"{DOCS}/board/wwi_board_pack.md")
    with pytest.raises(Unreadable, match=f"You cannot open {DOCS}/board, which"):
        access.readable(f"{DOCS}/board/gone.md")

    files.modes["Resources"] = ("sales__Resources", "rwx------")
    with pytest.raises(Unreadable, match="You cannot open Resources, which"):
        MemberAccess(listed).readable(f"{DOCS}/wwi_handbook.md")
