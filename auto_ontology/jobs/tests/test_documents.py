# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The documents job over the wwi example documents, with the feature store,
the files, the embedding model and the vision model faked."""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime
from typing import Any

import pytest

from auto_ontology.documents.access import MemberAccess
from auto_ontology.documents.guard import Guard
from auto_ontology.documents.model import SCAN, EntryKinds, document_id
from auto_ontology.documents.scan import FAILED, SCANNED, SKIPPED, Reading
from auto_ontology.documents.sources import DOWNLOAD_CHUNK
from auto_ontology.documents.store import DocumentStore
from auto_ontology.documents.tests.fakes import ApiError, dataset_files, embedding
from auto_ontology.documents.tests.world import (
    ENTRIES,
    NOTICE,
    POLICY,
    ROOT,
    Vision,
    World,
)


@pytest.fixture
def world() -> World:
    return World()


def test_the_first_run_reads_splits_scans_and_embeds_every_document(world) -> None:
    report = world.run(ENTRIES)
    assert (report.documents, report.read, report.unchanged, report.failed) == (
        5,
        5,
        0,
        0,
    )
    store = world.store()
    rows = store.documents()
    assert {row.path for row in rows.values()} == set(world.files.files)
    notice = rows[document_id(NOTICE)]
    assert (notice.kinds, notice.pages, notice.pages_without_text) == ("guide", 2, 1)
    assert (notice.pages_scanned, notice.status) == (1, "read")
    assert rows[document_id(f"{ROOT}/wwi_handbook.md")].kinds == "glossary,guide"

    (record,) = store.pages(document_id(NOTICE))
    assert (record.page, record.state, record.model) == (2, SCANNED, "openai/gpt-5.4")
    scanned = [p for p in store.passages(document_id(NOTICE)) if p.origin == SCAN]
    assert [(p.page, p.text) for p in scanned] == [(2, POLICY)]

    total = sum(row.passages for row in rows.values())
    assert report.passages_written == report.passages_embedded == total
    assert (report.scanned, report.pages_scanned, report.scan_budget_left) == (
        1,
        1,
        199,
    )
    assert report.passages_waited == 0.0
    guide = store.passages(document_id(f"{ROOT}/wwi_order_guide.docx"))
    target = next(p for p in guide if "credit note" in p.text)
    hits = store.find_neighbors(embedding(f"{target.heading}\n\n{target.text}"), k=3)
    assert hits[0].passage.passage_id == target.passage_id
    assert (hits[0].passage.heading, hits[0].passage.page) == (target.heading, 0)
    assert sorted(report.changed) == sorted(rows)


def test_a_second_run_over_unchanged_files_reads_and_sends_nothing(world) -> None:
    world.run(ENTRIES)
    report = world.run(ENTRIES)
    assert (report.read, report.unchanged, report.passages_written) == (0, 5, 0)
    assert world.files.reads == []
    assert world.embedder.texts == []
    assert world.vision.sent == 1
    assert report.pages_scanned == 1


def test_files_listed_in_milliseconds_are_neither_read_nor_rewritten_again(
    world, monkeypatch
) -> None:
    """The online table keeps a modification time to the second."""
    listed = datetime(2026, 12, 2, 14, 5, 30, 112000, tzinfo=UTC)
    for path, (data, _) in list(world.files.files.items()):
        world.files.put(path, data, listed)
    world.run(ENTRIES)
    written: list = []
    write = DocumentStore.write_documents

    def recording(store: DocumentStore, rows: list) -> None:
        written.extend(rows)
        write(store, rows)

    monkeypatch.setattr(DocumentStore, "write_documents", recording)
    report = world.run(ENTRIES)
    assert (report.read, report.unchanged) == (0, 5)
    assert world.files.reads == []
    assert written == []


def test_a_changed_file_keeps_the_vectors_of_its_unchanged_passages(world) -> None:
    world.run(ENTRIES)
    path = f"{ROOT}/wwi_handbook.md"
    store = world.store()
    before = {p.passage_id: p for p in store.passages(document_id(path))}
    text = world.files.files[path][0].decode()
    changed = text.replace("One row per customer.", "One row per customer account.")
    world.files.put(path, changed.encode(), datetime(2026, 12, 2, tzinfo=UTC))

    report = world.run(ENTRIES)
    assert (report.read, report.unchanged) == (1, 4)
    assert report.passages_embedded == 1
    assert world.embedder.texts[0].endswith(
        "| `account_opened` | The day the customer's account was opened. |"
    )
    after = {p.passage_id: p for p in store.passages(document_id(path))}
    assert set(after) == set(before)


def test_a_removed_file_loses_its_passages_ledger_and_row(world) -> None:
    world.run(ENTRIES)
    del world.files.files[NOTICE]
    report = world.run(ENTRIES)
    assert report.removed == 1
    store = world.store()
    assert document_id(NOTICE) not in store.documents()
    assert store.passages(document_id(NOTICE)) == []
    assert store.pages(document_id(NOTICE)) == []
    assert report.passages_deleted == 2


def test_an_entry_that_cannot_be_listed_keeps_its_documents(world) -> None:
    world.run(ENTRIES)
    world.files.unlistable.add(f"{ROOT}/notices")
    report = world.run(ENTRIES)
    assert report.removed == 0
    assert document_id(NOTICE) in world.store().documents()
    assert report.failures == [
        {
            "path": f"{ROOT}/notices",
            "error": f"not listed: listing {ROOT}/notices failed",
        }
    ]


SYSTEM = "Users/meb10000/sales-ontology"
NOTES = "Users/colleague/private/wwi_notes.md"
CHAT = f"{SYSTEM}/chats/1/wwi_answer.md"
OWN = f"{SYSTEM}/wwi_documents/wwi_desk.md"


def test_an_entry_the_path_guard_refuses_is_a_failure_and_none_of_its_files_is_read(
    world,
) -> None:
    """A hand-written or older ontology.yaml cannot have another member's
    home, the system's chats or a full path read; the other entries are
    read, and the refused entry's documents are kept as an unlisted
    entry's are."""
    for path in (NOTES, CHAT, OWN):
        world.files.put(path, b"# Desk\nThe wwi order desk opens at eight.\n")
    refused = [
        {"path": "Users/colleague/private", "kinds": ["guide"]},
        {"path": f"{SYSTEM}/chats", "kinds": ["guide"]},
        {"path": f"Projects/sales/{ROOT}", "kinds": ["guide"]},
        {"path": "Users/meb10000", "kinds": ["guide"]},
    ]
    entries = [*ENTRIES, {"path": f"{SYSTEM}/wwi_documents", "kinds": ["guide"]}]
    lenient = Guard(SYSTEM, "colleague")
    world.run([*entries, refused[0]], guard=lenient)
    assert document_id(NOTES) in world.store().documents()

    # Listing one would fail it as not listed instead of refused.
    world.files.unlistable.update(entry["path"] for entry in refused)
    report = world.run([*entries, *refused], guard=Guard(SYSTEM, "meb10000"))

    assert [(f["path"], f["error"].split(":")[0]) for f in report.failures] == [
        (entry["path"], "refused") for entry in refused
    ]
    assert not {NOTES, CHAT} & set(world.files.reads)
    assert OWN in world.files.reads
    documents = world.store().documents()
    assert document_id(NOTES) in documents
    assert document_id(CHAT) not in documents
    assert document_id(NOTICE) in documents
    assert report.removed == 0


class _Lenient(Guard):
    """The guard before it looked below an entry: every child is read."""

    def refusal(self, path: str) -> str | None:
        return None


def test_a_child_the_guard_refuses_is_skipped_however_it_is_reached(
    world, monkeypatch
) -> None:
    """The picker hides a name with a % and a directory with a :, so the
    wwi directory that holds them reads neither, and lists nothing below
    the directory; one read before loses its documents. Named on its own,
    the file is a refused entry."""
    hidden = f"{ROOT}/50%-complete.md"
    folder = f"{ROOT}/desk:archive"
    archived = f"{folder}/wwi_orders.md"
    world.files.put(hidden, b"# Desk\nThe wwi order desk opens at eight.\n")
    world.files.put(archived, b"# Orders\nThe wwi order desk closes at five.\n")
    listed, api = dataset_files(monkeypatch, world.files)
    assert world.run(ENTRIES, files=listed, guard=_Lenient(None, None)).read == 7
    api.pages.clear()

    report = world.run(ENTRIES, files=listed)

    assert sorted(skipped["path"] for skipped in report.skipped) == [hidden, folder]
    assert all("not a path in the project" in s["reason"] for s in report.skipped)
    assert (report.documents, report.failures, report.removed) == (5, [], 2)
    assert world.files.reads == []
    assert folder not in {path for path, _ in api.pages}
    documents = world.store().documents()
    assert not {document_id(hidden), document_id(archived)} & set(documents)

    direct = world.run([{"path": hidden, "kinds": ["guide"]}], files=listed)
    assert [(f["path"], f["error"].split(":")[0]) for f in direct.failures] == [
        (hidden, "refused")
    ]
    assert direct.skipped == [] and world.files.reads == []


def test_a_stored_document_the_guard_refuses_now_is_never_read_for_extraction(
    world,
) -> None:
    """Upgraded from before the guard looked below an entry: a wwi guide
    with a % in its name, and another member's notes, were indexed and are
    due for extraction. While the guide's directory cannot be listed and
    the notes' entry is refused, both rows are kept, and extraction
    downloads neither and asks the model nothing; each is named in
    ``skipped``."""
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.guard import PathRefused
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.infra.mysql import store_configured
    from auto_ontology.jobs.documents import extract_and_write

    if not store_configured():
        pytest.skip("MYSQL_* not set")
    desk = f"{ROOT}/desk"
    guide = f"{desk}/50%-wwi_order_guide.md"
    world.files.put(guide, b"# Order desk\nThe wwi order desk opens at eight.\n")
    world.files.put(NOTES, b"# Desk\nThe wwi order desk closes at five.\n")
    entries = [
        {"path": desk, "kinds": ["guide"]},
        {"path": "Users/colleague/private", "kinds": ["guide"]},
    ]
    assert world.run(entries, guard=_Lenient(SYSTEM, "colleague")).read == 2

    world.files.unlistable.add(desk)
    report = world.run(entries, guard=Guard(SYSTEM, "meb10000"))
    assert [(f["path"], f["error"].split(":")[0]) for f in report.failures] == [
        (desk, "not listed"),
        ("Users/colleague/private", "refused"),
    ]
    stored = world.store().documents()
    assert {document_id(guide), document_id(NOTES)} <= set(stored)
    with pytest.raises(PathRefused):
        world.last.pending(stored[document_id(guide)])

    model = oracle_model()
    extraction = extract_and_write(world.last, model, budget=10)

    assert world.files.reads == []
    assert (model.usage.calls, extraction["documents"]) == (0, 0)
    skipped = {s["path"]: s["reason"] for s in world.last.report.skipped}
    assert set(skipped) == {guide, NOTES}
    assert "not a path in the project" in skipped[guide]
    assert skipped[NOTES].startswith("its entry Users/colleague/private is refused")
    assert not {document_id(guide), document_id(NOTES)} & set(graph.extracted())


#: The wwi documents as an entry the curator, not the owner, added.
ADDED = [{"path": ROOT, "kinds": ["glossary", "guide"], "added_by": "curator"}]
BOARD = f"{ROOT}/board/wwi_board_minutes.md"


def _as_member(world: World) -> dict:
    """What the job is given to ask Hopsworks what a member may read: what
    ``world``'s files say HopsFS lets them read."""
    return {
        "member_access": lambda member: MemberAccess(
            world.files, member, ask=world.files.access, addressed=False
        ),
        "guard": Guard(SYSTEM, "meb10000"),
    }


def test_of_an_entry_a_member_added_the_run_reads_what_they_may_read_now(
    world,
) -> None:
    """The run reads as the owner. Minutes the curator may not read, added
    after the curator added the entry, are not read, and the notice they
    may no longer read leaves the index; the owner's own entry over the
    same directory reads both."""
    first = world.run(ADDED, **_as_member(world))
    assert first.failures == []
    assert document_id(NOTICE) in world.store().documents()
    world.files.put(BOARD, b"# Board\nThe wwi board meets on Mondays.\n")
    world.files.refused["curator"] = {f"{ROOT}/board", NOTICE}
    world.files.asked.clear()

    report = world.run(ADDED, **_as_member(world))

    assert (report.failures, report.removed) == ([], 1)
    assert BOARD not in world.files.reads
    stored = world.store().documents()
    assert document_id(NOTICE) not in stored and document_id(BOARD) not in stored
    assert {member for member, _ in world.files.asked} == {"curator"}
    owned = [{"path": ROOT, "kinds": ["glossary", "guide"], "added_by": "meb10000"}]
    world.files.asked.clear()
    mine = world.run(owned, **_as_member(world))
    assert (mine.failures, world.files.asked) == ([], [])
    assert {document_id(NOTICE), document_id(BOARD)} <= set(world.store().documents())


def test_an_entry_whose_member_may_not_read_its_path_reads_nothing(world) -> None:
    world.run(ADDED, **_as_member(world))
    world.files.refused["curator"] = {ROOT}
    world.files.strangers.add("former")

    report = world.run(ADDED, **_as_member(world))

    assert report.failures == []
    assert report.skipped == [{"path": ROOT, "reason": f"curator cannot list {ROOT}"}]
    assert world.store().documents() == {}
    gone = [{**ADDED[0], "added_by": "former"}]
    world.run(ENTRIES)
    assert world.run(gone, **_as_member(world)).skipped[0]["path"] == ROOT
    assert world.store().documents() == {}


def test_while_hopsworks_cannot_say_a_members_entry_is_neither_read_nor_emptied(
    world,
) -> None:
    """Hopsworks not answering, or no way to ask it, leaves the entry as one
    that could not be listed: its documents stay, nothing of it is read,
    and its stored documents are not downloaded for extraction."""
    from auto_ontology.documents.guard import PathRefused

    world.run(ADDED, **_as_member(world))
    kept = set(world.store().documents())
    world.files.down = True

    report = world.run(ADDED, **_as_member(world))

    ((failure,),) = [report.failures]
    assert failure["path"] == ROOT
    assert "Hopsworks could not say whether curator may read" in failure["error"]
    assert world.files.reads == []
    stored = world.store().documents()
    assert set(stored) == kept
    with pytest.raises(PathRefused, match="curator, who added its entry, may not"):
        world.last.pending(stored[document_id(NOTICE)])
    unasked = world.run(ADDED, guard=Guard(SYSTEM, "meb10000"))
    assert (
        "nothing asks Hopsworks what curator may read" in unasked.failures[0]["error"]
    )
    assert set(world.store().documents()) == kept


