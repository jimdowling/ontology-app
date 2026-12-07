# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""A member other than the system's owner reads the wwi order desk's files
as Hopsworks says HopsFS lets their own user read them, asked through the
files access endpoint, and nothing when it cannot say."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from auto_ontology.documents import access as access_module
from auto_ontology.documents.access import AccessUnknown, MemberAccess, Unreadable
from auto_ontology.documents.tests.fakes import Files, dataset_files

WHEN = datetime(2026, 12, 1, tzinfo=UTC)
DOCS = "Resources/wwi_documents"


def _desk() -> Files:
    files = Files()
    for name in ("wwi_handbook.md", "wwi_minutes.md", "board/wwi_board_pack.md"):
        files.put(f"{DOCS}/{name}", b"# Desk\n", WHEN)
    return files


def test_two_members_are_answered_as_hopsfs_answers_each_of_them(monkeypatch) -> None:
    """The minutes are group-readable in their mode, the ACL's mask, and an
    ACL entry refuses them to the curator alone: the planner reads them,
    the curator does not, and neither is judged from the mode."""
    files = _desk()
    files.refused["curator"] = {f"{DOCS}/wwi_minutes.md", f"{DOCS}/board"}
    listed, _ = dataset_files(monkeypatch, files)
    curator = MemberAccess(listed, "curator")
    planner = MemberAccess(listed, "planner")

    assert curator.readable(f"{DOCS}/wwi_handbook.md").path == f"{DOCS}/wwi_handbook.md"
    assert curator.readable(f"{DOCS}/gone.md") is None
    with pytest.raises(Unreadable, match=f"^You cannot read {DOCS}/wwi_minutes.md$"):
        curator.readable(f"{DOCS}/wwi_minutes.md")
    with pytest.raises(Unreadable, match=f"^You cannot list {DOCS}/board$"):
        curator.readable(f"{DOCS}/board")
    with pytest.raises(Unreadable, match=f"cannot read {DOCS}/board/wwi_board_pack"):
        curator.readable(f"{DOCS}/board/wwi_board_pack.md")
    assert planner.readable(f"{DOCS}/wwi_minutes.md") is not None
    assert planner.readable(f"{DOCS}/board/wwi_board_pack.md") is not None

    named = MemberAccess(listed, "curator", addressed=False)
    with pytest.raises(Unreadable, match=f"^curator cannot read {DOCS}/wwi_minutes"):
        named.readable(f"{DOCS}/wwi_minutes.md")


def test_each_path_is_asked_once_in_pages(monkeypatch) -> None:
    files = _desk()
    listed, _ = dataset_files(monkeypatch, files)
    monkeypatch.setattr(access_module, "PAGE", 2)
    access = MemberAccess(listed, "curator")
    found = listed.list(DOCS)

    assert access.screen(found) == found
    assert access.screen(found) == found
    assert [paths for _, paths in files.asked] == [
        [f"{DOCS}/board/wwi_board_pack.md", f"{DOCS}/wwi_handbook.md"],
        [f"{DOCS}/wwi_minutes.md"],
    ]


def test_nothing_is_guessed_when_hopsworks_cannot_say(monkeypatch) -> None:
    """Hopsworks not answering refuses the path; a user who is no longer a
    member of the project reads nothing."""
    files = _desk()
    listed, _ = dataset_files(monkeypatch, files)
    files.down = True
    access = MemberAccess(listed, "curator")
    with pytest.raises(AccessUnknown, match="could not say whether you may read"):
        access.readable(f"{DOCS}/wwi_handbook.md")
    with pytest.raises(AccessUnknown):
        access.screen(listed.list(DOCS))

    files.down = False
    files.strangers.add("former")
    gone = MemberAccess(listed, "former")
    assert gone.screen(listed.list(DOCS)) == []
    with pytest.raises(Unreadable):
        gone.readable(DOCS)


def test_a_screened_listing_asks_once_a_page_and_does_not_list_a_closed_directory(
    monkeypatch,
) -> None:
    files = _desk()
    files.refused["curator"] = {f"{DOCS}/board"}
    listed, api = dataset_files(monkeypatch, files)
    access = MemberAccess(listed, "curator")

    found = listed.list(DOCS, screen=access.screen)

    assert [info.path for info in found] == [
        f"{DOCS}/wwi_handbook.md",
        f"{DOCS}/wwi_minutes.md",
    ]
    assert files.asked == [
        (
            "curator",
            [f"{DOCS}/board", f"{DOCS}/wwi_handbook.md", f"{DOCS}/wwi_minutes.md"],
        )
    ]
    assert (f"{DOCS}/board", 0) not in api.pages


def test_a_denial_counts_from_the_directory_asked_below_and_only_once_answered(
    monkeypatch,
) -> None:
    """The curator may not list the board's folder: a pack in it is denied
    from the desk's directory down, not from the pack's own folder alone,
    and a file Hopsworks was not asked about, or could not answer for, is
    not."""
    files = _desk()
    files.refused["curator"] = {f"{DOCS}/board"}
    listed, _ = dataset_files(monkeypatch, files)
    access = MemberAccess(listed, "curator")
    pack = f"{DOCS}/board/wwi_board_pack.md"
    assert not access.denied(pack, DOCS)

    listed.list(DOCS, screen=access.screen)

    assert access.denied(pack, DOCS)
    assert access.denied(f"{DOCS}/board", f"{DOCS}/board")
    assert not access.denied(pack, pack)
    assert not access.denied(f"{DOCS}/wwi_minutes.md", DOCS)
    files.down = True
    with pytest.raises(AccessUnknown):
        access.readable(DOCS)
    assert not access.denied(DOCS, DOCS)