NOTICES = f"{ROOT}/notices"
ARCHIVED = f"{NOTICES}/archive/wwi_old_returns_notice.md"
#: The owner's entry over the wwi documents, and one over their notices,
#: which the curator added.
NESTED = [
    {"path": ROOT, "kinds": ["glossary", "guide"]},
    {"path": NOTICES, "kinds": ["guide"], "added_by": "curator"},
]


@pytest.mark.parametrize(
    "refused", [NOTICES, NOTICE, f"{NOTICES}/archive"], ids=["entry", "file", "folder"]
)
def test_what_hopsworks_says_the_adder_of_its_entry_may_not_read_leaves_the_index(
    world, monkeypatch, refused: str
) -> None:
    """The owner's entry over the wwi documents still lists the notices
    once the curator, who added the notices' entry, may not read the
    notices' directory, a notice, or a folder of them: those the curator
    may not read leave the index, and the owner's entry does not read them
    in their place."""
    world.files.put(ARCHIVED, b"# Returns\nThe wwi desk took returns for 14 days.\n")
    listed, _ = dataset_files(monkeypatch, world.files)
    first = world.run(NESTED, files=listed, **_as_member(world))
    assert first.failures == []
    assert {document_id(NOTICE), document_id(ARCHIVED)} <= set(
        world.store().documents()
    )
    world.files.refused["curator"] = {refused}
    gone = {p for p in (NOTICE, ARCHIVED) if p.startswith(refused)}

    report = world.run(NESTED, files=listed, **_as_member(world))

    assert (report.failures, report.removed) == ([], len(gone))
    assert not set(world.files.reads) & gone
    stored = {row.path for row in world.store().documents().values()}
    assert not stored & gone
    assert {NOTICE, ARCHIVED} - gone <= stored
    assert f"{ROOT}/wwi_handbook.md" in stored


@pytest.mark.parametrize("disagreement", ["not listed", "unanswered", "missing"])
def test_a_listing_that_disagrees_with_a_broader_one_keeps_the_documents(
    world, monkeypatch, disagreement: str
) -> None:
    """The owner's entry over the wwi documents lists the notice, while
    the notices' entry, which the curator added, could not be listed,
    Hopsworks could not say what the curator may read, or its listing does
    not name the notice: nothing says the curator may not read it, so its
    passages stay, and it is not read under the owner's entry."""
    first = world.run(NESTED, **_as_member(world))
    assert first.failures == []
    kept = world.store().documents()[document_id(NOTICE)]
    if disagreement == "not listed":
        world.files.unlistable.add(NOTICES)
    elif disagreement == "unanswered":
        world.files.down = True
    else:
        listing = world.files.list

        def without_the_notice(path: str, *args: Any, **kwargs: Any) -> list:
            found = listing(path, *args, **kwargs)
            return [i for i in found if path != NOTICES or i.path != NOTICE]

        monkeypatch.setattr(world.files, "list", without_the_notice)

    report = world.run(NESTED, **_as_member(world))

    assert report.removed == 0
    assert NOTICE not in world.files.reads
    assert world.store().documents()[document_id(NOTICE)] == kept
    assert [f["path"] for f in report.failures] == (
        [] if disagreement == "missing" else [NOTICES]
    )


HANDBOOK = f"{ROOT}/wwi_handbook.md"
#: The handbook named on its own, with the notices.
NAMED = [{"path": HANDBOOK, "kinds": ["glossary", "guide"]}, ENTRIES[1]]


def test_a_named_file_that_is_gone_loses_its_documents_and_an_error_keeps_them(
    world, monkeypatch
) -> None:
    listed, api = dataset_files(monkeypatch, world.files)
    assert world.run(NAMED, files=listed).read == 2
    del world.files.files[HANDBOOK]
    notices = f"{ROOT}/notices"
    api.errors[notices] = ApiError(notices, 500, 110002)

    report = world.run(NAMED, files=listed)

    assert report.removed == 1 and report.passages_deleted > 0
    store = world.store()
    assert set(store.documents()) == {document_id(NOTICE)}
    assert store.passages(document_id(HANDBOOK)) == []
    assert store.passages(document_id(NOTICE)) != []
    assert [f["path"] for f in report.failures] == [notices]


def test_a_named_file_that_is_gone_leaves_the_graph(world, monkeypatch) -> None:
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.infra.mysql import store_configured
    from auto_ontology.jobs.documents import extract_and_write

    if not store_configured():
        pytest.skip("MYSQL_* not set")
    listed, _ = dataset_files(monkeypatch, world.files)
    entries = NAMED[:1]
    world.run(entries, files=listed)
    extract_and_write(world.last, oracle_model())
    assert document_id(HANDBOOK) in graph.extracted()
    assert graph.list_items(kinds=["BusinessRule"]) != []

    del world.files.files[HANDBOOK]
    report = world.run(entries, files=listed)
    extraction = extract_and_write(world.last, oracle_model())

    assert (report.removed, report.failures) == (1, [])
    assert extraction["documents_removed"] == 1
    assert document_id(HANDBOOK) not in graph.extracted()
    assert graph.list_items() == []


def test_a_file_only_a_broader_entry_lists_keeps_its_documents_until_both_agree(
    world, monkeypatch
) -> None:
    """While the handbook is replaced, the dataset API finds nothing at its
    own entry's path and the listing of its directory still names it."""
    listed, api = dataset_files(monkeypatch, world.files)
    entries = [*ENTRIES, NAMED[0]]
    assert world.run(entries, files=listed).read == 5
    store = world.store()
    row = store.documents()[document_id(HANDBOOK)]
    passages = store.passages(document_id(HANDBOOK))
    api.errors[HANDBOOK] = ApiError(HANDBOOK)

    report = world.run(entries, files=listed)

    assert (report.removed, report.passages_deleted, report.read) == (0, 0, 0)
    assert (report.documents, report.failures) == (4, [])
    assert store.documents()[document_id(HANDBOOK)] == row
    assert store.passages(document_id(HANDBOOK)) == passages
    assert world.files.reads == [] and world.embedder.texts == []

    del api.errors[HANDBOOK]
    assert world.run(entries, files=listed).unchanged == 5

    del world.files.files[HANDBOOK]
    report = world.run(entries, files=listed)
    assert report.removed == 1 and report.passages_deleted == len(passages)
    assert document_id(HANDBOOK) not in store.documents()


def test_a_file_larger_than_the_largest_read_is_its_documents_error_only(
    world, monkeypatch
) -> None:
    big = f"{ROOT}/wwi_archive.md"
    world.files.put(big, b"# Archive\n\n" + b"Old orders. " * 10_000)
    report = world.run(ENTRIES, max_bytes=64_000)
    assert big not in world.files.reads
    assert (report.read, report.failed) == (5, 1)
    row = world.store().documents()[document_id(big)]
    assert (row.status, row.passages) == ("failed", 0)
    assert "more than the 64000 read" in row.error

    listed, api = dataset_files(monkeypatch, world.files)
    stale = f"{ROOT}/wwi_stale.md"
    world.files.put(stale, b"x" * (3 * DOWNLOAD_CHUNK))
    api.sizes[stale] = 100
    report = world.run(ENTRIES, files=listed, max_bytes=64_000)
    assert (report.read, report.unchanged, report.failed) == (0, 6, 1)
    (download,) = api.downloads
    assert download.taken <= DOWNLOAD_CHUNK
    assert report.failures == [
        {"path": stale, "error": "the file has more than the 64000 bytes read"}
    ]
    assert world.store().documents()[document_id(stale)].status == "failed"


def test_a_file_too_large_is_read_once_the_largest_read_allows_it(
    world, monkeypatch
) -> None:
    big = f"{ROOT}/wwi_archive.md"
    world.files.put(big, b"# Archive\n\n" + b"Old orders. " * 5_000)
    assert world.run(ENTRIES, max_bytes=40_000).failed == 1
    # Still too large: the listing tells, and nothing is downloaded.
    again = world.run(ENTRIES, max_bytes=50_000)
    assert (again.read, again.failed, world.files.reads) == (0, 1, [])
    row = world.store().documents()[document_id(big)]
    assert row.error == "the file has 60011 bytes, more than the 50000 read"
    # The same limit again: the rejection stands, as an unchanged file.
    same = world.run(ENTRIES, max_bytes=50_000)
    assert (same.read, same.unchanged, same.failed) == (0, 6, 0)

    report = world.run(ENTRIES, max_bytes=128_000)
    assert (report.read, report.unchanged, report.failed) == (1, 5, 0)
    row = world.store().documents()[document_id(big)]
    assert (row.status, row.error, row.passages > 0) == ("read", "", True)
    assert world.run(ENTRIES, max_bytes=128_000).unchanged == 6

    # A file found too large while downloading, its listed size stale.
    listed, api = dataset_files(monkeypatch, world.files)
    stale = f"{ROOT}/wwi_stale.md"
    world.files.put(stale, b"# Stale\n\n" + b"Old orders. " * 8_400)
    api.sizes[stale] = 100
    report = world.run(ENTRIES, files=listed, max_bytes=80_000)
    assert report.failures == [
        {"path": stale, "error": "the file has more than the 80000 bytes read"}
    ]
    assert world.run(ENTRIES, files=listed, max_bytes=80_000).failures == []
    report = world.run(ENTRIES, files=listed, max_bytes=128_000)
    assert report.failures == []
    row = world.store().documents()[document_id(stale)]
    assert (row.status, row.passages > 0) == ("read", True)


def test_an_unreadable_file_is_its_documents_error_only(world) -> None:
    world.files.put(f"{ROOT}/broken.pdf", b"%PDF-1.4 truncated")
    report = world.run(ENTRIES)
    assert (report.read, report.failed) == (5, 1)
    row = world.store().documents()[document_id(f"{ROOT}/broken.pdf")]
    assert (row.status, row.passages) == ("failed", 0)
    assert "cannot be read" in row.error
    again = world.run(ENTRIES)
    assert (again.read, again.unchanged, again.failed) == (0, 6, 0)


def test_a_page_is_skipped_until_a_scan_is_asked_then_scanned_once(world) -> None:
    entries = [{"path": ROOT, "kinds": ["guide"]}]
    report = world.run(entries)
    assert (report.pages_skipped, world.vision.sent) == (1, 0)
    (record,) = world.store().pages(document_id(NOTICE))
    assert record.state == SKIPPED

    report = world.run(entries, scan=[NOTICE])
    assert (report.read, report.scanned, report.pages_scanned) == (0, 1, 1)
    assert world.vision.sent == 1
    passages = world.store().passages(document_id(NOTICE))
    assert [p.text for p in passages if p.origin == SCAN] == [POLICY]

    report = world.run(entries, scan=[document_id(NOTICE)])
    assert (report.scanned, world.vision.sent) == (0, 1)


def test_a_new_version_that_leaves_the_page_alone_keeps_its_scan(world) -> None:
    from pypdf import PdfReader, PdfWriter

    world.run(ENTRIES)
    import io

    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(world.files.files[NOTICE][0])))
    writer.insert_blank_page(width=595, height=842, index=0)
    out = io.BytesIO()
    writer.write(out)
    world.files.put(NOTICE, out.getvalue(), datetime(2026, 12, 2, tzinfo=UTC))

    report = world.run(ENTRIES)
    assert (report.read, report.scanned) == (1, 0)
    assert world.vision.sent == 1
    store = world.store()
    (record,) = store.pages(document_id(NOTICE))
    assert (record.page, record.state) == (3, SCANNED)
    scanned = [p for p in store.passages(document_id(NOTICE)) if p.origin == SCAN]
    assert [(p.page, p.text) for p in scanned] == [(3, POLICY)]
    assert store.documents()[document_id(NOTICE)].pages_scanned == 1


def test_a_refusal_of_images_leaves_the_pages_skipped_and_fails_the_run(world) -> None:
    world.vision = Vision(refuse=True)
    report = world.run(ENTRIES)
    assert "llm.vision_model" in report.refused
    assert report.read == 5
    (record,) = world.store().pages(document_id(NOTICE))
    assert (record.state, record.attempts) == (SKIPPED, 0)


def test_the_page_budget_is_spent_across_runs(world) -> None:
    report = world.run(ENTRIES, scan_pages=0)
    assert (report.scanned, report.pages_skipped) == (0, 1)
    report = world.run(ENTRIES, scan_pages=5)
    assert (report.scanned, report.scan_budget_left) == (1, 4)


def test_a_personal_identifier_is_replaced_before_it_is_stored_or_embedded(
    world,
) -> None:
    world.files.put(
        f"{ROOT}/contacts.md",
        b"# Contacts\n\nThe credit controller is reached at anna.berg@example.se.\n",
    )
    world.run(ENTRIES)
    (passage,) = world.store().passages(document_id(f"{ROOT}/contacts.md"))
    assert passage.text == "The credit controller is reached at [email_address]."
    assert passage.pii is True
    assert not any("anna.berg" in text for text in world.embedder.texts)


def test_a_role_address_is_kept_and_a_personal_one_replaced(world) -> None:
    world.files.put(
        f"{ROOT}/contacts.md",
        b"# Contacts\n\nOrders go to orders@example.se or planering@example.se;"
        b" the credit controller is anna.berg@example.se.\n",
    )
    entries = [{**entry, "role_addresses": ["planering"]} for entry in ENTRIES]
    world.run(entries)
    (passage,) = world.store().passages(document_id(f"{ROOT}/contacts.md"))
    assert passage.text == (
        "Orders go to orders@example.se or planering@example.se;"
        " the credit controller is [email_address]."
    )
    assert passage.pii is True

    world.files.put(
        f"{ROOT}/contacts.md",
        b"# Contacts\n\nOrders go to orders@example.se.\n",
        datetime(2026, 12, 2, tzinfo=UTC),
    )
    world.run(entries)
    (passage,) = world.store().passages(document_id(f"{ROOT}/contacts.md"))
    assert (passage.text, passage.pii) == ("Orders go to orders@example.se.", False)


CONTACTS = f"{ROOT}/contacts/wwi_contacts.md"


class Addressed(Vision):
    """The vision model reading a role address off the scanned page."""

    def read(self, image: bytes) -> Reading:
        self.sent += 1
        return Reading("Returns go to planering@example.se.", self.model, 0.5)


def _settings(language: str, roles: list[str]) -> list[dict]:
    """The contacts and the notices, in ``language`` with role addresses
    of ``roles``."""
    return [
        {**entry, "language": language, "role_addresses": roles}
        for entry in (
            {"path": f"{ROOT}/contacts", "kinds": ["guide"]},
            {"path": f"{ROOT}/notices", "kinds": ["guide"], "scan": True},
        )
    ]


def test_a_new_language_or_role_address_list_rewrites_the_passages(world) -> None:
    world.vision = Addressed()
    world.files.put(CONTACTS, b"# Contacts\n\nOrders go to planering@example.se.\n")
    world.run(_settings("en", ["planering"]))
    store = world.store()
    (contact,) = store.passages(document_id(CONTACTS))
    assert (contact.text, contact.language) == (
        "Orders go to planering@example.se.",
        "en",
    )

    report = world.run(_settings("sv", []))

    assert (report.read, report.unchanged, world.vision.sent) == (2, 0, 1)
    assert report.passages_embedded == 2
    (contact,) = store.passages(document_id(CONTACTS))
    assert (contact.text, contact.language, contact.pii) == (
        "Orders go to [email_address].",
        "sv",
        True,
    )
    scanned = [p for p in store.passages(document_id(NOTICE)) if p.origin == SCAN]
    assert [(p.text, p.pii) for p in scanned] == [
        ("Returns go to [email_address].", True)
    ]
    notice = store.passages(document_id(NOTICE))
    assert {p.language for p in notice} == {"sv"}
    assert {row.language for row in store.documents().values()} == {"sv"}
    assert not any("planering@" in text for text in world.embedder.texts)
    assert world.run(_settings("sv", [])).unchanged == 2


def test_a_file_whose_own_entry_cannot_be_listed_waits_for_it(world) -> None:
    world.files.put(CONTACTS, b"# Contacts\n\nOrders go to planering@example.se.\n")
    entries = [
        {
            "path": f"{ROOT}/contacts",
            "kinds": ["guide"],
            "language": "en",
            "role_addresses": ["planering"],
        },
        {"path": CONTACTS, "kinds": ["guide"], "language": "sv"},
    ]
    world.run(entries)
    store = world.store()
    (contact,) = store.passages(document_id(CONTACTS))
    assert (contact.text, contact.language) == ("Orders go to [email_address].", "sv")
    row = store.documents()[document_id(CONTACTS)]

    world.files.unlistable.add(CONTACTS)
    report = world.run(entries)

    assert (report.read, report.removed, report.passages_written) == (0, 0, 0)
    assert world.files.reads == [] and world.embedder.texts == []
    assert report.failures == [
        {"path": CONTACTS, "error": f"not listed: listing {CONTACTS} failed"}
    ]
    (contact,) = store.passages(document_id(CONTACTS))
    assert (contact.text, contact.language) == ("Orders go to [email_address].", "sv")
    assert store.documents()[document_id(CONTACTS)] == row

    world.files.unlistable.clear()
    assert world.run(entries).unchanged == 1


def test_a_new_language_or_role_address_list_is_extracted_again(world) -> None:
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.infra.mysql import store_configured
    from auto_ontology.jobs.documents import extract_and_write

    if not store_configured():
        pytest.skip("MYSQL_* not set")
    world.files.put(CONTACTS, b"# Contacts\n\nOrders go to planering@example.se.\n")
    entries = _settings("en", ["planering"])[:1]
    world.run(entries)
    first = extract_and_write(world.last, oracle_model())
    assert first["documents"] == 1
    before = graph.extracted()[document_id(CONTACTS)]

    world.run(_settings("sv", [])[:1])
    model = oracle_model()
    second = extract_and_write(world.last, model)

    assert (second["documents"], second["extracted"]) == (1, 1)
    assert graph.extracted()[document_id(CONTACTS)][0] != before[0]
    asked = [user for _, _, user in model.asked if "Orders go to" in user]
    assert asked and all("(sv)" in user for user in asked)
    assert not any("planering@" in user for _, _, user in model.asked)


def test_a_failed_scan_is_counted_and_tried_again(world) -> None:
    class Failing(Vision):
        def read(self, image: bytes) -> Reading:
            self.sent += 1
            raise TimeoutError("the gateway timed out")

    world.vision = Failing()
    report = world.run(ENTRIES)
    assert (report.scan_failed, report.pages_failed) == (1, 1)
    report = world.run(ENTRIES)
    (record,) = world.store().pages(document_id(NOTICE))
    assert (record.state, record.attempts, world.vision.sent) == (FAILED, 2, 2)


@pytest.fixture
def sales(world) -> dict[str, str]:
    """The handbook's sales tables in the test's graph, each represented by
    the labelled system's Term; column ids by ``table.column``."""
    from auto_ontology.dal.tests.builders import Ontology
    from auto_ontology.documents.tests.support import expected, labelled
    from auto_ontology.infra.mysql import store_configured

    if not store_configured():
        pytest.skip("MYSQL_* not set")
    ontology = Ontology()
    schema = ontology.schema(ontology.database(f"sales-{ontology.prefix}"))
    tables: dict[str, str] = {}
    columns: dict[str, str] = {}
    for row in expected()["wwi_handbook.md"]["columns"]:
        if row["table"] not in tables:
            tables[row["table"]] = ontology.table(schema, row["table"])
        columns[f"{row['table']}.{row['column']}"] = ontology.column(
            tables[row["table"]], row["column"]
        )
    for term, table in zip(labelled()["system"]["terms"], tables.values(), strict=True):
        ontology.term(term["name"], represents=[table], description=term["description"])
    return columns


def test_the_second_half_writes_what_documents_state_and_resumes(world, sales) -> None:
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.jobs.documents import extract_and_write

    world.run(ENTRIES)
    first = extract_and_write(world.last, oracle_model(), budget=2)

    assert (first["documents"], first["extracted"], first["calls"]) == (5, 2, 2)
    assert first["waiting"] == [
        f"{ROOT}/wwi_glossary.pdf",
        f"{ROOT}/wwi_handbook.md",
        f"{ROOT}/wwi_order_guide.docx",
    ]
    world.run(ENTRIES)
    second = extract_and_write(world.last, oracle_model(), budget=10)

    assert (second["documents"], second["extracted"], second["waiting"]) == (3, 3, [])
    assert set(world.files.reads) == set(first["waiting"])
    assert (second["dictionary_tables"], second["dictionary_columns"]) == (4, 21)
    assert second["unmatched"] == 0 and second["dropped"] == {}
    assert json.loads(json.dumps(second))["items"]["descriptions"] == 25
    items = graph.list_items()
    processes = {i["name"] for i in items if i["kind"] == "Process"}
    assert processes == {"Taking a sales order", "Handling a return", "Closing a month"}
    relations = {
        (i["kind"], i["source"]["name"], i["target"]["name"])
        for i in items
        if i["kind"] in ("IS_A", "PART_OF", "RELATED_TO")
    }
    # Order line matches no Term by name and no meaning is asked here, so
    # the relations through it are refused with it; Dock slot is only
    # named, so the relation to it is refused and makes no Term.
    assert relations == {
        ("IS_A", "Chiller stock", "Product"),
        ("IS_A", "Frog run", "Sales Order"),
        ("PART_OF", "Customer", "Buying group"),
        ("RELATED_TO", "Customer", "Sales Order"),
        ("RELATED_TO", "Pick wave", "Chiller stock"),
        ("RELATED_TO", "Pick wave", "Sales Order"),
    }
    assert second["refused"]["generic word"] > 0
    assert second["refused"]["relation: a term no document defines"] == 1
    terms = {i["name"]: i["text"] for i in items if i["kind"] == "Term"}
    assert "Dock slot" not in terms and all(terms.values())
    columns = [
        i for i in items if i["kind"] == "addition" and i["target"]["kind"] == "Column"
    ]
    assert {i["target"]["id"] for i in columns} == set(sales.values())

    third = extract_and_write(world.last, oracle_model(), budget=10)
    assert (third["documents"], third["calls"]) == (0, 0)


def test_a_changed_document_is_extracted_again_and_a_removed_one_leaves(world) -> None:
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.infra.mysql import store_configured
    from auto_ontology.jobs.documents import extract_and_write

    if not store_configured():
        pytest.skip("MYSQL_* not set")
    world.run(ENTRIES)
    extract_and_write(world.last, oracle_model())
    rule = next(
        i
        for i in graph.list_items(kinds=["BusinessRule"])
        if i["name"].startswith("Unit prices")
    )
    graph.certify("BusinessRule", rule["id"], by="anna")
    guide = f"{ROOT}/wwi_order_guide.docx"
    world.files.files.pop(guide)
    handbook = f"{ROOT}/wwi_handbook.md"
    data = world.files.files[handbook][0].replace(
        b"A month is closed on the third working day of the next month.",
        b"A month is closed on the fifth working day of the next month.",
    )
    world.files.put(handbook, data, datetime(2026, 12, 2, tzinfo=UTC))

    world.run(ENTRIES)
    report = extract_and_write(world.last, oracle_model())

    assert (report["documents"], report["documents_removed"]) == (1, 1)
    names = {i["name"] for i in graph.list_items(kinds=["BusinessRule", "Process"])}
    assert "Taking a sales order" not in names
    assert "A month is closed on the third working day of the next month." not in names
    (kept,) = [
        i for i in graph.list_items(kinds=["BusinessRule"]) if i["id"] == rule["id"]
    ]
    assert (kept["state"], kept["source_lost"]) == ("certified", True)


def test_a_document_extracted_by_an_older_version_is_extracted_again(
    world, sales
) -> None:
    """What an older version took from a dictionary section goes, unless a
    person decided it."""
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.extract import EXTRACTION_VERSION
    from auto_ontology.documents.items import Citation, Extraction, TermItem
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.documents.writes import build
    from auto_ontology.jobs.documents import extract_and_write

    world.run(ENTRIES)
    extract_and_write(world.last, oracle_model())
    path = f"{ROOT}/wwi_handbook.md"
    handbook = world.last.pending(world.store().documents()[document_id(path)])
    row = next(p for p in handbook.passages if p.heading.endswith("sales_products"))
    older = Extraction(
        terms=[
            TermItem(
                name, "A column of a table.", (), Citation(row.passage_id, row.text)
            )
            for name in ("Stock on hand column", "Unit price column")
        ]
    )
    graph.write_document(
        build(handbook.info, older, graph.snapshot()), EXTRACTION_VERSION - 1
    )
    before = {i["name"]: i for i in graph.list_items(kinds=["Term"])}
    assert "Stock on hand column" in before and "Backorder" not in before
    graph.certify("Term", before["Unit price column"]["id"], by="anna")

    world.run(ENTRIES)
    report = extract_and_write(world.last, oracle_model())

    assert (report["documents"], report["extracted"]) == (1, 1)
    terms = {i["name"]: i["state"] for i in graph.list_items(kinds=["Term"])}
    assert "Stock on hand column" not in terms
    assert terms["Unit price column"] == "certified"
    assert "Backorder" in terms


def test_a_glossary_version_13_extracted_whole_is_extracted_again(
    world, sales, monkeypatch
) -> None:
    """Version 13 could read a glossary entry the model left out, a name on
    a line of its own, with the next entry's definition after a lowercase or
    punctuated label; a glossary it completed, here
    without Order, is extracted again by the next run, with every other
    document, though none changed, and Order is read into the Sales Order
    Term."""
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents import extraction
    from auto_ontology.documents.extract import EXTRACTION_VERSION
    from auto_ontology.documents.tests.support import FakeModel, oracle
    from auto_ontology.jobs import documents as job

    def without_order(system: str, user: str) -> dict:
        found = oracle(system, user)
        if "terms" in found:
            found["terms"] = [t for t in found["terms"] if t["name"] != "Order"]
        return found

    def model() -> FakeModel:
        kinds = ("GlossaryAnswer", "GuideAnswer", "BothAnswer")
        return FakeModel({kind: without_order for kind in kinds})

    def sales_order() -> set[str]:
        return {
            i["text"]
            for i in graph.list_items()
            if i["kind"] == "addition" and i["target"]["name"] == "Sales Order"
        }

    order = "The order desk's short name for a sales order."
    world.run(ENTRIES)
    with monkeypatch.context() as earlier:
        earlier.setattr(job, "EXTRACTION_VERSION", 13)
        earlier.setattr(extraction, "_left_out", lambda *_: [])
        first = job.extract_and_write(world.last, model())
    assert (first["incomplete"], first["held"], first["recovered"]) == ([], [], [])
    assert {version for _, version, _ in graph.extracted().values()} == {13}
    assert order not in sales_order()

    assert world.run(ENTRIES).unchanged == 5
    second = job.extract_and_write(world.last, model())

    assert (second["documents"], second["extracted"]) == (5, 5)
    assert second["calls"] == first["calls"]
    assert second["recovered"] == ["Order"]
    versions = {version for _, version, _ in graph.extracted().values()}
    assert versions == {EXTRACTION_VERSION}
    assert order in sales_order()


def test_a_page_scanned_after_the_first_read_is_extracted(world) -> None:
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.infra.mysql import store_configured
    from auto_ontology.jobs.documents import extract_and_write

    if not store_configured():
        pytest.skip("MYSQL_* not set")
    entries = [{"path": ROOT, "kinds": ["guide"]}]
    returns = "Goods may be returned within 30 days of delivery."

    def rules() -> set[str]:
        return {i["name"] for i in graph.list_items(kinds=["BusinessRule"])}

    world.run(entries)
    extract_and_write(world.last, oracle_model())
    assert returns not in rules()

    report = world.run(entries, scan=[NOTICE])
    assert (report.read, report.scanned) == (0, 1)
    extraction = extract_and_write(world.last, oracle_model())

    assert (extraction["documents"], extraction["extracted"]) == (1, 1)
    assert returns in rules()
    again = extract_and_write(world.last, oracle_model())
    assert (again["documents"], again["calls"]) == (0, 0)


def test_a_scan_an_owner_asked_for_is_done_and_then_no_longer_asked(world) -> None:
    entries = [{"path": ROOT, "kinds": ["guide"]}]
    world.run(entries)
    asked = {document_id(NOTICE): {"scan": True}}

    over_budget = world.run(entries, requests=asked, scan_pages=0)
    assert (over_budget.scanned, over_budget.scans_done) == (0, [])

    report = world.run(entries, requests=asked)
    assert (report.scanned, report.pages_scanned) == (1, 1)
    assert report.scans_done == [document_id(NOTICE)]

    again = world.run(entries, requests=asked)
    assert (again.scanned, world.vision.sent) == (0, 1)
    assert again.scans_done == [document_id(NOTICE)]


def test_kinds_an_owner_gave_a_document_replace_its_entrys_and_extract_it_again(
    world,
) -> None:
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.infra.mysql import store_configured
    from auto_ontology.jobs.documents import extract_and_write

    if not store_configured():
        pytest.skip("MYSQL_* not set")
    guide = f"{ROOT}/wwi_order_guide.docx"
    world.run(ENTRIES)
    extract_and_write(world.last, oracle_model())
    assert "Taking a sales order" in {
        i["name"] for i in graph.list_items(kinds=["Process"])
    }

    world.run(ENTRIES, requests={document_id(guide): {"kinds": ["glossary"]}})
    report = extract_and_write(world.last, oracle_model())

    assert world.store().documents()[document_id(guide)].kinds == "glossary"
    assert (report["documents"], report["extracted"]) == (1, 1)
    assert "Taking a sales order" not in {
        i["name"] for i in graph.list_items(kinds=["Process"])
    }
    unchanged = world.run(ENTRIES, requests={document_id(guide): {"kinds": None}})
    assert unchanged.read == 0
    assert world.store().documents()[document_id(guide)].kinds == "glossary,guide"


class Classified(dict):
    """What entries whose kinds say ``auto`` were classified as, by path, kept
    as RonDB keeps them: the first answer for a path stays."""

    def __call__(self, path: str, found: EntryKinds) -> EntryKinds:
        return self.setdefault(path, found)


def test_an_auto_entry_is_classified_once_by_its_file_or_first_files(world) -> None:
    codes = f"{ROOT}/wwi_codes.xlsx"
    world.files.put(f"{ROOT}/logo.png", b"png")
    world.files.put(f"{ROOT}/wwi_zz_desk_notes.md", b"# Desk notes\n\nCall back.\n")
    asked: list[list[str]] = []

    def classify(paths: list[str]) -> EntryKinds:
        asked.append(paths)
        if paths == [codes]:
            return EntryKinds(("glossary",), "Codes and what they mean")
        return EntryKinds(("guide",), "3 of 5 of its files read as guide")

    kept = Classified()
    entries = [{"path": ROOT, "kinds": ["auto"]}, {"path": codes, "kinds": ["auto"]}]
    report = world.run(entries, classified=kept, record_kinds=kept, classify=classify)

    listed = sorted(path for path in world.files.files if not path.endswith(".png"))
    assert len(listed) == 6
    # The codes file belongs to its own entry, the longer path, so the
    # directory is classified by the five files it owns.
    assert asked == [[path for path in listed if path != codes], [codes]]
    assert report.classified == [
        {
            "path": ROOT,
            "kinds": ["guide"],
            "reason": "3 of 5 of its files read as guide",
        },
        {"path": codes, "kinds": ["glossary"], "reason": "Codes and what they mean"},
    ]
    rows = world.store().documents()
    assert rows[document_id(codes)].kinds == "glossary"
    assert rows[document_id(NOTICE)].kinds == "guide"
    assert rows[document_id(f"{ROOT}/wwi_handbook.md")].kinds == "guide"

    again = world.run(entries, classified=kept, record_kinds=kept, classify=classify)
    assert (len(asked), again.classified, again.read) == (2, [], 0)


def test_an_auto_entry_owning_no_file_a_nested_entry_owns_waits(world) -> None:
    asked: list[list[str]] = []

    def classify(paths: list[str]) -> EntryKinds:
        asked.append(paths)
        return EntryKinds(("glossary",), "Return codes")

    kept = Classified()
    entries = [
        {"path": f"{ROOT}/notices", "kinds": ["auto"]},
        {"path": NOTICE, "kinds": ["guide"]},
    ]
    world.run(entries, classified=kept, record_kinds=kept, classify=classify)

    assert (asked, kept) == ([], {})
    assert world.store().documents()[document_id(NOTICE)].kinds == "guide"


def test_an_auto_entry_the_model_cannot_classify_is_read_as_other_once(
    world,
) -> None:
    asked: list[list[str]] = []

    def classify(paths: list[str]) -> EntryKinds:
        asked.append(paths)
        return EntryKinds(None, "the fast model did not answer")

    kept = Classified()
    entries = [{"path": f"{ROOT}/notices", "kinds": ["auto"]}]
    report = world.run(entries, classified=kept, record_kinds=kept, classify=classify)

    assert report.classified == [
        {
            "path": f"{ROOT}/notices",
            "kinds": None,
            "reason": "the fast model did not answer",
        }
    ]
    assert world.store().documents()[document_id(NOTICE)].kinds == "other"
    world.run(entries, classified=kept, record_kinds=kept, classify=classify)
    assert asked == [[NOTICE]]


def test_an_auto_entry_that_cannot_be_classified_now_is_asked_again(world) -> None:
    def classify(paths: list[str]) -> EntryKinds:
        raise ConnectionError("the worker did not start")

    kept = Classified()
    entries = [{"path": f"{ROOT}/notices", "kinds": ["auto"]}]
    report = world.run(entries, classified=kept, record_kinds=kept, classify=classify)
    assert report.failures == [
        {"path": f"{ROOT}/notices", "error": "not classified: the worker did not start"}
    ]
    assert world.store().documents()[document_id(NOTICE)].kinds == "other"
    assert kept == {}


def test_an_other_document_is_indexed_and_never_extracted(world) -> None:
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.infra.mysql import store_configured
    from auto_ontology.jobs.documents import extract_and_write

    if not store_configured():
        pytest.skip("MYSQL_* not set")
    other = [ENTRIES[0], {"path": f"{ROOT}/notices", "kinds": ["other"]}]
    report = world.run(other)
    store = world.store()
    notice = store.documents()[document_id(NOTICE)]
    assert (notice.kinds, notice.status) == ("other", "read")
    assert store.passages(document_id(NOTICE))
    assert report.passages_embedded == report.passages_written

    model = oracle_model()
    extraction = extract_and_write(world.last, model)
    assert extraction["documents"] == 4
    assert not any("wwi_returns_notice" in user for _, _, user in model.asked)
    assert document_id(NOTICE) not in graph.extracted()

    world.run(ENTRIES)
    extract_and_write(world.last, oracle_model())
    assert document_id(NOTICE) in graph.extracted()
    world.run(other)
    again = extract_and_write(world.last, oracle_model())
    assert again["documents_removed"] == 1
    assert document_id(NOTICE) not in graph.extracted()


@pytest.fixture
def desk(world) -> str:
    """The two-section desk glossary, alone in its entry's folder."""
    from auto_ontology.documents.tests.support import desk_glossary
    from auto_ontology.infra.mysql import store_configured

    if not store_configured():
        pytest.skip("MYSQL_* not set")
    path = f"{ROOT}/desk/wwi_desk_glossary.md"
    world.files.put(path, desk_glossary())
    return path


DESK = [{"path": f"{ROOT}/desk", "kinds": ["glossary"]}]


def _terms() -> set[str]:
    from auto_ontology.dal import documents as graph

    return {i["name"] for i in graph.list_items(kinds=["Term"])}


def test_a_section_the_model_failed_on_leaves_its_document_to_extract_again(
    world, desk
) -> None:
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.jobs.documents import extract_and_write

    world.run(DESK)
    first = extract_and_write(world.last, oracle_model(fails_on="Backorder"))

    assert (first["calls"], first["failed_calls"], first["extracted"]) == (2, 1, 0)
    assert first["incomplete"] == [desk]
    assert _terms() == set()

    world.run(DESK)
    second = extract_and_write(world.last, oracle_model())

    assert (second["documents"], second["extracted"], second["incomplete"]) == (
        1,
        1,
        [],
    )
    assert _terms() == {"Buying group", "Backorder"}


def test_a_document_keeps_its_last_extraction_until_a_run_extracts_it_whole(
    world, desk
) -> None:
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.jobs.documents import extract_and_write

    world.run(DESK)
    extract_and_write(world.last, oracle_model())
    asked = {document_id(desk): {"kinds": ["glossary", "guide"]}}

    world.run(DESK, requests=asked)
    failed = extract_and_write(world.last, oracle_model(fails_on="Backorder"))

    assert _terms() == {"Buying group", "Backorder"}
    assert graph.extracted()[document_id(desk)][2] == ("glossary",)
    assert failed["incomplete"] == [desk]

    world.run(DESK, requests=asked)
    whole = extract_and_write(world.last, oracle_model())

    assert (whole["extracted"], whole["incomplete"]) == (1, [])
    assert graph.extracted()[document_id(desk)][2] == ("glossary", "guide")


#: The desk's notes, after the desk glossary by path.
DESK_NOTES = f"{ROOT}/desk/wwi_desk_notes.md"


def _relations() -> set[tuple[str, str, str]]:
    from auto_ontology.dal import documents as graph

    return {
        (i["kind"], i["source"]["name"], i["target"]["name"])
        for i in graph.list_items(kinds=["PART_OF"])
    }


#: The desk's notes on buying groups, which only the desk glossary defines.
RELATES = b"# Desk notes\n\nA customer is part of a buying group.\n"
#: The desk's notes on its hours, which relate nothing.
HOURS = b"# Desk notes\n\nThe desk opens at eight.\n"
BUYING_GROUP = {("PART_OF", "Customer", "Buying group")}


def _stamped(path: str) -> bool:
    """Whether the graph records the document as extracted at the current
    version."""
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.extract import EXTRACTION_VERSION

    return graph.extracted()[document_id(path)][1] == EXTRACTION_VERSION


def test_a_relation_to_a_term_only_an_incomplete_document_defines_waits_for_it(
    world, sales, desk
) -> None:
    """The notes relate the system's Customer to the Buying group, which
    only the desk glossary defines, and the glossary fails on its second
    section: the relation outlives that run, the notes are held, and both
    are extracted on the next; the relation goes with the Term once the
    glossary no longer defines it."""
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.jobs.documents import extract_and_write

    world.files.put(DESK_NOTES, RELATES)

    world.run(DESK)
    first = extract_and_write(world.last, oracle_model(fails_on="Backorder"))

    assert (first["extracted"], first["incomplete"]) == (1, [desk])
    assert (first["awaited"], first["held"]) == (["Buying group"], [DESK_NOTES])
    assert _relations() == BUYING_GROUP
    assert not _stamped(DESK_NOTES)

    world.run(DESK)
    second = extract_and_write(world.last, oracle_model(), history=[first])

    assert (second["documents"], second["extracted"], second["held"]) == (2, 2, [])
    assert _relations() == BUYING_GROUP
    assert {"Buying group", "Backorder"} <= _terms()
    assert _stamped(DESK_NOTES) and _stamped(desk)

    without = world.files.files[desk][0].replace(
        b"A group of customers, such as Tailspin Toys or Wingtip Toys, that agrees "
        b"one price list for all its members.",
        b"See the price lists.",
    )
    world.files.put(desk, without, datetime(2026, 12, 2, tzinfo=UTC))
    world.run(DESK)
    extract_and_write(world.last, oracle_model(), history=[first, second])

    assert "Buying group" not in _terms()
    assert _relations() == set()


def test_a_relation_waits_for_its_definition_through_a_deferred_run(
    world, sales, desk
) -> None:
    """The glossary fails, then the budget defers it behind the desk's hours,
    then it is extracted whole: the held notes are extracted after it, and
    their relation is there."""
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.jobs.documents import extract_and_write

    world.files.put(DESK_NOTES, RELATES)
    world.run(DESK)
    failed = extract_and_write(world.last, oracle_model(fails_on="Backorder"))
    assert (failed["incomplete"], failed["held"]) == ([desk], [DESK_NOTES])

    world.files.put(f"{ROOT}/desk/wwi_desk_hours.md", HOURS)
    world.run(DESK)
    deferred = extract_and_write(world.last, oracle_model(), budget=1, history=[failed])
    assert (deferred["extracted"], deferred["waiting"]) == (1, [desk, DESK_NOTES])

    world.run(DESK)
    whole = extract_and_write(world.last, oracle_model(), history=[failed, deferred])

    assert (whole["extracted"], whole["incomplete"], whole["held"]) == (2, [], [])
    assert _relations() == BUYING_GROUP
    assert _stamped(DESK_NOTES) and _stamped(desk)


def test_a_held_document_is_extracted_once_more_and_then_stands(
    world, sales, desk
) -> None:
    """The glossary fails on every run: the notes are held on the first and
    extracted again on the second, which records them as extracted."""
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.jobs.documents import extract_and_write

    world.files.put(DESK_NOTES, RELATES)
    reports: list[dict] = []
    for _ in range(3):
        world.run(DESK)
        reports.append(
            extract_and_write(
                world.last, oracle_model(fails_on="Backorder"), history=reports
            )
        )

    assert [r["held"] for r in reports] == [[DESK_NOTES], [], []]
    assert [r["documents"] for r in reports] == [2, 2, 1]
    assert _stamped(DESK_NOTES)


def test_a_relation_to_a_waiting_documents_term_is_kept(world, sales, desk) -> None:
    """Both documents were extracted by version 8, so both are extracted
    again; the bulletin goes first and the budget leaves the glossary,
    whose definition of the Buying group the bulletin's relation keeps."""
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.jobs.documents import extract_and_write
    from auto_ontology.store import cypher

    bulletin = f"{ROOT}/desk/wwi_desk_bulletin.md"
    world.files.put(bulletin, RELATES)
    world.run(DESK)
    extract_and_write(world.last, oracle_model())
    assert _relations() == BUYING_GROUP
    cypher.write("MATCH (d:Document) SET d.extraction_version = 8")

    world.run(DESK)
    first = extract_and_write(world.last, oracle_model(), budget=1)

    assert (first["extracted"], first["waiting"], first["held"]) == (1, [desk], [])
    assert _relations() == BUYING_GROUP
    assert _stamped(bulletin)

    world.run(DESK)
    extract_and_write(world.last, oracle_model(), history=[first])

    assert _relations() == BUYING_GROUP
    assert _stamped(desk)


def test_a_document_left_incomplete_goes_after_the_others_on_the_next_run(
    world, desk
) -> None:
    """The desk glossary, which fails on every run, spends the budget of
    the first; the notes go first on the second, and the glossary waits."""
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.jobs.documents import extract_and_write

    world.files.put(DESK_NOTES, HOURS)

    world.run(DESK)
    first = extract_and_write(world.last, oracle_model(fails_on="Backorder"), budget=2)

    assert (first["incomplete"], first["waiting"]) == ([desk], [DESK_NOTES])

    world.run(DESK)
    second = extract_and_write(
        world.last, oracle_model(fails_on="Backorder"), budget=2, history=[first]
    )

    assert (second["extracted"], second["waiting"]) == (1, [desk])
    assert set(graph.extracted()) == {document_id(DESK_NOTES)}


def test_two_documents_that_keep_failing_do_not_starve_a_third(world, desk) -> None:
    """Two copies of the desk glossary each spend a run's budget and fail;
    the notes after them by path are extracted by the third run."""
    from auto_ontology.documents.tests.support import desk_glossary, oracle_model
    from auto_ontology.jobs.documents import extract_and_write

    copy = f"{ROOT}/desk/wwi_desk_glossary_2.md"
    world.files.put(copy, desk_glossary())
    world.files.put(DESK_NOTES, HOURS)
    reports: list[dict] = []
    for _ in range(3):
        world.run(DESK)
        reports.append(
            extract_and_write(
                world.last,
                oracle_model(fails_on="Backorder"),
                budget=2,
                history=reports,
            )
        )

    assert [r["incomplete"] for r in reports] == [[desk], [copy], []]
    assert reports[2]["extracted"] == 1
    assert _stamped(DESK_NOTES)


def test_a_document_an_earlier_version_wrote_in_part_is_extracted_again(
    world, desk
) -> None:
    """Version 8 wrote the sections of a document that had an answer and
    recorded it as extracted: the desk glossary's Buying group without its
    Backorder. It is extracted again, and keeps what it has until a run
    extracts it whole."""
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.items import Citation, Extraction, TermItem
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.documents.writes import build
    from auto_ontology.jobs.documents import extract_and_write

    world.run(DESK)
    glossary = world.last.pending(world.store().documents()[document_id(desk)])
    quote = (
        "A group of customers, such as Tailspin Toys or Wingtip Toys, that agrees "
        "one price list for all its members."
    )
    row = next(p for p in glossary.passages if "Tailspin Toys" in p.text)
    partial = Extraction(
        terms=[TermItem("Buying group", quote, (), Citation(row.passage_id, quote))]
    )
    graph.write_document(build(glossary.info, partial, graph.snapshot()), 8)

    world.run(DESK)
    failed = extract_and_write(world.last, oracle_model(fails_on="Backorder"))

    assert (failed["documents"], failed["incomplete"]) == (1, [desk])
    assert _terms() == {"Buying group"}

    world.run(DESK)
    whole = extract_and_write(world.last, oracle_model())

    assert (whole["extracted"], whole["incomplete"]) == (1, [])
    assert _terms() == {"Buying group", "Backorder"}


def test_every_changed_document_is_split_and_the_embedding_estimated_first(
    world, monkeypatch, caplog
) -> None:
    import logging

    from auto_ontology.jobs.documents import DocumentsRun

    embedded_before: list[int] = []
    estimate = DocumentsRun.estimate

    def recorded(self, passages: int) -> None:
        embedded_before.append(len(world.embedder.texts))
        estimate(self, passages)

    monkeypatch.setattr(DocumentsRun, "estimate", recorded)
    with caplog.at_level(logging.INFO, logger="auto_ontology.jobs.documents"):
        report = world.run(ENTRIES)

    assert embedded_before == [0]
    assert report.embed_estimate["passages"] == report.passages_embedded - 1
    assert (report.embed_estimate["mode"], report.embed_estimate["rate"]) == (
        "local",
        1.5,
    )
    assert report.embed_estimate["seconds"] == round(
        report.embed_estimate["passages"] / 1.5
    )
    assert "measured_seconds" in report.embed_estimate
    assert any(
        "passages to embed in embedding mode local" in r.message for r in caplog.records
    )

    again = world.run(ENTRIES)
    assert again.embed_estimate["passages"] == 0
    assert "measured_seconds" not in again.embed_estimate


def test_in_cpu_mode_the_estimate_counts_the_jobs_cores(world, monkeypatch) -> None:
    from auto_ontology.hopsworks import embedding_cpu
    from auto_ontology.documents.estimate import CPU_RATE_PER_CORE
    from auto_ontology.jobs.documents import DocumentsRun

    monkeypatch.setattr(embedding_cpu, "cores", lambda: 4)
    world.run(ENTRIES)
    job: DocumentsRun = world.last
    cpu = dataclasses.replace(job.config.embedding, mode="cpu")
    job.config = dataclasses.replace(job.config, embedding=cpu)

    job.estimate(600)

    assert job.report.embed_estimate == {
        "passages": 600,
        "mode": "cpu",
        "rate": CPU_RATE_PER_CORE * 4,
        "seconds": 200,
    }


@pytest.mark.parametrize(
    ("changed", "enabled", "start", "said"),
    [
        (False, True, True, "not needed"),
        (True, False, True, "switched off"),
        (True, True, True, "started"),
        (True, True, False, "already active"),
        (True, True, None, "not started: RuntimeError: the jobs API failed"),
    ],
)
def test_compile_starts_after_a_run_that_changed_what_it_reads(
    changed, enabled, start, said
) -> None:
    from auto_ontology.jobs.documents import start_compile

    started: list[str] = []

    def starting(step: str) -> bool:
        started.append(step)
        if start is None:
            raise RuntimeError("the jobs API failed")
        return start

    assert start_compile(changed, enabled=lambda: enabled, start=starting) == said
    assert started == (["compile"] if changed and enabled else [])


def test_the_extraction_says_whether_it_changed_what_compile_reads(world) -> None:
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.infra.mysql import store_configured
    from auto_ontology.jobs.documents import extract_and_write

    if not store_configured():
        pytest.skip("MYSQL_* not set")
    world.run(ENTRIES)
    assert extract_and_write(world.last, oracle_model())["compile_inputs_changed"]
    world.run(ENTRIES)
    assert not extract_and_write(world.last, oracle_model())["compile_inputs_changed"]


class _Run:
    """The pipeline's publication points, recorded."""

    publishes = True
    generation = None

    def __init__(self) -> None:
        self.published: list[str] = []

    def publish(self, what: str) -> None:
        self.published.append(what)

    def publish_vectors(self, what: str) -> None:
        self.published.append(f"vectors: {what}")


def _job_main(
    world, monkeypatch, tmp_path, entries: list[dict[str, Any]]
) -> tuple[_Run, list[str]]:
    """The documents job's ``main`` over ``world``, its ``ontology.yaml``
    naming ``entries`` as it starts and when read again; the pipeline's
    publications and the jobs it starts, recorded."""
    import contextlib
    import copy
    from types import SimpleNamespace

    from auto_ontology.documents import extract, scan, sources
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.hopsworks import client, config, system_record
    from auto_ontology.hopsworks.tests.system_files import no_runs_asked
    from auto_ontology.hopsworks.tests.test_config import DOCUMENT
    from auto_ontology.infra.mysql import store_configured
    from auto_ontology.jobs import documents as job
    from auto_ontology.jobs import runtime
    from auto_ontology.utils import embedding as embedding_module
    from auto_ontology.utils import llm_invoke

    if not store_configured():
        pytest.skip("MYSQL_* not set")
    document = copy.deepcopy(DOCUMENT)
    document["documents"] = entries
    run = _Run()
    started: list[str] = []
    monkeypatch.setattr(config, "load", lambda: config.parse(document))
    monkeypatch.setattr(config, "current", lambda: config.parse(document))
    monkeypatch.setattr(config, "read_now", lambda: config.parse(document))
    monkeypatch.setattr(job, "READ_WAIT", 0)
    no_runs_asked()
    monkeypatch.setattr(config, "system_directory", lambda: tmp_path)
    monkeypatch.setattr(client, "feature_store", lambda name=None: world.features)
    monkeypatch.setattr(client, "login", lambda: SimpleNamespace(name="p", id=119))
    monkeypatch.setattr(job, "DocumentStore", lambda *args, **kwargs: world.store())
    monkeypatch.setattr(embedding_module, "get_embed_params", lambda: None)
    monkeypatch.setattr(
        embedding_module,
        "embed_texts",
        lambda texts, params, kind: world.embedder(texts),
    )
    monkeypatch.setattr(sources, "DatasetFiles", lambda project: world.files)
    monkeypatch.setattr(
        sources,
        "IndexHashes",
        lambda features, name: SimpleNamespace(hashes=lambda paths: {}),
    )
    monkeypatch.setattr(
        system_record,
        "configured_record",
        lambda: SimpleNamespace(documents_groups=lambda names, version: None),
    )
    monkeypatch.setattr(
        runtime, "pipeline", lambda kind, wait: contextlib.nullcontext(run)
    )
    monkeypatch.setattr(extract, "LangchainModel", lambda factory: oracle_model())
    monkeypatch.setattr(llm_invoke, "get_llm_client", lambda: None)
    monkeypatch.setattr(scan.VisionReader, "configured", lambda config: world.vision)
    monkeypatch.setattr(job, "_compilation_enabled", lambda: True)
    monkeypatch.setattr(job, "_start_job", lambda step: started.append(step) or True)
    return run, started


def test_the_job_publishes_reports_and_starts_compile_only_on_a_change(
    world, monkeypatch, tmp_path
) -> None:
    from auto_ontology.dal import document_requests
    from auto_ontology.documents import extract
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.jobs import documents as job

    run, started = _job_main(
        world, monkeypatch, tmp_path, [{"path": ROOT, "kinds": ["glossary", "guide"]}]
    )
    document_requests.ask_scan(document_id(NOTICE), NOTICE, by="anna")

    assert job.main([]) == 0
    assert (run.published, started) == (["documents"], ["compile"])
    assert document_requests.requests()[document_id(NOTICE)]["scan"] is False
    (first,) = (tmp_path / "documents" / "runs").glob("*.json")
    written = json.loads(first.read_text())
    assert (written["compile"], written["scans_done"]) == (
        "started",
        [document_id(NOTICE)],
    )
    assert written["extraction"]["items"]["processes"] == 3
    embedded = len(world.embedder.texts)
    assert embedded > 0

    assert job.main([]) == 0
    assert (run.published, started) == (["documents"], ["compile"])
    # Nothing changed, so nothing is embedded, and in cpu mode the model,
    # which the documents step loads on its first text, is never loaded.
    assert len(world.embedder.texts) == embedded

    handbook = f"{ROOT}/wwi_handbook.md"
    data = world.files.files[handbook][0].replace(b"third working day", b"fifth")
    world.files.put(handbook, data, datetime(2026, 12, 2, tzinfo=UTC))
    monkeypatch.setattr(
        extract, "LangchainModel", lambda factory: oracle_model(fails_on="Backorder")
    )

    assert job.main([]) == 1
    reports = (tmp_path / "documents" / "runs").glob("*.json")
    assert [handbook] in [
        json.loads(path.read_text())["extraction"]["incomplete"] for path in reports
    ]
    assert job.recent_extractions(tmp_path)[-1]["incomplete"] == [handbook]
    assert job.recent_extractions(tmp_path / "elsewhere") == []


def test_entries_changed_during_a_run_are_read_by_the_same_execution(
    world, monkeypatch, tmp_path
) -> None:
    """The wwi handbook is removed while a run is under way, after the run
    read ontology.yaml: the execution reads the file again when the run is
    done, runs again with the entries as they are now, which takes the
    handbook out, and then stops."""
    from auto_ontology.hopsworks import config
    from auto_ontology.jobs import documents as job

    entries = [{"path": ROOT, "kinds": ["glossary", "guide"]}]
    run, _ = _job_main(world, monkeypatch, tmp_path, entries)
    handbook = f"{ROOT}/wwi_handbook.md"
    removed = [
        {**entries[0], "exclude": ["wwi_handbook.md"], "removed": ["wwi_handbook.md"]}
    ]
    started_with = config.load()
    reads: list[int] = []

    def current() -> config.OntologyConfig:
        reads.append(1)
        return dataclasses.replace(
            started_with, documents=config.documents_entries(removed)
        )

    monkeypatch.setattr(config, "current", current)
    monkeypatch.setattr(config, "read_now", current)

    assert job.main([]) == 0

    assert len(reads) == 2
    assert run.published == ["documents", "documents"]
    assert document_id(handbook) not in world.store().documents()
    assert document_id(f"{ROOT}/wwi_glossary.pdf") in world.store().documents()
    assert len(list((tmp_path / "documents" / "runs").glob("*.json"))) == 2


def test_a_removal_during_a_run_is_read_past_the_reused_read(
    world, monkeypatch, tmp_path
) -> None:
    """The wwi handbook is removed while a run is under way, and the
    process still reuses its last read of ontology.yaml: the run asked for,
    counted in RonDB, and a read of the file as HopsFS holds it now have
    the execution run again, which takes the handbook out, and close."""
    from auto_ontology.dal import document_requests
    from auto_ontology.hopsworks import config
    from auto_ontology.jobs import documents as job

    entries = [{"path": ROOT, "kinds": ["glossary", "guide"]}]
    run, _ = _job_main(world, monkeypatch, tmp_path, entries)
    handbook = f"{ROOT}/wwi_handbook.md"
    removed = [
        {**entries[0], "exclude": ["wwi_handbook.md"], "removed": ["wwi_handbook.md"]}
    ]
    held = {"read": config.load(), "file": config.load()}
    monkeypatch.setattr(config, "current", lambda: held["read"])
    monkeypatch.setattr(config, "read_now", lambda: held["file"])
    report = job.write_report

    def removing(*args: Any) -> Any:
        if len(run.published) == 1:
            held["file"] = dataclasses.replace(
                held["file"], documents=config.documents_entries(removed)
            )
            document_requests.ask_run()
        return report(*args)

    monkeypatch.setattr(job, "write_report", removing)

    assert job.main([]) == 0

    assert run.published == ["documents", "documents"]
    assert document_id(handbook) not in world.store().documents()
    assert document_requests.ask_run().claim is not None


def test_runs_asked_for_during_every_run_hand_over_to_a_new_execution(
    world, monkeypatch, tmp_path
) -> None:
    """A run is asked for during each of an execution's runs: after the
    last it may make, the execution closes and starts the job again."""
    from auto_ontology.dal import document_requests
    from auto_ontology.hopsworks import jobs
    from auto_ontology.jobs import documents as job

    _job_main(world, monkeypatch, tmp_path, [{"path": ROOT, "kinds": ["glossary"]}])
    report = job.write_report

    def asking(*args: Any) -> Any:
        document_requests.ask_run()
        return report(*args)

    started: list[dict[str, bool]] = []

    def documents_job(**asked: bool) -> jobs.DocumentsJob:
        started.append(asked)
        return jobs.DocumentsJob("sales-ontology-documents", started=True)

    monkeypatch.setattr(job, "write_report", asking)
    monkeypatch.setattr(jobs, "documents_job", documents_job)

    assert job.main([]) == 0

    reports = list((tmp_path / "documents" / "runs").glob("*.json"))
    assert len(reports) == job.RUNS
    assert started == [{"start": True}]
    assert document_requests.ask_run().claim is not None


def test_removing_the_only_entry_takes_its_file_out(
    world, monkeypatch, tmp_path
) -> None:
    """The wwi handbook's own entry, the only one, is removed: the next
    execution, which ontology.yaml names no documents for, takes its
    passages, its row and its statements out."""
    from auto_ontology.dal import documents as graph
    from auto_ontology.hopsworks import config
    from auto_ontology.jobs import documents as job

    handbook = f"{ROOT}/wwi_handbook.md"
    run, _ = _job_main(
        world, monkeypatch, tmp_path, [{"path": handbook, "kinds": ["guide"]}]
    )
    assert job.main([]) == 0
    assert document_id(handbook) in graph.extracted()
    none_left = dataclasses.replace(config.load(), documents=())
    monkeypatch.setattr(config, "load", lambda: none_left)
    monkeypatch.setattr(config, "current", lambda: none_left)
    monkeypatch.setattr(config, "read_now", lambda: none_left)

    assert job.main([]) == 0

    assert world.store().documents() == {}
    assert world.store().passages(document_id(handbook)) == []
    assert document_id(handbook) not in graph.extracted()
    assert run.published == ["documents", "documents"]


def test_the_only_entry_removed_during_a_run_is_taken_out_by_the_same_execution(
    world, monkeypatch, tmp_path
) -> None:
    """The wwi handbook's own entry, the only one, is removed while a run
    is under way: the execution runs again with no entry, which takes the
    handbook out, and then stops."""
    from auto_ontology.dal import documents as graph
    from auto_ontology.hopsworks import config
    from auto_ontology.jobs import documents as job

    handbook = f"{ROOT}/wwi_handbook.md"
    run, _ = _job_main(
        world, monkeypatch, tmp_path, [{"path": handbook, "kinds": ["guide"]}]
    )
    none_left = dataclasses.replace(config.load(), documents=())
    reads: list[int] = []

    def current() -> config.OntologyConfig:
        reads.append(1)
        return none_left

    monkeypatch.setattr(config, "current", current)
    monkeypatch.setattr(config, "read_now", current)

    assert job.main([]) == 0

    assert len(reads) == 2
    assert world.store().documents() == {}
    assert document_id(handbook) not in graph.extracted()
    assert run.published == ["documents", "documents"]
    assert len(list((tmp_path / "documents" / "runs").glob("*.json"))) == 2


def test_an_edit_is_answered_only_once_ontology_yaml_is_read_again(
    world, monkeypatch, tmp_path
) -> None:
    """The handbook's own entry, the only one, is removed during a run,
    and ontology.yaml cannot be read when the run is done: the run is left
    open and the job fails, the handbook still indexed, so that the next
    request starts a run once no execution is active, which takes it out.
    A read that fails and then succeeds changes nothing."""
    from auto_ontology.dal import document_requests
    from auto_ontology.hopsworks import config
    from auto_ontology.jobs import documents as job

    handbook = f"{ROOT}/wwi_handbook.md"
    run, _ = _job_main(
        world, monkeypatch, tmp_path, [{"path": handbook, "kinds": ["guide"]}]
    )
    none_left = dataclasses.replace(config.load(), documents=())
    reads: list[int] = []
    failing = {"reads": job.READS}

    def read_now() -> config.OntologyConfig:
        reads.append(1)
        if len(reads) <= failing["reads"]:
            raise config.ConfigError("cannot read ontology.yaml now: HopsFS is away")
        return none_left

    def asking(*args: Any) -> Any:
        if len(run.published) == 1:
            document_requests.ask_run()
        return report(*args)

    report = job.write_report
    monkeypatch.setattr(config, "read_now", read_now)
    monkeypatch.setattr(job, "write_report", asking)

    assert job.main([]) == 1

    assert (len(reads), run.published) == (job.READS, ["documents"])
    assert document_id(handbook) in world.store().documents()
    after = document_requests.ask_run()
    assert (after.claim, after.stale) == (None, True)

    monkeypatch.setattr(config, "load", lambda: none_left)
    reads.clear()
    failing["reads"] = job.READS - 1
    assert job.main([]) == 0
    assert len(reads) == job.READS
    assert world.store().documents() == {}
    assert document_requests.ask_run().claim is not None


def _asked_during_every_run(world, monkeypatch, tmp_path) -> None:
    """The documents job's ``main`` over ``world`` (:func:`_job_main`),
    with a run asked for during each of its runs, so that after the last
    it may make it hands over to a new execution."""
    from auto_ontology.dal import document_requests
    from auto_ontology.jobs import documents as job

    _job_main(world, monkeypatch, tmp_path, [{"path": ROOT, "kinds": ["glossary"]}])
    report = job.write_report

    def asking(*args: Any) -> Any:
        document_requests.ask_run()
        return report(*args)

    monkeypatch.setattr(job, "write_report", asking)


@pytest.mark.parametrize(
    ("successor", "code"),
    [
        ({"started": True}, 0),
        ({"error": "ConnectionError: no room for the execution"}, 1),
    ],
)
def test_a_handover_no_successor_takes_fails_the_job(
    world, monkeypatch, tmp_path, successor: dict[str, Any], code: int
) -> None:
    """After the last run, the job ends 0 when it started the next
    execution, and 1 when it could not start it."""
    from auto_ontology.hopsworks import jobs
    from auto_ontology.jobs import documents as job

    _asked_during_every_run(world, monkeypatch, tmp_path)
    monkeypatch.setattr(
        jobs,
        "documents_job",
        lambda **asked: jobs.DocumentsJob(
            "sales-ontology-documents", exists=True, **successor
        ),
    )

    assert job.main([]) == code


def test_a_handover_to_a_documents_job_that_is_gone_fails_the_job(
    world, monkeypatch, tmp_path
) -> None:
    """The documents job is no longer in the project when an execution
    hands over after its last run: the job ends 1, and the run asked for is
    left to the next request, which starts it."""
    from auto_ontology.dal import document_requests
    from auto_ontology.hopsworks.tests.system_files import ingest_job, job_api
    from auto_ontology.jobs import documents as job

    _asked_during_every_run(world, monkeypatch, tmp_path)
    api = job_api(monkeypatch, ingest_job())

    assert job.main([]) == 1

    assert api.created == []
    assert document_requests.ask_run().claim is not None


def test_a_handover_another_request_holds_ends_the_job_without_error(
    world, monkeypatch, tmp_path
) -> None:
    """Another request claims the start of the next run after the
    execution closed its runs, before the execution asks to start one: the
    execution starts none and ends 0, and the claim stays the other
    request's."""
    from auto_ontology.dal import document_requests
    from auto_ontology.hopsworks.tests.system_files import job_api, pipeline_job
    from auto_ontology.jobs import documents as job

    _asked_during_every_run(world, monkeypatch, tmp_path)
    documents = pipeline_job("documents")
    job_api(monkeypatch, documents)
    close = document_requests.close_runs
    claims: list[str | None] = []

    def closed_and_claimed() -> None:
        close()
        claims.append(document_requests.ask_run().claim)

    monkeypatch.setattr(document_requests, "close_runs", closed_and_claimed)

    assert job.main([]) == 0

    assert claims[0] is not None
    assert documents.executions == []
    assert document_requests.ask_run() == document_requests.Asked()


def test_a_malformed_run_report_orders_nothing_and_stops_nothing(tmp_path):
    from auto_ontology.jobs import documents as job

    runs = tmp_path / "documents" / "runs"
    runs.mkdir(parents=True)
    glossary, notes = f"{ROOT}/wwi_glossary.pdf", f"{ROOT}/wwi_notes.md"
    reports = {
        "20261201T010000Z-1.json": {"extraction": ["not", "a", "mapping"]},
        "20261201T020000Z-2.json": {"extraction": {"incomplete": [{"path": notes}]}},
        "20261201T030000Z-3.json": {"extraction": {"held": notes}},
        "20261201T040000Z-4.json": {"extraction": {"incomplete": [glossary, 7]}},
    }
    for name, report in reports.items():
        (runs / name).write_text(json.dumps(report), encoding="utf-8")
    (runs / "20261201T050000Z-5.json").write_text("{", encoding="utf-8")

    found = job.recent_extractions(tmp_path)

    assert found == [
        {"incomplete": [], "held": []},
        {"incomplete": [], "held": []},
        {"incomplete": [], "held": []},
        {"incomplete": [glossary], "held": []},
    ]
    assert job._history(found) == ({glossary: 3}, set())


@pytest.fixture
def unrecorded_language():
    from auto_ontology.dal import schema as s
    from auto_ontology.dal.session import store
    from auto_ontology.documents.language import CONFIGURATION_KEY
    from auto_ontology.infra.mysql import store_configured

    if not store_configured():
        pytest.skip("MYSQL_* not set")

    def forget() -> None:
        table = s.configurations
        store().query_write(table.delete().where(table.c.key == CONFIGURATION_KEY))

    forget()
    yield
    forget()


def test_the_systems_language_is_recorded_once_from_the_passages(
    world, unrecorded_language
) -> None:
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.jobs.documents import extract_and_write, system_language

    world.run(ENTRIES)
    first = extract_and_write(world.last, oracle_model())
    world.run(ENTRIES)
    second = extract_and_write(world.last, oracle_model())

    assert (first["language"]["system"], first["language"]["from"]) == (
        "en",
        "documents",
    )
    assert set(first["language"]["characters"]) == {"en"}
    assert second["language"] == {"system": "en", "from": "recorded"}
    assert system_language("sv", []) == {"system": "sv", "from": "ontology.yaml"}


def test_the_next_run_cleans_what_the_rules_no_longer_state(world, sales) -> None:
    """Terms an older extraction made of a code, an identifier, an
    abbreviation and a generic word go on the next run, unless a person
    certified, rejected or edited them."""
    from auto_ontology.dal import documents as graph
    from auto_ontology.dal.terms import update_term
    from auto_ontology.documents.extract import EXTRACTION_VERSION
    from auto_ontology.documents.items import Citation, Extraction, TermItem
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.documents.writes import build
    from auto_ontology.jobs.documents import extract_and_write

    world.run(ENTRIES)
    extract_and_write(world.last, oracle_model())
    path = f"{ROOT}/wwi_codes.xlsx"
    codes = world.last.pending(world.store().documents()[document_id(path)])
    row = codes.passages[0]
    names = ("D", "SALES_ORDERS", "SKU", "Colour", "S", "C", "Date")
    older = Extraction(
        terms=[
            TermItem(
                name,
                "As the older run read it.",
                (),
                Citation(row.passage_id, row.text),
            )
            for name in names
        ]
    )
    graph.write_document(
        build(codes.info, older, graph.snapshot()), EXTRACTION_VERSION - 1
    )
    before = {i["name"]: i for i in graph.list_items(kinds=["Term"])}
    assert set(names) <= set(before)
    graph.certify("Term", before["S"]["id"], by="anna")
    graph.reject("Term", before["C"]["id"], by="anna")
    update_term(
        before["Date"]["id"],
        description="A day, as we write it.",
        modified_by="anna",
        touch=True,
    )

    world.run(ENTRIES)
    report = extract_and_write(world.last, oracle_model())

    assert report["extracted"] == 1
    terms = {i["name"]: i for i in graph.list_items(kinds=["Term"])}
    assert not {"D", "SALES_ORDERS", "SKU", "Colour"} & set(terms)
    assert (terms["S"]["state"], terms["C"]["state"]) == ("certified", "rejected")
    assert terms["Date"]["source_lost"]
    # The Terms list says so too, as Extracted items does.
    from auto_ontology.server.terms.service import list_terms_page

    listed = {term["name"]: term for term in list_terms_page()["terms"]}
    assert (listed["Date"]["source"], listed["Date"]["source_lost"]) == (
        "document",
        True,
    )
    assert listed["S"]["source_lost"] is False


def test_a_term_an_older_run_made_of_a_relations_end_goes_with_the_relation(
    world, sales
) -> None:
    """An older extraction made a Term, without a definition, of each end
    of a relation that no rule refused, cited by its document: on the next
    run the relation is refused for its end and the Term goes."""
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.extract import EXTRACTION_VERSION
    from auto_ontology.documents.items import Citation, relation_id, term_id
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.documents.writes import DocumentWrite, Link, Node
    from auto_ontology.jobs.documents import extract_and_write
    from auto_ontology.store import cypher

    world.run(ENTRIES)
    extract_and_write(world.last, oracle_model())
    path = f"{ROOT}/wwi_glossary.pdf"
    glossary = world.last.pending(world.store().documents()[document_id(path)])
    quote = "A frog run is part of a dock slot."
    row = next(p for p in glossary.passages if quote in p.text)
    cited = Citation(row.passage_id, quote)
    run, slot = term_id("Frog run"), term_id("Dock slot")
    older = DocumentWrite(
        glossary.info,
        nodes=[
            Node("Term", run, {"name": "Frog run", "description": "A run."}, cited),
            Node("Term", slot, {"name": "Dock slot", "description": None}, cited),
        ],
        links=[
            Link(
                "PART_OF",
                relation_id("PART_OF", run, slot, glossary.info.id),
                ("Term", run),
                ("Term", slot),
                cited,
            )
        ],
    )
    graph.write_document(older, EXTRACTION_VERSION - 1)
    # As written before a citation said whether its document defines.
    cypher.write("MATCH (:Term {name: 'Dock slot'})-[c:CITES]->() REMOVE c.text")
    assert "Frog run PART_OF Dock slot" in {
        i["name"] for i in graph.list_items(kinds=["PART_OF"])
    }

    world.run(ENTRIES)
    report = extract_and_write(world.last, oracle_model())

    assert report["extracted"] == 1
    assert "Dock slot" not in {i["name"] for i in graph.list_items(kinds=["Term"])}
    assert "Frog run PART_OF Dock slot" not in {
        i["name"] for i in graph.list_items(kinds=["PART_OF"])
    }
    assert report["refused"]["relation: a term no document defines"] == 1


def test_a_term_an_older_run_matched_by_meaning_is_matched_afresh(world, sales) -> None:
    """An older extraction added Chiller stock's definition to the Product
    Term, to which it was near in meaning, and so made it a synonym of
    Product: the next run does not find Product by that synonym, and
    Chiller stock is a Term of its own again."""
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.extract import EXTRACTION_VERSION
    from auto_ontology.documents.items import Citation, Extraction, TermItem
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.documents.writes import build
    from auto_ontology.jobs.documents import extract_and_write

    world.run(ENTRIES)
    extract_and_write(world.last, oracle_model())
    snapshot = graph.snapshot()
    product = next(t for t in snapshot.terms if t.name == "Product")
    path = f"{ROOT}/wwi_glossary.pdf"
    glossary = world.last.pending(world.store().documents()[document_id(path)])
    row = glossary.passages[0]
    older = Extraction(
        terms=[
            TermItem(
                "Chiller stock",
                "As the older run read it.",
                (),
                Citation(row.passage_id, row.text),
                match=product.id,
                matched_by="meaning",
            )
        ]
    )
    graph.write_document(build(glossary.info, older, snapshot), EXTRACTION_VERSION - 1)
    assert "Chiller stock" in next(
        t.synonyms for t in graph.snapshot().terms if t.id == product.id
    )

    world.run(ENTRIES)
    extract_and_write(world.last, oracle_model())

    items = graph.list_items()
    assert "Chiller stock" in {i["name"] for i in items if i["kind"] == "Term"}
    added = [
        i["synonyms"]
        for i in items
        if i["kind"] == "addition" and i["target"]["id"] == product.id
    ]
    assert added and not any("Chiller stock" in synonyms for synonyms in added)


def test_a_generic_word_an_older_run_made_a_term_of_goes_when_judged_generic_again(
    world, sales
) -> None:
    """The Term an older extraction made of a word the model now judges
    generic is no Term of the graph for the next run: only the document
    being extracted again cites it, so the word is refused and the Term
    goes, as on a new system."""
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.extract import EXTRACTION_VERSION
    from auto_ontology.documents.items import Citation, Extraction, TermItem
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.documents.writes import build
    from auto_ontology.jobs.documents import extract_and_write

    world.run(ENTRIES)
    extract_and_write(world.last, oracle_model())
    path = f"{ROOT}/wwi_glossary.pdf"
    glossary = world.last.pending(world.store().documents()[document_id(path)])
    row = glossary.passages[0]
    generic = {"Revenue", "Customer category"}
    older = Extraction(
        terms=[
            TermItem(
                name,
                "As the older run read it.",
                (),
                Citation(row.passage_id, row.text),
            )
            for name in sorted(generic)
        ]
    )
    graph.write_document(
        build(glossary.info, older, graph.snapshot()), EXTRACTION_VERSION - 1
    )
    assert generic <= {i["name"] for i in graph.list_items(kinds=["Term"])}

    world.run(ENTRIES)
    report = extract_and_write(world.last, oracle_model())

    assert report["extracted"] == 1
    assert not generic & {i["name"] for i in graph.list_items(kinds=["Term"])}
    assert report["refused"].get("generic word", 0) >= len(generic)


def test_a_removed_file_leaves_and_is_read_again_only_once_added_again(
    world, sales
) -> None:
    """The wwi handbook is removed from its directory's entry: the next run
    takes its passages and its statements out, as the dry run of the same
    removal said, keeps the rule a person certified, and no later run reads
    it until it is added again."""
    import copy

    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.hopsworks.config import DocumentsEntry
    from auto_ontology.hopsworks.ontology_yaml import readded, without_files
    from auto_ontology.jobs.documents import extract_and_write
    from auto_ontology.store.context import graph_transaction

    world.run(ENTRIES)
    extract_and_write(world.last, oracle_model())
    handbook = f"{ROOT}/wwi_handbook.md"
    gone = document_id(handbook)
    assert world.store().passages(gone)
    stated = graph.stated_by([gone])
    rule = next(i for i in stated if i["kind"] == "BusinessRule")
    graph.certify("BusinessRule", rule["id"], by="anna")
    stated = graph.stated_by([gone])

    class Discarded(Exception):
        pass

    dry: list[graph.Removal] = []
    with pytest.raises(Discarded):
        with graph_transaction():
            dry.append(graph.take_out([gone]))
            raise Discarded
    assert graph.stated_by([gone]) == stated
    document = {"documents": copy.deepcopy(ENTRIES)}
    dropped, refused = without_files(document, [handbook])
    assert (dropped, refused) == (set(), {})
    removed = document["documents"]
    assert removed[0] == {
        **ENTRIES[0],
        "exclude": ["wwi_handbook.md"],
        "removed": ["wwi_handbook.md"],
    }

    report = world.run(removed)
    extraction = extract_and_write(world.last, oracle_model())

    assert handbook not in world.files.reads
    assert (report.removed, extraction["documents_removed"]) == (1, 1)
    assert world.store().passages(gone) == []
    assert gone not in world.store().documents()
    assert graph.removal(stated, [gone]) == dry[0]
    assert dry[0].certified >= 1 and sum(dry[0].removed.values()) > 0
    (kept,) = [i for i in graph.list_items() if i["id"] == rule["id"]]
    assert (kept["state"], kept["source_lost"]) == ("certified", True)

    world.run(removed)
    assert handbook not in world.files.reads

    added_again = [
        readded(entry, [DocumentsEntry(handbook, ("guide",))]) for entry in removed
    ]
    assert added_again == ENTRIES
    world.run(added_again)
    assert handbook in world.files.reads
    assert world.store().passages(gone)


# region A file an owner asked to delete


def _delete_asked(
    path: str, keeps: list[str], *, file_id: int | None = None, deleted: bool = False
) -> dict[str, dict[str, Any]]:
    """The requests of one document whose file an owner asked to delete,
    keeping ``keeps`` of it, as the job reads them: before it deleted the
    file, or after. ``file_id`` is the inode id of the file the owner
    confirmed; ``None`` as in a request recorded before the app kept it."""
    when = datetime(2026, 12, 1, 14, tzinfo=UTC)
    return {
        document_id(path): {
            "path": path,
            "delete_requested_by": "anna",
            "delete_requested_at": when,
            "delete_keeps": keeps,
            "delete_file_id": file_id,
            "file_deleted_at": when if deleted else None,
        }
    }


def test_a_file_replaced_while_its_deletion_waits_stays_and_the_request_ends(
    world,
) -> None:
    """The owner asked for the notice's file to be deleted, and before the
    run another file was put at its path, which no entry selects since the
    app took the notice's own entry out: the run leaves that file, takes out
    what the request did not keep of the document, and says why."""
    world.run([{"path": NOTICE, "kinds": ["guide"]}])
    notice = document_id(NOTICE)
    asked = _delete_asked(NOTICE, [], file_id=world.files.inode(NOTICE))
    world.files.put(
        NOTICE, b"%PDF-1.4 another notice", datetime(2026, 12, 2, tzinfo=UTC)
    )
    replacement = world.files.files[NOTICE]
    recorded: list[str] = []

    report = world.run([], requests=asked, record_deleted=recorded.append)

    assert world.files.deleted == [] and world.files.files[NOTICE] == replacement
    assert recorded == report.files_deleted == [notice]
    assert (report.failures, report.removed) == ([], 1)
    assert notice not in world.store().documents()
    assert report.skipped == [
        {
            "path": NOTICE,
            "reason": "not deleted: the file at the path was replaced after "
            "its deletion was asked",
        }
    ]


def test_a_file_replaced_while_its_deletion_waits_is_read_where_an_entry_selects_it(
    world,
) -> None:
    world.run(ENTRIES)
    notice = document_id(NOTICE)
    asked = _delete_asked(NOTICE, [], file_id=world.files.inode(NOTICE))
    data, _ = world.files.files[NOTICE]
    world.files.put(NOTICE, data, datetime(2026, 12, 2, tzinfo=UTC))

    report = world.run(ENTRIES, requests=asked)

    assert world.files.deleted == [] and NOTICE in world.files.files
    assert report.deletions_off == [notice] and world.last.deleted == {}
    assert (report.removed, report.failures) == (0, [])
    assert world.store().passages(notice) != []


def test_a_retried_deletion_leaves_a_file_put_at_the_path_since(world) -> None:
    """The run deleted the notice's file and could not record it; another
    file is put at the path before the next run, which finds the request
    still to do and leaves that file."""
    world.run(ENTRIES)
    notice = document_id(NOTICE)
    data, _ = world.files.files[NOTICE]
    asked = _delete_asked(NOTICE, [], file_id=world.files.inode(NOTICE))

    def unrecorded(identifier: str) -> None:
        raise ConnectionError("RonDB is not answering")

    with pytest.raises(ConnectionError):
        world.run(ENTRIES, requests=asked, record_deleted=unrecorded)
    assert world.files.deleted == [NOTICE]
    world.files.put(NOTICE, data, datetime(2026, 12, 2, tzinfo=UTC))

    report = world.run(ENTRIES, requests=asked)

    assert world.files.deleted == [NOTICE] and NOTICE in world.files.files
    assert report.failures == [] and report.deletions_off == [notice]


def test_a_deletion_that_names_no_file_leaves_the_file_at_its_path(world) -> None:
    """A request recorded before the app kept which file the owner confirmed
    names none: the run deletes no file, keeps what the request keeps of the
    document, ends the request and says why."""
    world.run([{"path": NOTICE, "kinds": ["guide"]}])
    notice = document_id(NOTICE)
    passages = world.store().passages(notice)

    report = world.run([], requests=_delete_asked(NOTICE, ["passages"]))

    assert NOTICE in world.files.files and world.files.deleted == []
    assert report.files_deleted == [notice] and report.failures == []
    assert world.store().passages(notice) == passages
    assert report.skipped == [
        {
            "path": NOTICE,
            "reason": "not deleted: the request does not say which file it was, "
            "so the file at the path is left",
        }
    ]


def test_a_document_whose_deletion_is_being_asked_keeps_what_it_has(world) -> None:
    """The app took the handbook's own entry out of ontology.yaml and has
    not recorded the deletion of its file yet: the run, which finds no
    entry of it, keeps its passages and statements; without the hold it
    leaves as a document no entry names."""
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.infra.mysql import store_configured
    from auto_ontology.jobs.documents import extract_and_write

    if not store_configured():
        pytest.skip("MYSQL_* not set")
    handbook = document_id(HANDBOOK)
    world.run(NAMED[:1])
    extract_and_write(world.last, oracle_model())
    passages = world.store().passages(handbook)
    stated = graph.list_items(kinds=["BusinessRule"])
    assert passages != [] and stated != []
    held = {handbook: {"path": HANDBOOK, "delete_held": True}}

    report = world.run([], requests=held)
    extraction = extract_and_write(world.last, oracle_model())

    assert (report.removed, extraction["documents_removed"]) == (0, 0)
    assert (report.files_deleted, report.deletions_done) == ([], [])
    assert world.store().passages(handbook) == passages
    assert graph.list_items(kinds=["BusinessRule"]) == stated
    assert HANDBOOK in world.files.files

    assert world.run([], requests={}).removed == 1


def _handbook_pending(
    world, monkeypatch, tmp_path, request
) -> tuple[str, int, list, list]:
    """The handbook read and extracted by the job under its own entry, and
    then its deletion written as pending, keeping everything, by an app that
    stopped before it completed it: its document id, its file's inode id,
    its passages and the rules it stated."""
    from auto_ontology.dal import document_requests
    from auto_ontology.dal import documents as graph
    from auto_ontology.jobs import documents as job

    _job_main(world, monkeypatch, tmp_path, NAMED)
    assert job.main([]) == 0
    handbook = document_id(HANDBOOK)
    passages = world.store().passages(handbook)
    stated = graph.list_items(kinds=["BusinessRule"])
    assert passages != [] and stated != []
    inode = world.files.inode(HANDBOOK)
    document_requests.hold_delete(
        {handbook: HANDBOOK},
        document_requests.KEEPS,
        by="anna",
        file_ids={handbook: inode},
    )
    request.addfinalizer(lambda: document_requests.forget([handbook]))
    return handbook, inode, passages, stated


def _past_the_hold(monkeypatch) -> None:
    from datetime import timedelta

    from auto_ontology.dal import document_requests
    from auto_ontology.dal.types import utcnow

    later = utcnow() + timedelta(seconds=document_requests.HOLD_SECONDS + 1)
    monkeypatch.setattr(document_requests, "utcnow", lambda: later)


def test_a_pending_deletion_whose_entry_is_gone_is_completed_by_the_job(
    world, monkeypatch, tmp_path, request
) -> None:
    """The app took the handbook's own entry out of ontology.yaml and could
    not record the deletion, which asked to keep everything. Past the hold
    time the job completes it as asked: the confirmed file goes, its
    passages and statements stay."""
    from auto_ontology.dal import document_requests
    from auto_ontology.dal import documents as graph
    from auto_ontology.jobs import documents as job

    handbook, inode, passages, stated = _handbook_pending(
        world, monkeypatch, tmp_path, request
    )
    _job_main(world, monkeypatch, tmp_path, NAMED[1:])
    _past_the_hold(monkeypatch)

    assert job.main([]) == 0

    found = document_requests.requests()[handbook]
    assert (found["delete_keeps"], found["delete_file_id"]) == (
        ["passages", "statements"],
        inode,
    )
    assert found["file_deleted_at"] is not None and found["delete_held"] is False
    assert world.files.deleted == [HANDBOOK]
    assert world.store().passages(handbook) == passages
    assert graph.list_items(kinds=["BusinessRule"]) == stated


def test_a_completed_pending_deletion_leaves_a_file_put_at_the_path_since(
    world, monkeypatch, tmp_path, request
) -> None:
    from auto_ontology.dal import document_requests
    from auto_ontology.jobs import documents as job

    handbook, _, passages, _ = _handbook_pending(world, monkeypatch, tmp_path, request)
    data, _ = world.files.files[HANDBOOK]
    world.files.put(HANDBOOK, data, datetime(2026, 12, 2, tzinfo=UTC))
    _job_main(world, monkeypatch, tmp_path, NAMED[1:])
    _past_the_hold(monkeypatch)

    assert job.main([]) == 0

    assert world.files.deleted == [] and HANDBOOK in world.files.files
    assert document_requests.requests()[handbook]["file_deleted_at"] is not None
    assert world.store().passages(handbook) == passages


def test_a_pending_deletion_whose_entry_is_still_there_is_dropped_by_the_job(
    world, monkeypatch, tmp_path, request
) -> None:
    """The update of ontology.yaml never happened: past the hold time the
    job drops the pending deletion, and nothing changes."""
    from auto_ontology.dal import document_requests
    from auto_ontology.dal import documents as graph
    from auto_ontology.jobs import documents as job

    handbook, _, passages, stated = _handbook_pending(
        world, monkeypatch, tmp_path, request
    )
    _past_the_hold(monkeypatch)

    assert job.main([]) == 0

    assert handbook not in document_requests.requests()
    assert world.files.deleted == [] and HANDBOOK in world.files.files
    assert world.store().passages(handbook) == passages
    assert graph.list_items(kinds=["BusinessRule"]) == stated


def test_an_entry_added_again_drops_only_its_own_documents_pending_deletion(
    world, monkeypatch, tmp_path, request
) -> None:
    """The handbook and the order guide, each with an entry of its own, were
    asked to be deleted together, keeping everything; both entries left
    ontology.yaml, the request was not recorded, and the guide's entry was
    added again. Past the hold time the job completes the handbook's as
    asked and drops the guide's, which stays a document like any other."""
    from auto_ontology.dal import document_requests
    from auto_ontology.jobs import documents as job

    guide_path = f"{ROOT}/wwi_order_guide.docx"
    own = [NAMED[0], {"path": guide_path, "kinds": ["guide"]}, NAMED[1]]
    _job_main(world, monkeypatch, tmp_path, own)
    assert job.main([]) == 0
    handbook, guide = document_id(HANDBOOK), document_id(guide_path)
    passages = {i: world.store().passages(i) for i in (handbook, guide)}
    assert passages[handbook] != [] and passages[guide] != []
    inode = world.files.inode(HANDBOOK)
    document_requests.hold_delete(
        {handbook: HANDBOOK, guide: guide_path},
        document_requests.KEEPS,
        by="anna",
        file_ids={handbook: inode, guide: world.files.inode(guide_path)},
    )
    request.addfinalizer(lambda: document_requests.forget([handbook, guide]))
    _job_main(world, monkeypatch, tmp_path, own[1:])
    _past_the_hold(monkeypatch)

    assert job.main([]) == 0

    found = document_requests.requests()
    assert (found[handbook]["delete_keeps"], found[handbook]["delete_file_id"]) == (
        ["passages", "statements"],
        inode,
    )
    assert world.files.deleted == [HANDBOOK]
    assert world.store().passages(handbook) == passages[handbook]
    assert guide not in found
    assert guide_path in world.files.files
    assert world.store().passages(guide) == passages[guide]


def test_a_pending_deletion_younger_than_the_hold_is_left_to_its_call(
    world, monkeypatch, tmp_path, request
) -> None:
    """The app is between its writes: its entry is gone and the request not
    recorded yet. The job decides nothing and keeps the document as it is."""
    from auto_ontology.dal import document_requests
    from auto_ontology.dal import documents as graph
    from auto_ontology.jobs import documents as job

    handbook, _, passages, stated = _handbook_pending(
        world, monkeypatch, tmp_path, request
    )
    _job_main(world, monkeypatch, tmp_path, NAMED[1:])

    assert job.main([]) == 0

    found = document_requests.requests()[handbook]
    assert found["delete_held"] is True and found["delete_requested_at"] is None
    assert world.files.deleted == [] and HANDBOOK in world.files.files
    assert world.store().passages(handbook) == passages
    assert graph.list_items(kinds=["BusinessRule"]) == stated


def test_a_file_asked_to_be_deleted_goes_with_its_passages_ledger_and_row(
    world,
) -> None:
    world.run(ENTRIES)
    notice = document_id(NOTICE)

    report = world.run(
        ENTRIES, requests=_delete_asked(NOTICE, [], file_id=world.files.inode(NOTICE))
    )

    assert world.files.deleted == [NOTICE] and NOTICE not in world.files.files
    assert report.files_deleted == [notice]
    assert (report.removed, report.passages_deleted, report.failures) == (1, 2, [])
    store = world.store()
    assert notice not in store.documents()
    assert store.passages(notice) == [] and store.pages(notice) == []
    # The other documents are read as before.
    assert report.unchanged == 4


def test_a_deleted_file_keeps_its_passages_while_they_are_asked_to_stay(
    world,
) -> None:
    world.run(ENTRIES)
    notice = document_id(NOTICE)
    before = world.store().passages(notice)

    asked = _delete_asked(NOTICE, ["passages"], file_id=world.files.inode(NOTICE))
    report = world.run(ENTRIES, requests=asked)

    assert world.files.deleted == [NOTICE]
    assert (report.files_deleted, report.removed) == ([notice], 0)
    assert world.last.deleted == {notice: frozenset({"passages"})}
    store = world.store()
    assert store.documents()[notice].status == "read"
    assert store.passages(notice) == before

    # Every later run finds the file gone and leaves the document as it is.
    later = world.run(
        ENTRIES, requests=_delete_asked(NOTICE, ["passages"], deleted=True)
    )
    assert (later.files_deleted, later.removed, later.failures) == ([], 0, [])
    assert world.store().passages(notice) == before

    # Asked again without them, they go as a missing file's do.
    purged = world.run(ENTRIES, requests=_delete_asked(NOTICE, [], deleted=True))
    assert (purged.removed, purged.passages_deleted) == (1, 2)
    assert notice not in world.store().documents()


def test_a_file_that_cannot_be_deleted_fails_the_run_and_stays_a_document(
    world,
) -> None:
    world.run(ENTRIES)
    world.files.undeletable.add(NOTICE)

    report = world.run(
        ENTRIES, requests=_delete_asked(NOTICE, [], file_id=world.files.inode(NOTICE))
    )

    assert NOTICE in world.files.files and report.files_deleted == []
    assert report.failures == [
        {
            "path": NOTICE,
            "error": f"not deleted: ConnectionError: deleting {NOTICE} failed",
        }
    ]
    assert report.failed == 1
    assert (report.removed, world.last.deleted) == (0, {})
    assert document_id(NOTICE) in world.store().documents()


def test_a_file_that_cannot_be_deleted_keeps_its_document_though_no_entry_names_it(
    world,
) -> None:
    """The app takes a file's own entry out as it records its deletion, so
    the run that cannot delete the file finds it under no entry."""
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.infra.mysql import store_configured
    from auto_ontology.jobs.documents import extract_and_write

    if not store_configured():
        pytest.skip("MYSQL_* not set")
    handbook = document_id(HANDBOOK)
    world.run(NAMED[:1])
    extract_and_write(world.last, oracle_model())
    passages = world.store().passages(handbook)
    stated = graph.list_items(kinds=["BusinessRule"])
    assert passages != [] and stated != []
    world.files.undeletable.add(HANDBOOK)
    asked = _delete_asked(
        HANDBOOK, ["passages", "statements"], file_id=world.files.inode(HANDBOOK)
    )

    report = world.run([], requests=asked)
    extraction = extract_and_write(world.last, oracle_model())

    assert HANDBOOK in world.files.files and report.files_deleted == []
    assert [failure["path"] for failure in report.failures] == [HANDBOOK]
    assert (report.removed, extraction["documents_removed"]) == (0, 0)
    assert world.store().passages(handbook) == passages
    assert graph.list_items(kinds=["BusinessRule"]) == stated

    # Its row gone, as after a run that ended before its second half, what
    # it stated stays all the same.
    world.store().delete_document(handbook)
    world.run([], requests=asked)
    assert extract_and_write(world.last, oracle_model())["documents_removed"] == 0
    assert graph.list_items(kinds=["BusinessRule"]) == stated


def test_a_files_deletion_is_recorded_though_the_run_fails_after_it(
    world, monkeypatch, tmp_path, request
) -> None:
    """The run deletes the notice's file and then cannot read the documents
    feature group: the deletion is recorded all the same, so the next run
    reads a file put at the path since as a new one and deletes nothing."""
    from auto_ontology.dal import document_requests
    from auto_ontology.jobs import documents as job

    _job_main(world, monkeypatch, tmp_path, ENTRIES[1:])
    notice = document_id(NOTICE)
    data, _ = world.files.files[NOTICE]
    document_requests.ask_delete(
        {notice: NOTICE}, [], by="anna", file_ids={notice: world.files.inode(NOTICE)}
    )
    request.addfinalizer(lambda: document_requests.forget([notice]))

    def unreadable(store: DocumentStore) -> dict:
        raise ConnectionError("the documents feature group cannot be read")

    with monkeypatch.context() as failing:
        failing.setattr(DocumentStore, "documents", unreadable)
        with pytest.raises(ConnectionError):
            job.main([])

    assert world.files.deleted == [NOTICE]
    assert document_requests.requests()[notice]["file_deleted_at"] is not None

    world.files.put(NOTICE, data, datetime(2026, 12, 2, tzinfo=UTC))
    assert job.main([]) == 0

    assert world.files.deleted == [NOTICE] and NOTICE in world.files.files
    assert document_requests.requests()[notice]["delete_requested_at"] is None
    assert notice in world.store().documents()


def test_a_file_the_guard_refuses_now_is_not_deleted_and_its_deletion_is_off(
    world,
) -> None:
    private = "Users/bo/notes.md"
    world.files.put(private, b"# Notes\n")
    world.run(ENTRIES)

    report = world.run(
        ENTRIES, requests=_delete_asked(private, []), guard=Guard("anna", None)
    )

    assert private in world.files.files and world.files.deleted == []
    assert report.deletions_off == [document_id(private)]
    assert report.files_deleted == [] and report.failures == []
    assert [skipped["path"] for skipped in report.skipped] == [private]
    assert report.skipped[0]["reason"].startswith("not deleted: ")


def test_a_file_at_a_deleted_path_again_is_a_document_like_any_other(world) -> None:
    world.run(ENTRIES)
    notice = document_id(NOTICE)
    data, _ = world.files.files[NOTICE]
    world.run(
        ENTRIES,
        requests=_delete_asked(
            NOTICE, ["passages", "statements"], file_id=world.files.inode(NOTICE)
        ),
    )
    assert NOTICE not in world.files.files

    world.files.put(NOTICE, data, datetime(2026, 12, 2, tzinfo=UTC))
    report = world.run(
        ENTRIES,
        requests=_delete_asked(NOTICE, ["passages", "statements"], deleted=True),
    )

    assert report.deletions_off == [notice] and world.last.deleted == {}
    assert notice in world.store().documents()
    assert NOTICE not in world.files.deleted[1:]


def test_a_deleted_files_statements_stay_or_go_as_asked(world, monkeypatch) -> None:
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.infra.mysql import store_configured
    from auto_ontology.jobs.documents import extract_and_write

    if not store_configured():
        pytest.skip("MYSQL_* not set")
    listed, _ = dataset_files(monkeypatch, world.files)
    entries = NAMED[:1]
    handbook = document_id(HANDBOOK)
    world.run(entries, files=listed)
    extract_and_write(world.last, oracle_model())
    stated = graph.list_items(kinds=["BusinessRule"])
    assert handbook in graph.extracted() and stated != []

    # The file goes, its passages too; what it stated stays.
    asked = _delete_asked(HANDBOOK, ["statements"], file_id=world.files.inode(HANDBOOK))
    report = world.run(entries, files=listed, requests=asked)
    kept = extract_and_write(world.last, oracle_model())

    assert world.files.deleted == [HANDBOOK] and report.removed == 1
    assert handbook not in world.store().documents()
    assert (kept["documents_removed"], kept["failed"]) == (0, [])
    assert handbook in graph.extracted()
    assert graph.list_items(kinds=["BusinessRule"]) == stated
    assert report.deletions_done == []

    # No later run reads the document again or takes the statements out.
    world.run(
        entries,
        files=listed,
        requests=_delete_asked(HANDBOOK, ["statements"], deleted=True),
    )
    later = extract_and_write(world.last, oracle_model())
    assert (later["documents_removed"], later["calls"]) == (0, 0)
    assert graph.list_items(kinds=["BusinessRule"]) == stated

    # Asked again with nothing kept, they leave, and the request is done.
    last = world.run(
        entries, files=listed, requests=_delete_asked(HANDBOOK, [], deleted=True)
    )
    gone = extract_and_write(world.last, oracle_model())
    assert gone["documents_removed"] == 1
    assert handbook not in graph.extracted() and graph.list_items() == []
    assert last.deletions_done == [handbook]


def test_a_deleted_files_passages_stay_while_its_statements_go(
    world, monkeypatch
) -> None:
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.tests.support import oracle_model
    from auto_ontology.infra.mysql import store_configured
    from auto_ontology.jobs.documents import extract_and_write

    if not store_configured():
        pytest.skip("MYSQL_* not set")
    listed, _ = dataset_files(monkeypatch, world.files)
    entries = NAMED[:1]
    handbook = document_id(HANDBOOK)
    world.run(entries, files=listed)
    extract_and_write(world.last, oracle_model())
    passages = world.store().passages(handbook)
    assert handbook in graph.extracted() and passages != []

    asked = _delete_asked(HANDBOOK, ["passages"], file_id=world.files.inode(HANDBOOK))
    report = world.run(entries, files=listed, requests=asked)
    extraction = extract_and_write(world.last, oracle_model())

    assert (report.removed, report.deletions_done) == (0, [])
    assert world.store().passages(handbook) == passages
    assert extraction["documents_removed"] == 1
    assert handbook not in graph.extracted() and graph.list_items() == []
    # Its row still says read, and no run extracts it again.
    again = extract_and_write(world.last, oracle_model())
    assert (again["calls"], again["failed"]) == (0, [])


# endregion
