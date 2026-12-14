# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""Adding documents from the app, through the app's identity check and route
permissions: the project's files behind the path guard, the counts, the fast
model's kinds and patterns, and ontology.yaml's entries with the documents
job, over the wwi order desk's documents."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from auto_ontology.documents.guard import Guard
from auto_ontology.documents.model import document_id
from auto_ontology.documents.tests.fakes import Files, dataset_files
from auto_ontology.hopsworks import identity, ontology_yaml
from auto_ontology.hopsworks.tests.system_files import (
    NEXT_RUN,
    ingest_job,
    job_api,
    system_directory,
)
from auto_ontology.server import authz
from auto_ontology.server.document_files import router as files_router
from auto_ontology.server.entities.tests.test_router import KEY, _signed

OWNER, SCIENTIST, OBSERVER = "meb10000", "scientist", "observer"
#: Data owners of the project who are not the system's owner.
CURATOR, PLANNER = "curator", "planner"
SYSTEM = "Users/meb10000/sales-ontology"
ROOT = "Resources/wwi_documents"
FIXTURES = Path(__file__).parents[3] / "documents" / "tests" / "fixtures" / "wwi"
WHEN = datetime(2026, 12, 1, tzinfo=UTC)
GUARD = Guard(SYSTEM, OWNER)


class Model:
    """The system's fast model, answering each schema as ``answers`` says;
    ``asked`` keeps the schema, the system message and the user message."""

    def __init__(self, **answers: Any) -> None:
        self.answers = answers
        self.asked: list[tuple[str, str, str]] = []

    def __call__(self, messages: list[Any], schema: Any) -> Any:
        self.asked.append(
            (schema.__name__, str(messages[0].content), str(messages[1].content))
        )
        found = self.answers.get(schema.__name__)
        return None if found is None else schema.model_validate(found)


@pytest.fixture
def files(monkeypatch: pytest.MonkeyPatch) -> Files:
    """The project's files: three wwi documents, a draft and a notice below
    them, a picture, the owner's own handbook, another member's notes and a
    file of the system's own directory."""
    found = Files()
    for name in ("wwi_glossary.pdf", "wwi_handbook.md", "wwi_order_guide.docx"):
        found.put(f"{ROOT}/{name}", (FIXTURES / name).read_bytes(), WHEN)
    found.put(f"{ROOT}/drafts/wwi_order_guide_draft.md", b"# Draft\n", WHEN)
    found.put(f"{ROOT}/notices/wwi_notice.txt", b"The desk closes at five.\n", WHEN)
    found.put(f"{ROOT}/logo.png", b"png", WHEN)
    found.put("Users/meb10000/handbooks/desk.md", b"# Desk\n", WHEN)
    found.put("Users/colleague/private/notes.md", b"# Notes\n", WHEN)
    found.put(f"{SYSTEM}/chats/1/message.md", b"an answer\n", WHEN)
    listed, _ = dataset_files(monkeypatch, found)
    monkeypatch.setattr(files_router, "_files", lambda: listed)
    return found


@pytest.fixture
def system(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return system_directory(
        tmp_path,
        monkeypatch,
        documents=[{"path": ROOT, "kinds": ["glossary", "guide"]}],
    )


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, files: Files, system: Path) -> TestClient:
    monkeypatch.setenv(identity.KEY_ENV, KEY)
    monkeypatch.delenv("ONTOLOGY_DEV_USER", raising=False)
    roles = {
        OWNER: "admin",
        CURATOR: "admin",
        PLANNER: "admin",
        SCIENTIST: "editor",
        OBSERVER: "reader",
    }
    monkeypatch.setattr(identity.member_roles, "role", roles.get)
    monkeypatch.setattr(files_router, "_guard", lambda: GUARD)
    monkeypatch.setattr(files_router, "_rows", lambda: {})
    app = FastAPI(dependencies=[Depends(authz.authorize)])
    app.add_middleware(authz.IdentityMiddleware)
    app.include_router(files_router.router, prefix="/api")
    return TestClient(app)


def test_a_data_owner_browses_the_project_behind_the_guard(client) -> None:
    owner = _signed(OWNER)
    root = client.get("/api/project-files", headers=owner)
    assert root.status_code == 200, root.text
    assert [(i["path"], i["dir"]) for i in root.json()["data"]] == [
        ("Resources", True),
        ("Users", True),
    ]
    users = client.get("/api/project-files?path=Users", headers=owner).json()
    assert ([i["path"] for i in users["data"]], users["count"]) == (
        ["Users/meb10000"],
        1,
    )
    home = client.get("/api/project-files?path=Users/meb10000", headers=owner).json()
    assert [i["path"] for i in home["data"]] == ["Users/meb10000/handbooks"]
    listed = client.get(f"/api/project-files?path={ROOT}", headers=owner).json()
    assert {(i["name"], i["dir"]) for i in listed["data"]} >= {
        ("wwi_glossary.pdf", False),
        ("drafts", True),
    }

    other = client.get("/api/project-files?path=Users/colleague", headers=owner)
    assert other.status_code == 403
    assert "a member's home" in other.json()["detail"]
    assert (
        client.get("/api/project-files?path=Resources/gone", headers=owner).status_code
        == 404
    )
    for member in (SCIENTIST, OBSERVER):
        refused = client.get("/api/project-files", headers=_signed(member))
        assert refused.status_code == 403


def test_another_data_owner_is_refused_the_owners_home(
    client, system: Path, monkeypatch
) -> None:
    """The app reads the owner's home as the owner, and Hopsworks lets a
    member read only their own home: another Data owner may not list it,
    count it, have its files classified or add it, and the project's root
    lists no Users to them. Elsewhere they choose files as the owner does."""
    job_api(monkeypatch, ingest_job())
    model = Model(
        FileKinds={"files": [{"path": "x", "kind": "guide", "reason": "Desk"}]},
        Patterns={"include": ["*.md"], "exclude": [], "explanation": "Markdown"},
    )
    monkeypatch.setattr(files_router, "_ask", model)
    handbooks = "Users/meb10000/handbooks"
    desk = f"{handbooks}/desk.md"
    before = (system / "ontology.yaml").read_text()
    curator = _signed(CURATOR)

    for refused in (
        client.get(f"/api/project-files?path={handbooks}", headers=curator),
        client.post(
            "/api/documents/files/count", json={"path": handbooks}, headers=curator
        ),
        client.post("/api/documents/classify", json={"paths": [desk]}, headers=curator),
        client.post(
            "/api/documents/patterns",
            json={"path": handbooks, "request": "the desk handbooks"},
            headers=curator,
        ),
        client.post(
            "/api/documents/entries",
            json={"entries": [{"path": handbooks, "kinds": ["guide"]}]},
            headers=curator,
        ),
    ):
        assert refused.status_code == 403, refused.text
        assert "a member's home" in refused.json()["detail"]
    assert model.asked == []
    assert (system / "ontology.yaml").read_text() == before
    root = client.get("/api/project-files", headers=curator).json()
    assert [i["path"] for i in root["data"]] == ["Resources"]
    users = client.get("/api/project-files?path=Users", headers=curator).json()
    assert (users["data"], users["count"]) == ([], 0)

    counted = client.post(
        "/api/documents/files/count", json={"path": ROOT}, headers=curator
    )
    assert counted.status_code == 200, counted.text
    owner = _signed(OWNER)
    mine = client.post(
        "/api/documents/files/count", json={"path": handbooks}, headers=owner
    )
    assert (mine.status_code, mine.json()["data"]["matched_sample"]) == (
        200,
        ["desk.md"],
    )


def test_another_member_chooses_only_what_their_hopsfs_user_may_read(
    client, files: Files, system: Path, monkeypatch
) -> None:
    """The app reads the project as the owner, and asks Hopsworks what
    HopsFS lets another member's own user read. The owner's salaries file,
    a board directory closed to the curator and minutes an ACL entry
    refuses the curator, though their mode lets the dataset's group read
    them, are the owner's to read and not the curator's: the curator is not
    shown them, counted them, sent them to the model or refused for them,
    while the planner, another Data owner, is shown the minutes. An entry
    the curator adds names them, so the documents job reads of it only
    what they may read; the owner adding it again takes it as theirs."""
    job_api(monkeypatch, ingest_job(), _documents_job())
    salaries, minutes = f"{ROOT}/wwi_salaries.md", f"{ROOT}/wwi_minutes.md"
    board = f"{ROOT}/board"
    files.put(salaries, b"# Salaries\n", WHEN)
    files.put(minutes, b"# Minutes\n", WHEN)
    files.put(f"{board}/wwi_board_pack.md", b"# Board pack\n", WHEN)
    files.refused[CURATOR] = {salaries, minutes, board}
    files.refused[PLANNER] = {salaries, board}
    model = Model(
        FileKinds={"files": [{"path": "x", "kind": "guide", "reason": "Desk"}]},
        Patterns={"include": ["*.md"], "exclude": [], "explanation": "Markdown"},
    )
    monkeypatch.setattr(files_router, "_ask", model)
    owner, curator = _signed(OWNER), _signed(CURATOR)
    closed = {"wwi_salaries.md", "wwi_minutes.md", "board"}

    def names(listing: dict) -> set[str]:
        return {item["name"] for item in listing["data"]}

    shown = client.get("/api/project-files", params={"path": ROOT}, headers=owner)
    assert closed <= names(shown.json())
    assert files.asked == []
    shown = client.get("/api/project-files", params={"path": ROOT}, headers=curator)
    assert names(shown.json()).isdisjoint(closed)
    assert shown.json()["count"] == 6
    assert {member for member, _ in files.asked} == {CURATOR}
    planner = client.get(
        "/api/project-files", params={"path": ROOT}, headers=_signed(PLANNER)
    )
    assert names(planner.json()) & closed == {"wwi_minutes.md"}
    inside = client.get("/api/project-files", params={"path": board}, headers=curator)
    assert inside.status_code == 403
    assert inside.json()["detail"] == f"You cannot list {board}"

    every = client.post(
        "/api/documents/files/count", json={"path": ROOT}, headers=owner
    ).json()["data"]
    mine = client.post(
        "/api/documents/files/count", json={"path": ROOT}, headers=curator
    ).json()["data"]
    assert (every["files"], mine["files"]) == (9, 6)
    assert not any(
        "salaries" in p or "minutes" in p or "board" in p
        for p in mine["matched_sample"] + mine["left_out_sample"]
    )
    for path in (salaries, minutes, f"{board}/wwi_board_pack.md"):
        for refused in (
            client.post(
                "/api/documents/files/count", json={"path": path}, headers=curator
            ),
            client.post(
                "/api/documents/classify", json={"paths": [path]}, headers=curator
            ),
            client.post(
                "/api/documents/entries",
                json={"entries": [{"path": path, "kinds": ["guide"]}]},
                headers=curator,
            ),
        ):
            assert refused.status_code == 403, refused.text
            assert refused.json()["detail"] == f"You cannot read {path}"
    assert model.asked == []
    assert salaries not in files.reads

    proposed = client.post(
        "/api/documents/patterns",
        json={"path": ROOT, "request": "only the Markdown"},
        headers=curator,
    )
    assert proposed.status_code == 200, proposed.text
    ((_, _, sent),) = model.asked
    assert not any(name in sent for name in closed)

    added = client.post(
        "/api/documents/entries",
        json={"entries": [{"path": ROOT, "kinds": ["guide"], "exclude": ["*.png"]}]},
        headers=curator,
    )
    assert added.status_code == 200, added.text
    (entry,) = yaml.safe_load((system / "ontology.yaml").read_text())["documents"]
    assert (entry["exclude"], entry["added_by"]) == (["*.png"], CURATOR)
    again = client.post(
        "/api/documents/entries",
        json={"entries": [{"path": ROOT, "kinds": ["guide"]}]},
        headers=owner,
    )
    assert again.status_code == 200, again.text
    (entry,) = yaml.safe_load((system / "ontology.yaml").read_text())["documents"]
    assert "added_by" not in entry


def test_a_member_is_refused_what_hopsworks_cannot_say_they_may_read(
    client, files: Files, monkeypatch
) -> None:
    """Nothing is judged from what the owner may read when Hopsworks does
    not answer: the curator is refused 403, the owner is not asked about."""
    files.down = True
    curator = _signed(CURATOR)
    for refused in (
        client.get("/api/project-files", params={"path": ROOT}, headers=curator),
        client.get("/api/project-files", params={"path": "Resources"}, headers=curator),
        client.post("/api/documents/files/count", json={"path": ROOT}, headers=curator),
        client.post(
            "/api/documents/patterns",
            json={"path": ROOT, "request": "only the Markdown"},
            headers=curator,
        ),
    ):
        assert refused.status_code == 403, refused.text
        assert (
            "Hopsworks could not say whether you may read" in refused.json()["detail"]
        )
    owner = client.get(
        "/api/project-files", params={"path": ROOT}, headers=_signed(OWNER)
    )
    assert owner.status_code == 200, owner.text


def test_a_count_follows_recursion_patterns_and_the_cap(client, monkeypatch) -> None:
    owner = _signed(OWNER)
    every = client.post(
        "/api/documents/files/count",
        json={"path": ROOT, "exclude": ["*draft*"]},
        headers=owner,
    ).json()["data"]
    assert (every["files"], every["matched"], every["readable"]) == (6, 5, 4)
    assert every["by_extension"] == {"pdf": 1, "md": 1, "docx": 1, "txt": 1}
    assert every["passages_estimate"] >= 4
    assert "drafts/wwi_order_guide_draft.md" in every["left_out_sample"]

    flat = client.post(
        "/api/documents/files/count",
        json={"path": ROOT, "recursive": False, "include": ["*.pdf"]},
        headers=owner,
    ).json()["data"]
    assert (flat["files"], flat["matched_sample"]) == (4, ["wwi_glossary.pdf"])

    monkeypatch.setattr(files_router, "MAX_FILES", 2)
    cut = client.post(
        "/api/documents/files/count", json={"path": ROOT}, headers=owner
    ).json()["data"]
    assert (cut["files"], cut["truncated"]) == (2, True)

    home = client.post(
        "/api/documents/files/count", json={"path": "Users/meb10000"}, headers=owner
    )
    assert home.status_code == 403
    assert "holds the system's own directory" in home.json()["detail"]


def test_classify_sends_the_text_or_the_names_and_keeps_what_was_asked(
    client, monkeypatch
) -> None:
    model = Model(
        FileKinds={
            "files": [
                {
                    "path": f"{ROOT}/wwi_glossary.pdf",
                    "kind": "glossary",
                    "reason": "Terms",
                },
                {"path": f"{ROOT}/wwi_handbook.md", "kind": "both", "reason": "Both"},
                {"path": f"{ROOT}/wwi_handbook.md", "kind": "other", "reason": "Again"},
                {"path": "Resources/never_asked.md", "kind": "guide", "reason": "No"},
            ]
        }
    )
    monkeypatch.setattr(files_router, "_ask", model)
    paths = [f"{ROOT}/wwi_glossary.pdf", f"{ROOT}/wwi_handbook.md"]
    answered = client.post(
        "/api/documents/classify", json={"paths": paths}, headers=_signed(OWNER)
    )
    assert answered.status_code == 200, answered.text
    assert answered.json()["data"] == [
        {"path": paths[0], "kinds": ["glossary"], "reason": "Terms", "read": True},
        {
            "path": paths[1],
            "kinds": ["glossary", "guide"],
            "reason": "Both",
            "read": True,
        },
    ]
    ((_, _, sent),) = model.asked
    assert "Backorder" in sent
    assert "Text:" in sent.split(f"File: {paths[1]}")[1]

    model.asked.clear()
    names = client.post(
        "/api/documents/classify",
        json={"paths": paths, "read_text": False},
        headers=_signed(OWNER),
    )
    assert names.status_code == 200
    assert [found["read"] for found in names.json()["data"]] == [False, False]
    ((_, _, sent),) = model.asked
    assert "Text:" not in sent and sent.count("(name only)") == 2

    model.answers.clear()
    silent = client.post(
        "/api/documents/classify", json={"paths": paths}, headers=_signed(OWNER)
    )
    assert silent.status_code == 409
    guarded = client.post(
        "/api/documents/classify",
        json={"paths": ["Users/colleague/private/notes.md"]},
        headers=_signed(OWNER),
    )
    assert guarded.status_code == 403
    assert len(model.asked) == 2


def test_patterns_are_made_of_words_and_names_and_counted(client, monkeypatch) -> None:
    model = Model(
        Patterns={
            "include": ["*.pdf", " *.md", "*.pdf"],
            "exclude": ["*draft*"],
            "explanation": "PDF and Markdown files, without drafts",
        }
    )
    monkeypatch.setattr(files_router, "_ask", model)
    found = client.post(
        "/api/documents/patterns",
        json={"path": ROOT, "request": "only the PDFs and Markdown, not drafts"},
        headers=_signed(OWNER),
    )
    assert found.status_code == 200, found.text
    data = found.json()["data"]
    assert (data["include"], data["exclude"]) == (["*.pdf", "*.md"], ["*draft*"])
    assert data["count"]["matched_sample"] == ["wwi_glossary.pdf", "wwi_handbook.md"]
    ((_, _, sent),) = model.asked
    assert "drafts/wwi_order_guide_draft.md" in sent
    assert "Backorder" not in sent


@pytest.mark.parametrize(
    ("include", "exclude", "problem"),
    [
        (["../*"], [], "leaves the directory"),
        (["*.pdf", "/etc/*"], [], "is absolute"),
        (["*.pdf"], [" "], "A pattern is empty"),
        (["*.pdf"], ["drafts/\x01*"], "control character"),
        ([f"{n}.pdf" for n in range(21)], [], "more than 20 patterns"),
        ([" ../*"], [], "leaves the directory"),
        (["*.pdf"], [" /wwi_*"], "is absolute"),
    ],
)
def test_a_proposal_with_a_pattern_an_entry_cannot_take_is_refused_whole(
    client, monkeypatch, include: list[str], exclude: list[str], problem: str
) -> None:
    """Dropping the sole include pattern would read every file of the
    directory, dropping an exclude pattern the files it left out."""
    model = Model(
        Patterns={"include": include, "exclude": exclude, "explanation": "Some"}
    )
    monkeypatch.setattr(files_router, "_ask", model)
    refused = client.post(
        "/api/documents/patterns",
        json={"path": ROOT, "request": "only the notices"},
        headers=_signed(OWNER),
    )
    assert refused.status_code == 409, refused.text
    assert problem in refused.json()["detail"]
    assert "Try other words" in refused.json()["detail"]


@pytest.mark.parametrize(
    ("include", "exclude", "problem"),
    [
        (["../*"], [], "leaves the directory"),
        ([], ["/wwi_*"], "is absolute"),
        ([""], [], "A pattern is empty"),
        (["*.pdf", ""], [], "A pattern is empty"),
        (["x" * 201], [], "longer than 200 characters"),
        ([], ["a\tb"], "control character"),
        (["*.pdf\n"], [], "A pattern starts or ends with a space."),
        ([" *.pdf"], [], "A pattern starts or ends with a space."),
        (["*.pdf "], [], "A pattern starts or ends with a space."),
        (["\t*.pdf"], [], "A pattern starts or ends with a space."),
        ([], ["drafts/*\t"], "A pattern starts or ends with a space."),
        ([], ["\u00a0drafts/*"], "A pattern starts or ends with a space."),
        (["*.pdf\u00a0"], [], "A pattern starts or ends with a space."),
        (["\u00a0"], [], "A pattern is empty"),
    ],
)
def test_a_pattern_an_entry_cannot_take_is_refused_by_every_route(
    client, system: Path, monkeypatch, include, exclude, problem
) -> None:
    job_api(monkeypatch, ingest_job())
    before = (system / "ontology.yaml").read_text()
    selection = {"path": ROOT, "include": include, "exclude": exclude}
    counted = client.post(
        "/api/documents/files/count", json=selection, headers=_signed(OWNER)
    )
    assert counted.status_code == 422, counted.text
    assert problem in counted.json()["detail"]
    added = client.post(
        "/api/documents/entries",
        json={"entries": [{**selection, "kinds": ["guide"]}], "run": False},
        headers=_signed(OWNER),
    )
    assert added.status_code == 422, added.text
    assert problem in added.json()["detail"]
    assert ROOT in added.json()["detail"]
    assert (system / "ontology.yaml").read_text() == before
    longest = client.post(
        "/api/documents/files/count",
        json={"path": ROOT, "include": ["*" + "x" * 199]},
        headers=_signed(OWNER),
    )
    assert longest.status_code == 200, longest.text


def test_a_pattern_is_matched_and_written_as_it_was_given(
    client, files: Files, system: Path, monkeypatch
) -> None:
    """A space inside a pattern is part of it, as the factory form keeps
    it."""
    job_api(monkeypatch, ingest_job())
    files.put(f"{ROOT}/wwi order guide.md", b"# Orders\n", WHEN)
    owner = _signed(OWNER)
    spaced = client.post(
        "/api/documents/files/count",
        json={"path": ROOT, "include": ["wwi order*"]},
        headers=owner,
    ).json()["data"]
    plain = client.post(
        "/api/documents/files/count",
        json={"path": ROOT, "include": ["wwi_order*"]},
        headers=owner,
    ).json()["data"]
    assert spaced["matched_sample"] == ["wwi order guide.md"]
    assert plain["matched_sample"] == ["wwi_order_guide.docx"]

    added = client.post(
        "/api/documents/entries",
        json={
            "entries": [
                {"path": ROOT, "kinds": ["guide"], "include": ["wwi order*"]},
            ],
            "run": False,
        },
        headers=owner,
    )
    assert added.status_code == 200, added.text
    written = yaml.safe_load((system / "ontology.yaml").read_text())
    (entry,) = [e for e in written["documents"] if e["path"] == ROOT]
    assert entry["include"] == ["wwi order*"]


def test_entries_are_written_and_the_documents_job_made_and_started(
    client, system: Path, monkeypatch
) -> None:
    api = job_api(monkeypatch, ingest_job())
    added = client.post(
        "/api/documents/entries",
        json={
            "entries": [
                {"path": f"{ROOT}/notices", "kinds": ["other"]},
                {
                    "path": ROOT,
                    "kinds": ["glossary", "guide"],
                    "recursive": False,
                    "exclude": ["*draft*"],
                },
            ]
        },
        headers=_signed(OWNER),
    )
    assert added.status_code == 200, added.text
    body = added.json()
    assert [
        (e["path"], e["kinds"], e["recursive"], e["exclude"]) for e in body["data"]
    ] == [
        (f"{ROOT}/notices", ["other"], True, []),
        (ROOT, ["glossary", "guide"], False, ["*draft*"]),
    ]
    stored = yaml.safe_load((system / "ontology.yaml").read_text())
    assert [e["path"] for e in stored["documents"]] == [f"{ROOT}/notices", ROOT]
    assert stored["documents"][1]["recursive"] is False
    assert stored["jobs"]["documents"] == "sales-ontology-documents"
    job = body["job"]
    assert (job["name"], job["created"], job["started"]) == (
        "sales-ontology-documents",
        True,
        True,
    )
    assert job["schedule"] == "0 30 2 * * ?"
    assert len(api.jobs["sales-ontology-documents"].executions) == 1

    for entries, status in [
        ([{"path": ROOT, "kinds": ["other", "guide"]}], 422),
        ([{"path": "Users/colleague/private", "kinds": ["guide"]}], 403),
    ]:
        refused = client.post(
            "/api/documents/entries", json={"entries": entries}, headers=_signed(OWNER)
        )
        assert refused.status_code == status, refused.text
    scientist = client.post(
        "/api/documents/entries",
        json={"entries": [{"path": ROOT, "kinds": ["guide"]}]},
        headers=_signed(SCIENTIST),
    )
    assert scientist.status_code == 403
    assert yaml.safe_load((system / "ontology.yaml").read_text()) == stored


def test_an_entry_meeting_another_edit_is_refused_and_one_is_removed(
    client, system: Path, monkeypatch
) -> None:
    job_api(monkeypatch, ingest_job())
    path = system / "ontology.yaml"
    before = path.read_text()
    reads: list[int] = []

    def changing(found: Path) -> str:
        reads.append(1)
        return before + f"# edit {len(reads)}\n"

    original = ontology_yaml.text
    monkeypatch.setattr(ontology_yaml, "text", changing)
    busy = client.post(
        "/api/documents/entries",
        json={"entries": [{"path": f"{ROOT}/notices", "kinds": ["other"]}]},
        headers=_signed(OWNER),
    )
    assert busy.status_code == 409
    assert path.read_text() == before
    monkeypatch.setattr(ontology_yaml, "text", original)

    gone = client.delete(f"/api/documents/entries?path={ROOT}", headers=_signed(OWNER))
    assert gone.status_code == 200, gone.text
    assert gone.json()["data"] == []
    assert "documents" in yaml.safe_load(path.read_text())
    assert yaml.safe_load(path.read_text())["documents"] == []
    missing = client.delete(
        f"/api/documents/entries?path={ROOT}", headers=_signed(OWNER)
    )
    assert missing.status_code == 404


def test_an_entry_added_or_removed_at_a_path_is_classified_anew(
    client, system: Path, monkeypatch
) -> None:
    from auto_ontology.dal import entry_kinds
    from auto_ontology.documents.model import EntryKinds

    job_api(monkeypatch, ingest_job(), _documents_job())
    notices, glossary = f"{ROOT}/notices", f"{ROOT}/wwi_glossary.pdf"
    for path in (notices, glossary):
        entry_kinds.record(
            path, EntryKinds(("other",), "1 of 1 of its files read as other")
        )
    try:
        added = client.post(
            "/api/documents/entries",
            json={"entries": [{"path": notices, "kinds": ["guide"]}], "run": False},
            headers=_signed(OWNER),
        )
        assert added.status_code == 200, added.text
        assert set(entry_kinds.classified()) == {glossary}

        entry_kinds.record(
            notices, EntryKinds(("guide",), "1 of 1 of its files read as guide")
        )
        gone = client.delete(
            f"/api/documents/entries?path={notices}", headers=_signed(OWNER)
        )
        assert gone.status_code == 200, gone.text
        assert set(entry_kinds.classified()) == {glossary}
    finally:
        entry_kinds.forget([notices, glossary])


def test_every_reader_sees_the_entries_with_what_waits_to_be_indexed(
    client, monkeypatch
) -> None:
    job_api(monkeypatch, ingest_job(), _documents_job())
    glossary = f"{ROOT}/wwi_glossary.pdf"
    handbook = f"{ROOT}/wwi_handbook.md"
    size = len((FIXTURES / "wwi_handbook.md").read_bytes())
    rows = {
        document_id(glossary): _row(
            glossary, len((FIXTURES / "wwi_glossary.pdf").read_bytes())
        ),
        document_id(handbook): _row(handbook, size - 1),
    }
    monkeypatch.setattr(files_router, "_rows", lambda: rows)
    listed = client.get("/api/documents/entries", headers=_signed(OBSERVER))
    assert listed.status_code == 200, listed.text
    (entry,) = listed.json()["data"]
    assert (entry["path"], entry["kinds"], entry["files"], entry["truncated"]) == (
        ROOT,
        ["glossary", "guide"],
        6,
        False,
    )
    assert entry["document_ids"] == sorted(rows)
    assert {(a["path"], a["change"]) for a in entry["available"]} == {
        (handbook, "changed"),
        (f"{ROOT}/wwi_order_guide.docx", "new"),
        (f"{ROOT}/drafts/wwi_order_guide_draft.md", "new"),
        (f"{ROOT}/notices/wwi_notice.txt", "new"),
    }
    job = listed.json()["job"]
    assert (job["name"], job["exists"], job["schedule"], job["running"]) == (
        "sales-ontology-documents",
        True,
        "0 30 2 * * ?",
        False,
    )
    assert job["next_run"].startswith(NEXT_RUN.date().isoformat())

    run = client.post("/api/documents/run", headers=_signed(OWNER))
    assert run.status_code == 200, run.text
    assert (run.json()["job"]["created"], run.json()["job"]["started"]) == (False, True)
    running = client.get("/api/documents/entries", headers=_signed(OBSERVER))
    assert running.json()["job"]["running"] is True
    assert (
        client.post("/api/documents/run", headers=_signed(OBSERVER)).status_code == 403
    )


def test_an_auto_entry_says_what_the_app_made_of_it(client, monkeypatch) -> None:
    import copy

    from auto_ontology.dal import entry_kinds
    from auto_ontology.documents.model import EntryKinds
    from auto_ontology.hopsworks.config import parse
    from auto_ontology.hopsworks.tests.test_config import DOCUMENT

    job_api(monkeypatch, ingest_job(), _documents_job())
    glossary, notices, drafts, colleague = (
        f"{ROOT}/wwi_glossary.pdf",
        f"{ROOT}/notices",
        f"{ROOT}/drafts",
        "Users/colleague/private",
    )
    configured = copy.deepcopy(DOCUMENT)
    configured["documents"] = [
        {"path": path, "kinds": ["auto"]}
        for path in (glossary, notices, drafts, colleague)
    ]
    monkeypatch.setattr(files_router, "_config", lambda: parse(configured))
    monkeypatch.setattr(
        entry_kinds,
        "classified",
        lambda: {
            glossary: EntryKinds(("glossary",), "Defines Backorder and Buying group"),
            notices: EntryKinds(None, "the fast model did not answer"),
            drafts: EntryKinds(("guide",), "2 of 2 of its files read as guide"),
            colleague: EntryKinds(("guide",), "Notes on the colleague's orders"),
        },
    )

    def entries(member: str) -> dict[str, dict]:
        listed = client.get("/api/documents/entries", headers=_signed(member))
        assert listed.status_code == 200, listed.text
        return {entry["path"]: entry for entry in listed.json()["data"]}

    found = entries(OBSERVER)
    assert [
        (found[path]["kinds"], found[path]["app_classification"]["state"])
        for path in (glossary, notices, drafts)
    ] == [
        (["glossary"], "classified"),
        (["other"], "unclassified"),
        (["guide"], "classified"),
    ]
    # The model's own reason for a file may quote it; an Observer may not
    # read the passages.
    assert [
        found[path]["app_classification"]["reason"]
        for path in (glossary, notices, drafts)
    ] == [None, "the fast model did not answer", "2 of 2 of its files read as guide"]
    assert (found[colleague]["kinds"], found[colleague]["app_classification"]) == (
        ["auto"],
        None,
    )
    assert found[colleague]["error"]

    for member in (OWNER, SCIENTIST):
        shown = entries(member)
        assert (
            shown[glossary]["app_classification"]["reason"]
            == "Defines Backorder and Buying group"
        )
        assert shown[colleague]["app_classification"] is None


def test_an_entry_says_whether_its_path_is_a_directory(
    client, system: Path, monkeypatch
) -> None:
    """As its listing found it, a file whatever its recursion; a path that
    holds nothing as its name says."""
    from auto_ontology.hopsworks import config

    job_api(monkeypatch, ingest_job(), _documents_job())
    document = yaml.safe_load((system / "ontology.yaml").read_text())
    document["documents"] += [
        {"path": f"{ROOT}/wwi_glossary.pdf", "kinds": ["glossary"]},
        {"path": f"{ROOT}/notices", "kinds": ["other"], "recursive": False},
        {"path": "Resources/wwi_returns_notice.pdf", "kinds": ["other"]},
        {"path": "Resources/wwi_archive", "kinds": ["other"]},
    ]
    (system / "ontology.yaml").write_text(yaml.safe_dump(document, sort_keys=False))
    monkeypatch.setattr(config, "_current", None)

    listed = client.get("/api/documents/entries", headers=_signed(OBSERVER))

    assert listed.status_code == 200, listed.text
    assert {
        entry["path"]: (entry["directory"], entry["recursive"], entry["files"])
        for entry in listed.json()["data"]
    } == {
        ROOT: (True, True, 6),
        f"{ROOT}/wwi_glossary.pdf": (False, True, 1),
        f"{ROOT}/notices": (True, False, 1),
        "Resources/wwi_returns_notice.pdf": (False, True, 0),
        "Resources/wwi_archive": (True, True, 0),
    }


def test_a_file_listed_in_milliseconds_waits_only_when_its_second_changed(
    client, files: Files, monkeypatch
) -> None:
    """The documents row keeps the modification time to the second, with or
    without a zone, while the dataset API lists it in milliseconds."""
    job_api(monkeypatch, ingest_job(), _documents_job())
    listed = datetime(2026, 12, 2, 14, 5, 30, 112000, tzinfo=UTC)
    kept = {
        f"{ROOT}/wwi_glossary.pdf": datetime(2026, 12, 2, 14, 5, 30, tzinfo=UTC),
        f"{ROOT}/wwi_handbook.md": datetime(2026, 12, 2, 14, 5, 30),
        f"{ROOT}/wwi_order_guide.docx": datetime(2026, 12, 2, 14, 5, 29),
    }
    rows = {}
    for path, modified in kept.items():
        data = files.files[path][0]
        files.put(path, data, listed)
        rows[document_id(path)] = _row(path, len(data), modified)
    monkeypatch.setattr(files_router, "_rows", lambda: rows)
    listing = client.get("/api/documents/entries", headers=_signed(OBSERVER))
    assert listing.status_code == 200, listing.text
    (entry,) = listing.json()["data"]
    assert {(a["path"], a["change"]) for a in entry["available"]} == {
        (f"{ROOT}/wwi_order_guide.docx", "changed"),
        (f"{ROOT}/drafts/wwi_order_guide_draft.md", "new"),
        (f"{ROOT}/notices/wwi_notice.txt", "new"),
    }


def _documents_job(**settings: Any) -> Any:
    """The documents job the app makes of the ingest job, scheduled, with
    ``settings`` changed."""
    from auto_ontology.hopsworks.tests.system_files import FakeJob

    made = ingest_job().config
    job = FakeJob(
        "sales-ontology-documents",
        {
            **made,
            "appPath": made["appPath"].replace("ingest.py", "documents.py"),
            **settings,
        },
    )
    job.schedule("0 30 2 * * ?")
    return job


def test_a_job_under_the_documents_jobs_name_that_is_not_the_systems_is_never_run(
    client, system: Path, monkeypatch
) -> None:
    foreign = _documents_job(appPath="/Projects/sales/Resources/wwi/report.py")
    api = job_api(monkeypatch, ingest_job(), foreign)
    before = (system / "ontology.yaml").read_text()
    owner = _signed(OWNER)

    run = client.post("/api/documents/run", headers=owner)
    assert run.status_code == 409, run.text
    assert "/Projects/sales/Resources/wwi/report.py" in run.json()["detail"]
    added = client.post(
        "/api/documents/entries",
        json={"entries": [{"path": f"{ROOT}/notices", "kinds": ["other"]}]},
        headers=owner,
    )
    assert added.status_code == 409, added.text
    listed = client.get("/api/documents/entries", headers=owner)
    assert listed.status_code == 200, listed.text
    job = listed.json()["job"]
    assert "not this system's documents job" in job["error"]
    assert (job["schedule"], job["next_run"]) == (None, None)
    assert foreign.executions == []
    assert api.created == []
    assert (system / "ontology.yaml").read_text() == before

    other_config = _documents_job(
        defaultArgs="--config Users/colleague/other-ontology/ontology.yaml"
    )
    job_api(monkeypatch, ingest_job(), other_config)
    assert client.post("/api/documents/run", headers=owner).status_code == 409
    assert other_config.executions == []

    # The launcher takes the last of two, a check of the first would pass.
    mine = ingest_job().config["defaultArgs"]
    other = "Users/colleague/other-ontology/ontology.yaml"
    recorded = (system / "system.yaml").read_text()
    for args in (
        f"{mine} --config {other}",
        f"{mine} --config={other}",
        f"{mine} {mine}",
        "--config",
    ):
        twice = _documents_job(defaultArgs=args)
        api = job_api(monkeypatch, ingest_job(), twice)
        for answer in (
            client.post("/api/documents/run", headers=owner),
            client.post(
                "/api/documents/entries",
                json={"entries": [{"path": f"{ROOT}/notices", "kinds": ["other"]}]},
                headers=owner,
            ),
        ):
            assert answer.status_code == 409, (args, answer.text)
        assert (twice.executions, twice.job_schedule.cron_expression) == (
            [],
            "0 30 2 * * ?",
        )
        assert api.created == []
        assert (system / "ontology.yaml").read_text() == before
        assert (system / "system.yaml").read_text() == recorded

    ours = _documents_job(
        defaultArgs="--scan-pages 50 --config="
        + (ingest_job().config["defaultArgs"].split()[-1])
    )
    job_api(monkeypatch, ingest_job(), ours)
    started = client.post("/api/documents/run", headers=owner)
    assert started.status_code == 200, started.text
    assert started.json()["job"]["started"] is True
    assert len(ours.executions) == 1
    written = yaml.safe_load((system / "ontology.yaml").read_text())
    assert written["jobs"]["documents"] == "sales-ontology-documents"


def test_the_picker_counts_what_it_shows_when_hidden_items_span_pages(
    client, files: Files, monkeypatch
) -> None:
    for name in ("aaron", "beata", "zoe", "zygmunt"):
        files.put(f"Users/{name}/notes.md", b"# Notes\n", WHEN)
    files.put(f"{SYSTEM}/wwi_documents/wwi_handbook.md", b"# Desk\n", WHEN)
    files.put("Users/meb10000/zz_orders.md", b"# Orders\n", WHEN)
    monkeypatch.setattr(files_router, "PAGE", 2)
    owner = _signed(OWNER)

    for limit in (1, 2, 10):
        users = client.get(
            "/api/project-files",
            params={"path": "Users", "limit": limit},
            headers=owner,
        ).json()
        assert (
            [i["path"] for i in users["data"]],
            users["count"],
            users["has_more"],
        ) == (["Users/meb10000"], 1, False), limit
    later = client.get(
        "/api/project-files", params={"path": "Users", "offset": 1}, headers=owner
    ).json()
    assert (later["data"], later["count"], later["has_more"]) == ([], 1, False)

    # The home lists handbooks, the system directory (hidden) and zz_orders.md.
    first = client.get(
        "/api/project-files",
        params={"path": "Users/meb10000", "limit": 1},
        headers=owner,
    ).json()
    assert (
        [i["path"] for i in first["data"]],
        first["count"],
        first["has_more"],
    ) == (["Users/meb10000/handbooks"], 2, True)
    every = client.get(
        "/api/project-files",
        params={"path": "Users/meb10000", "limit": 2},
        headers=owner,
    ).json()
    assert (
        [i["path"] for i in every["data"]],
        every["count"],
        every["has_more"],
    ) == (["Users/meb10000/handbooks", "Users/meb10000/zz_orders.md"], 2, False)
    second = client.get(
        "/api/project-files",
        params={"path": "Users/meb10000", "offset": 1, "limit": 5},
        headers=owner,
    ).json()
    assert ([i["path"] for i in second["data"]], second["count"]) == (
        ["Users/meb10000/zz_orders.md"],
        2,
    )
    documents = client.get(
        "/api/project-files",
        params={"path": f"{SYSTEM}/wwi_documents"},
        headers=owner,
    ).json()
    assert [i["name"] for i in documents["data"]] == ["wwi_handbook.md"]


def test_the_picker_claims_no_count_past_the_pages_it_read(
    client, files: Files, monkeypatch
) -> None:
    """A wwi directory whose first page holds ordinary files and whose
    second a name the guard hides: the first answer stops reading before
    it sees the hidden one, so it cannot know how many are shown."""
    picker = "Resources/wwi_picker"
    for name in ("a_orders.md", "b_orders.md", "c_orders.md", "zz%-draft.md"):
        files.put(f"{picker}/{name}", b"# Orders\n", WHEN)
    monkeypatch.setattr(files_router, "PAGE", 2)
    owner = _signed(OWNER)

    def page(offset: int, limit: int) -> tuple[list[str], int | None, bool]:
        found = client.get(
            "/api/project-files",
            params={"path": picker, "offset": offset, "limit": limit},
            headers=owner,
        ).json()
        return [i["name"] for i in found["data"]], found["count"], found["has_more"]

    assert page(0, 1) == (["a_orders.md"], None, True)
    assert page(0, 3) == (["a_orders.md", "b_orders.md", "c_orders.md"], 3, False)
    assert page(2, 1) == (["c_orders.md"], 3, False)


def test_the_systems_own_documents_directory_is_an_entry_like_any_other(
    client, files: Files, system: Path, monkeypatch
) -> None:
    """The wwi documents kept in the system directory, so that deleting the
    system deletes them, are listed and indexed; its data is not."""
    job_api(monkeypatch, ingest_job(), _documents_job())
    owned = f"{SYSTEM}/wwi_documents"
    files.put(f"{owned}/wwi_handbook.md", b"# Desk\n", WHEN)
    added = client.post(
        "/api/documents/entries",
        json={"entries": [{"path": owned, "kinds": ["guide"]}], "run": False},
        headers=_signed(OWNER),
    )
    assert added.status_code == 200, added.text
    for refused in (f"{SYSTEM}/chats", SYSTEM):
        answer = client.post(
            "/api/documents/entries",
            json={"entries": [{"path": refused, "kinds": ["guide"]}], "run": False},
            headers=_signed(OWNER),
        )
        assert answer.status_code == 403, answer.text
    listed = client.get("/api/documents/entries", headers=_signed(OBSERVER)).json()
    entry = next(e for e in listed["data"] if e["path"] == owned)
    assert entry["error"] is None
    assert [a["path"] for a in entry["available"]] == [f"{owned}/wwi_handbook.md"]


def test_a_child_the_guard_refuses_is_left_out_of_counts_patterns_and_entries(
    client, files: Files, monkeypatch
) -> None:
    """The picker hides a name with a % and a directory with a :; choosing
    the wwi directory that holds them counts, samples, offers and sends
    the model neither, and a direct choice of the file is refused."""
    job_api(monkeypatch, ingest_job(), _documents_job())
    hidden = f"{ROOT}/50%-complete.md"
    folder = f"{ROOT}/desk:archive"
    files.put(hidden, b"# Desk\n", WHEN)
    files.put(f"{folder}/wwi_orders.md", b"# Orders\n", WHEN)
    owner = _signed(OWNER)

    def named(paths: list[str]) -> bool:
        return any("50%" in path or "desk:archive" in path for path in paths)

    shown = client.get("/api/project-files", params={"path": ROOT}, headers=owner)
    assert not named([item["path"] for item in shown.json()["data"]])
    counted = client.post(
        "/api/documents/files/count", json={"path": ROOT}, headers=owner
    ).json()["data"]
    assert (counted["files"], counted["readable"]) == (6, 5)
    assert not named(counted["matched_sample"] + counted["left_out_sample"])
    model = Model(
        Patterns={"include": ["*.md"], "exclude": [], "explanation": "Markdown"}
    )
    monkeypatch.setattr(files_router, "_ask", model)
    proposed = client.post(
        "/api/documents/patterns",
        json={"path": ROOT, "request": "only the Markdown"},
        headers=owner,
    ).json()["data"]
    ((_, _, sent),) = model.asked
    assert not named([sent, *proposed["count"]["matched_sample"]])
    (entry,) = client.get("/api/documents/entries", headers=owner).json()["data"]
    assert entry["files"] == 6
    assert not named([available["path"] for available in entry["available"]])

    for path in (hidden, folder):
        direct = client.post(
            "/api/documents/files/count", json={"path": path}, headers=owner
        )
        assert direct.status_code == 403, direct.text


def test_a_stored_document_the_guard_refuses_now_is_not_on_its_entry(
    client, files: Files, system: Path, monkeypatch
) -> None:
    """Indexed before the guard looked below an entry: a wwi file with a %
    in its name under the allowed wwi directory, and another member's notes
    under an entry a hand-written ontology.yaml still names. The first
    entry shows its other documents; the refused one, its error and none."""
    from auto_ontology.hopsworks import config

    job_api(monkeypatch, ingest_job(), _documents_job())
    hidden = f"{ROOT}/50%-complete.md"
    notes = "Users/colleague/private/notes.md"
    glossary = f"{ROOT}/wwi_glossary.pdf"
    files.put(hidden, b"# Desk\n", WHEN)
    rows = {document_id(path): _row(path, 7) for path in (hidden, notes, glossary)}
    monkeypatch.setattr(files_router, "_rows", lambda: rows)
    document = yaml.safe_load((system / "ontology.yaml").read_text())
    document["documents"].append(
        {"path": "Users/colleague/private", "kinds": ["guide"]}
    )
    (system / "ontology.yaml").write_text(yaml.safe_dump(document, sort_keys=False))
    monkeypatch.setattr(config, "_current", None)

    listed = client.get("/api/documents/entries", headers=_signed(OBSERVER))

    assert listed.status_code == 200, listed.text
    allowed, refused = listed.json()["data"]
    assert (allowed["path"], allowed["error"]) == (ROOT, None)
    assert allowed["document_ids"] == [document_id(glossary)]
    assert refused["path"] == "Users/colleague/private"
    assert "in a member's home" in refused["error"]
    assert (refused["document_ids"], refused["available"]) == ([], [])


def _row(path: str, size: int, modified: datetime = WHEN) -> Any:
    return SimpleNamespace(
        document_id=document_id(path),
        path=path,
        size_bytes=size,
        modified_at=modified,
        status="read",
    )


class PassageStore:
    """The document store as a dry run reads it: each document's passages,
    removed by nobody."""

    def __init__(self, passages: dict[str, int]) -> None:
        self.passages = passages
        self.asked: list[tuple[str, bool]] = []

    def delete_document(self, identifier: str, *, dry_run: bool = False) -> int:
        self.asked.append((identifier, dry_run))
        return self.passages.get(identifier, 0)


def _stated(path: str, *terms: str) -> None:
    """``path``'s document in the graph, stating ``terms`` and, of its own,
    a rule about the first."""
    from auto_ontology.dal import documents as graph
    from auto_ontology.documents.items import Citation, Extraction, RuleItem, TermItem
    from auto_ontology.documents.writes import DocumentInfo, build

    if not os.environ.get("MYSQL_USER"):
        pytest.skip("MYSQL_* not set")
    cited = Citation(f"p-{document_id(path)}", f"{terms[0]} is what the desk ships.")
    extraction = Extraction(
        terms=[TermItem(term, f"{term} at the wwi desk.", (), cited) for term in terms],
        rules=[RuleItem(f"{terms[0]} ships before noon.", cited, (terms[0],))],
    )
    info = DocumentInfo(
        document_id(path), path, path.rsplit("/", 1)[-1], ("glossary",), "h"
    )
    graph.write_document(build(info, extraction, graph.snapshot()), 1)


def _remove(client, body: dict, who: str = OWNER) -> Any:
    return client.post("/api/documents/remove", json=body, headers=_signed(who))


def test_documents_are_removed_after_a_dry_run_says_what_leaves(
    client, system: Path, monkeypatch
) -> None:
    """A Data owner removes the wwi glossary, under the directory's entry,
    and the handbook, which has an entry of its own: the dry run counts
    what leaves and changes nothing; the removal leaves both out of every
    entry and starts the documents job; adding the glossary again takes
    its pattern out."""
    from auto_ontology.dal import documents as graph

    api = job_api(monkeypatch, ingest_job(), _documents_job())
    glossary, handbook = f"{ROOT}/wwi_glossary.pdf", f"{ROOT}/wwi_handbook.md"
    added = client.post(
        "/api/documents/entries",
        json={"entries": [{"path": handbook, "kinds": ["guide"]}], "run": False},
        headers=_signed(OWNER),
    )
    assert added.status_code == 200, added.text
    rows = {document_id(p): _row(p, 1) for p in (glossary, handbook)}
    monkeypatch.setattr(files_router, "_rows", lambda: rows)
    store = PassageStore({document_id(glossary): 7, document_id(handbook): 3})
    monkeypatch.setattr(files_router, "_store", lambda: store)
    _stated(glossary, "Backorder", "Pick wave")
    _stated(handbook, "Backorder")
    rule = next(
        i
        for i in graph.list_items(kinds=["BusinessRule"])
        if i["documents"] == [document_id(handbook)]
    )
    graph.certify("BusinessRule", rule["id"], by=OWNER)
    path = system / "ontology.yaml"
    before, stated = path.read_text(), graph.list_items()

    dry = _remove(client, {"paths": [glossary, handbook], "dry_run": True})

    assert dry.status_code == 200, dry.text
    assert (path.read_text(), graph.list_items()) == (before, stated)
    assert len(api.jobs["sales-ontology-documents"].executions) == 0
    counts = dry.json()["data"]["counts"]
    assert counts == {
        "files": 2,
        "passages": 10,
        # The certified rule stays; what it is ABOUT was not decided, and goes.
        "removed": {"Term": 2, "BusinessRule": 1, "ABOUT": 2},
        "statements": 5,
        "certified": 1,
        "shared": 0,
        "kept": 0,
    }
    assert [
        (f["path"], f["leaves"], f["passages"]) for f in dry.json()["data"]["files"]
    ] == [
        (glossary, True, 7),
        (handbook, True, 3),
    ]
    assert all(dry_run for _, dry_run in store.asked)

    removed = _remove(client, {"paths": [glossary, handbook]})

    assert removed.status_code == 200, removed.text
    body = removed.json()
    assert [f["leaves"] for f in body["data"]["files"]] == [True, True]
    assert (body["job"]["started"], body["data"]["counts"]) == (True, None)
    assert len(api.jobs["sales-ontology-documents"].executions) == 1
    stored = yaml.safe_load(path.read_text())["documents"]
    assert stored == [
        {
            "path": ROOT,
            "kinds": ["glossary", "guide"],
            "exclude": ["wwi_glossary.pdf", "wwi_handbook.md"],
            "removed": ["wwi_glossary.pdf", "wwi_handbook.md"],
        }
    ]
    assert graph.list_items() == stated

    again = client.post(
        "/api/documents/entries",
        json={"entries": [{"path": glossary, "kinds": ["glossary"]}], "run": False},
        headers=_signed(OWNER),
    )
    assert again.status_code == 200, again.text
    assert yaml.safe_load(path.read_text())["documents"] == [
        {
            "path": ROOT,
            "kinds": ["glossary", "guide"],
            "exclude": ["wwi_handbook.md"],
            "removed": ["wwi_handbook.md"],
        },
        {"path": glossary, "kinds": ["glossary"]},
    ]


@pytest.mark.parametrize("removed", [False, True])
def test_a_filtered_subdirectory_added_keeps_the_parents_exclusions(
    client, system: Path, monkeypatch, removed: bool
) -> None:
    """The wwi directory's entry leaves the notice out, by a pattern a
    person wrote or one a removal wrote. Adding the notices directory for
    its PDFs alone leaves the notice out of both entries; adding it for its
    text files reads the notice again only when a removal left it out."""
    from auto_ontology.documents.sources import entry_of
    from auto_ontology.hopsworks import config

    job_api(monkeypatch, ingest_job(), _documents_job())
    notices, notice = f"{ROOT}/notices", f"{ROOT}/notices/wwi_notice.txt"
    path = system / "ontology.yaml"
    document = yaml.safe_load(path.read_text())
    (wwi,) = document["documents"]
    parent = {
        **wwi,
        "exclude": ["drafts/*", "notices/wwi_notice.txt"],
        **({"removed": ["notices/wwi_notice.txt"]} if removed else {}),
    }
    document["documents"] = [parent]
    path.write_text(yaml.safe_dump(document, sort_keys=False))
    monkeypatch.setattr(config, "_current", None)

    def add(include: str) -> list[dict[str, Any]]:
        added = client.post(
            "/api/documents/entries",
            json={
                "entries": [
                    {"path": notices, "kinds": ["other"], "include": [include]}
                ],
                "run": False,
            },
            headers=_signed(OWNER),
        )
        assert added.status_code == 200, added.text
        return yaml.safe_load(path.read_text())["documents"]

    pdfs = add("*.pdf")
    assert pdfs[0] == parent
    assert entry_of(notice, config.documents_entries(pdfs)) is None

    texts = add("*.txt")
    assert texts[0] == ({**wwi, "exclude": ["drafts/*"]} if removed else parent)
    assert entry_of(notice, config.documents_entries(texts)).path == notices
    parent_alone = config.documents_entries(texts[:1])
    assert (entry_of(notice, parent_alone) is not None) is removed


def test_a_mixed_batch_answers_each_file(client, system: Path, monkeypatch) -> None:
    job_api(monkeypatch, ingest_job(), _documents_job())
    glossary = f"{ROOT}/wwi_glossary.pdf"
    hidden = "Users/colleague/private/notes.md"
    rows = {document_id(p): _row(p, 1) for p in (glossary, hidden)}
    monkeypatch.setattr(files_router, "_rows", lambda: rows)
    monkeypatch.setattr(files_router, "_store", lambda: PassageStore({}))

    answered = _remove(
        client,
        {
            "ids": [document_id(glossary), "no-such-document"],
            "paths": [hidden],
        },
    )

    assert answered.status_code == 200, answered.text
    files = answered.json()["data"]["files"]
    assert [(f["asked"], f["leaves"]) for f in files] == [
        (document_id(glossary), True),
        ("no-such-document", False),
        (hidden, False),
    ]
    assert files[1]["reason"] == "No document has this id or path"
    assert files[2]["reason"] == GUARD.refusal(hidden)
    stored = yaml.safe_load((system / "ontology.yaml").read_text())["documents"]
    assert stored[0]["exclude"] == ["wwi_glossary.pdf"]


def test_a_removal_says_whether_the_documents_job_started_and_why_not(
    client, system: Path, monkeypatch
) -> None:
    """The removal is written whether the documents job starts or not: the
    answer's job says it started, that a run is under way, or why the job
    could not be started, which gives its start to the next request."""
    from auto_ontology.dal import document_requests

    job = _documents_job()
    job_api(monkeypatch, ingest_job(), job)
    glossary, handbook = f"{ROOT}/wwi_glossary.pdf", f"{ROOT}/wwi_handbook.md"
    rows = {document_id(p): _row(p, 1) for p in (glossary, handbook)}
    monkeypatch.setattr(files_router, "_rows", lambda: rows)

    def refused(args: str | None = None, await_termination: bool = True) -> None:
        raise RuntimeError("the cluster has no room for the execution")

    with monkeypatch.context() as patched:
        patched.setattr(job, "run", refused)
        failed = _remove(client, {"paths": [glossary]}).json()

    assert failed["data"]["files"][0]["leaves"] is True
    assert (failed["job"]["started"], failed["job"]["running"]) == (False, False)
    assert "no room for the execution" in failed["job"]["error"]
    stored = yaml.safe_load((system / "ontology.yaml").read_text())["documents"]
    assert stored[0]["removed"] == ["wwi_glossary.pdf"]

    job.executions.append(SimpleNamespace(state="RUNNING", submission_time="9"))
    document_requests.run_started()
    busy = _remove(client, {"paths": [handbook]}).json()

    assert (busy["job"]["started"], busy["job"]["running"]) == (False, True)
    assert busy["job"]["error"] is None
    assert len(job.executions) == 1


def test_a_removal_after_the_last_run_closed_starts_a_run_while_it_ends(
    client, monkeypatch
) -> None:
    """A run of the documents job closes when nothing was asked for since
    it read ontology.yaml. A removal before that starts no run, the open
    run reading it; one after it, while Hopsworks still reports the
    execution running, starts a run, which nothing else would."""
    from auto_ontology.dal import document_requests

    job = _documents_job()
    job_api(monkeypatch, ingest_job(), job)
    glossary, handbook = f"{ROOT}/wwi_glossary.pdf", f"{ROOT}/wwi_handbook.md"
    rows = {document_id(p): _row(p, 1) for p in (glossary, handbook)}
    monkeypatch.setattr(files_router, "_rows", lambda: rows)
    job.executions.append(SimpleNamespace(state="RUNNING", submission_time="1"))
    answered = document_requests.run_started()

    early = _remove(client, {"paths": [glossary]}).json()
    assert (early["job"]["started"], early["job"]["running"]) == (False, True)
    assert document_requests.run_ended(answered) is True
    assert document_requests.run_ended(document_requests.runs_asked()) is False

    late = _remove(client, {"paths": [handbook]}).json()
    assert (late["job"]["started"], late["job"]["running"]) == (True, True)
    assert len(job.executions) == 2


def test_only_a_data_owner_removes_documents_one_to_two_hundred_at_a_time(
    client, system: Path, monkeypatch
) -> None:
    job_api(monkeypatch, ingest_job(), _documents_job())
    glossary = f"{ROOT}/wwi_glossary.pdf"
    monkeypatch.setattr(
        files_router, "_rows", lambda: {document_id(glossary): _row(glossary, 1)}
    )
    before = (system / "ontology.yaml").read_text()

    for who in (SCIENTIST, OBSERVER):
        for dry_run in (True, False):
            refused = _remove(client, {"paths": [glossary], "dry_run": dry_run}, who)
            assert refused.status_code == 403, refused.text
    assert _remove(client, {}).status_code == 422
    assert (
        _remove(client, {"ids": ["x"] * 101, "paths": ["y"] * 100}).status_code == 422
    )
    assert (system / "ontology.yaml").read_text() == before


def test_a_dry_run_on_the_apps_graph_discards_its_write(
    app_graph, system: Path, monkeypatch
) -> None:
    """The app's graph service: the dry run counts on a write it discards,
    so the generation served stays, and a job's lease refuses it."""
    from auto_ontology.dal import documents as graph
    from auto_ontology.server import graph_binding
    from auto_ontology.store import context, history
    from auto_ontology.store import lease as leases

    monkeypatch.setenv(identity.KEY_ENV, KEY)
    monkeypatch.delenv("ONTOLOGY_DEV_USER", raising=False)
    monkeypatch.setattr(identity.member_roles, "role", lambda _user: "admin")
    monkeypatch.setattr(files_router, "_guard", lambda: GUARD)
    glossary = f"{ROOT}/wwi_glossary.pdf"
    monkeypatch.setattr(
        files_router, "_rows", lambda: {document_id(glossary): _row(glossary, 1)}
    )
    monkeypatch.setattr(files_router, "_store", lambda: PassageStore({}))
    app = FastAPI(
        dependencies=[
            Depends(authz.authorize),
            Depends(graph_binding.bind_graph, scope="function"),
        ]
    )
    app.add_middleware(authz.IdentityMiddleware)
    graph_binding.register_handlers(app)
    graph_binding.install(
        app, app_graph.service, lease_name=app_graph.lease_name, holder="app"
    )
    app.include_router(files_router.router, prefix="/api")
    client = TestClient(app)
    with app_graph.seed():
        _stated(glossary, "Backorder")
    generation = history.head(app_graph.lineage.store).generation

    dry = _remove(client, {"ids": [document_id(glossary)], "dry_run": True})

    assert dry.status_code == 200, dry.text
    assert dry.json()["data"]["counts"]["removed"] == {
        "Term": 1,
        "BusinessRule": 1,
        "ABOUT": 1,
    }
    assert history.head(app_graph.lineage.store).generation == generation
    with context.reading(app_graph.service):
        assert {i["kind"] for i in graph.list_items()} == {
            "Term",
            "BusinessRule",
            "ABOUT",
        }

    with leases.held(app_graph.lease_name, "documents#4@job", poll_seconds=0.05):
        busy = _remove(client, {"ids": [document_id(glossary)], "dry_run": True})
    assert busy.status_code == 423, busy.text


# region Deleting documents' files


def _delete(client, body: dict, who: str = OWNER) -> Any:
    return client.post("/api/documents/delete", json=body, headers=_signed(who))


@pytest.fixture
def no_requests() -> Iterator[None]:
    """RonDB with no document's requests, before the test and after it."""
    if not os.environ.get("MYSQL_USER"):
        pytest.skip("MYSQL_* not set")
    from auto_ontology.dal import schema as s
    from auto_ontology.dal.session import store

    store().query_write(s.document_requests.delete())
    yield
    store().query_write(s.document_requests.delete())


def test_a_files_deletion_is_recorded_for_the_job_after_a_dry_run_says_what_goes(
    client, files: Files, system: Path, monkeypatch, no_requests
) -> None:
    """The owner deletes the wwi glossary, under the directory's entry, and
    the handbook, which has an entry of its own: the dry run counts what
    was asked to go with the files and changes nothing; the deletion
    records what stays of each for the documents job, which it starts,
    takes the handbook's own entry out, and deletes no file itself."""
    from auto_ontology.dal import document_requests
    from auto_ontology.dal import documents as graph

    api = job_api(monkeypatch, ingest_job(), _documents_job())
    glossary, handbook = f"{ROOT}/wwi_glossary.pdf", f"{ROOT}/wwi_handbook.md"
    added = client.post(
        "/api/documents/entries",
        json={"entries": [{"path": handbook, "kinds": ["guide"]}], "run": False},
        headers=_signed(OWNER),
    )
    assert added.status_code == 200, added.text
    rows = {document_id(p): _row(p, 1) for p in (glossary, handbook)}
    monkeypatch.setattr(files_router, "_rows", lambda: rows)
    store = PassageStore({document_id(glossary): 7, document_id(handbook): 3})
    monkeypatch.setattr(files_router, "_store", lambda: store)
    _stated(glossary, "Backorder", "Pick wave")
    _stated(handbook, "Backorder")
    path = system / "ontology.yaml"
    before, stated = path.read_text(), graph.list_items()

    dry = _delete(
        client,
        {
            "paths": [glossary, handbook],
            "extracted": ["passages", "statements"],
            "dry_run": True,
        },
    )

    assert dry.status_code == 200, dry.text
    assert (path.read_text(), graph.list_items()) == (before, stated)
    assert document_requests.requests() == {}
    assert len(api.jobs["sales-ontology-documents"].executions) == 0
    data = dry.json()["data"]
    assert data["counts"] == {
        "files": 2,
        "passages": 10,
        "removed": {"Term": 2, "BusinessRule": 2, "ABOUT": 2},
        "statements": 6,
        "certified": 0,
        "shared": 0,
        "kept": 0,
    }
    assert [
        (f["path"], f["deletes"], f["kept"], f["passages"]) for f in data["files"]
    ] == [
        (glossary, True, [], 7),
        (handbook, True, [], 3),
    ]

    # With nothing asked to go, a dry run counts the files alone and takes no
    # write of the graph.
    kept = _delete(client, {"ids": [document_id(glossary)], "dry_run": True})
    assert kept.status_code == 200, kept.text
    assert kept.json()["data"]["counts"] == {
        "files": 1,
        "passages": 0,
        "removed": {},
        "statements": 0,
        "certified": 0,
        "shared": 0,
        "kept": 0,
    }
    (answer,) = kept.json()["data"]["files"]
    assert (answer["kept"], answer["passages"]) == (["passages", "statements"], None)

    done = _delete(client, {"paths": [glossary, handbook], "extracted": ["passages"]})

    assert done.status_code == 200, done.text
    body = done.json()
    assert [(f["deletes"], f["kept"]) for f in body["data"]["files"]] == [
        (True, ["statements"]),
        (True, ["statements"]),
    ]
    assert (body["data"]["extracted"], body["data"]["counts"]) == (["passages"], None)
    assert body["job"]["started"] is True
    assert len(api.jobs["sales-ontology-documents"].executions) == 1
    asked = document_requests.requests()
    assert set(asked) == {document_id(glossary), document_id(handbook)}
    for request in asked.values():
        assert request["delete_requested_by"] == OWNER
        assert request["delete_keeps"] == ["statements"]
        assert request["file_deleted_at"] is None
        # The file at the path now is the one the job deletes.
        assert request["delete_file_id"] == files.inode(request["path"])
        assert request["delete_held"] is False
    # The handbook's own entry goes; the directory's stays as it is, so a file
    # put at the glossary's path later is read as a new one.
    assert yaml.safe_load(path.read_text())["documents"] == [
        {"path": ROOT, "kinds": ["glossary", "guide"]}
    ]
    # The job deletes the files, not the app.
    assert files.deleted == [] and glossary in files.files
    assert graph.list_items() == stated


def test_a_deletion_answers_each_file_and_records_only_those_that_delete(
    client, system: Path, monkeypatch, no_requests
) -> None:
    from auto_ontology.dal import document_requests

    api = job_api(monkeypatch, ingest_job(), _documents_job())
    glossary = f"{ROOT}/wwi_glossary.pdf"
    private = "Users/colleague/private/notes.md"
    rows = {document_id(p): _row(p, 1) for p in (glossary, private)}
    monkeypatch.setattr(files_router, "_rows", lambda: rows)

    done = _delete(
        client, {"ids": [document_id(private)], "paths": [f"{ROOT}/gone.md", glossary]}
    )

    assert done.status_code == 200, done.text
    by_asked = {f["asked"]: f for f in done.json()["data"]["files"]}
    assert by_asked[document_id(private)]["deletes"] is False
    assert "a member's home" in by_asked[document_id(private)]["reason"]
    assert by_asked[f"{ROOT}/gone.md"]["reason"] == "No document has this id or path"
    assert by_asked[glossary]["deletes"] is True
    assert set(document_requests.requests()) == {document_id(glossary)}
    assert len(api.jobs["sales-ontology-documents"].executions) == 1

    nothing = _delete(client, {"paths": [f"{ROOT}/gone.md"]})
    assert nothing.status_code == 200, nothing.text
    assert nothing.json()["job"] is None
    assert len(api.jobs["sales-ontology-documents"].executions) == 1

    # Removing it from the entries would not take out what the deletion keeps.
    removed = _remove(client, {"paths": [glossary]})
    assert removed.status_code == 200, removed.text
    (answer,) = removed.json()["data"]["files"]
    assert (
        answer["leaves"] is False and "is deleted, or about to be" in answer["reason"]
    )
    assert len(api.jobs["sales-ontology-documents"].executions) == 1


def test_a_deletion_refused_by_the_yaml_update_asks_for_nothing(
    client, system: Path, monkeypatch, no_requests
) -> None:
    from auto_ontology.dal import document_requests
    from auto_ontology.hopsworks import ontology_yaml

    api = job_api(monkeypatch, ingest_job(), _documents_job())
    glossary, handbook = f"{ROOT}/wwi_glossary.pdf", f"{ROOT}/wwi_handbook.md"
    rows = {document_id(p): _row(p, 1) for p in (glossary, handbook)}
    monkeypatch.setattr(files_router, "_rows", lambda: rows)
    first = _delete(client, {"paths": [glossary], "extracted": ["passages"]})
    assert first.status_code == 200, first.text
    started = len(api.jobs["sales-ontology-documents"].executions)

    def kept_changing(change: object) -> None:
        raise ontology_yaml.KeptChanging("three tries")

    monkeypatch.setattr(ontology_yaml, "update", kept_changing)

    refused = _delete(client, {"paths": [glossary, handbook]})

    assert refused.status_code == 409
    # The file asked for now is not deleted by a later run; the one asked
    # for before this call keeps its request.
    asked = document_requests.requests()
    assert document_id(handbook) not in {
        identifier
        for identifier, request in asked.items()
        if request["delete_requested_at"] is not None
    }
    assert asked[document_id(glossary)]["delete_requested_at"] is not None
    assert len(api.jobs["sales-ontology-documents"].executions) == started


def test_a_repeat_deletion_refused_by_the_yaml_update_leaves_the_first_request(
    client, system: Path, monkeypatch, no_requests
) -> None:
    """The glossary's file is asked to be deleted keeping its passages and
    statements; asked again to take both out, the update of ontology.yaml is
    refused: the first request stays as it was, what it keeps included."""
    from auto_ontology.dal import document_requests
    from auto_ontology.hopsworks import ontology_yaml

    job_api(monkeypatch, ingest_job(), _documents_job())
    glossary = f"{ROOT}/wwi_glossary.pdf"
    monkeypatch.setattr(
        files_router, "_rows", lambda: {document_id(glossary): _row(glossary, 1)}
    )
    first = _delete(client, {"paths": [glossary]})
    assert first.status_code == 200, first.text
    before = document_requests.requests()
    assert before[document_id(glossary)]["delete_keeps"] == ["passages", "statements"]

    def kept_changing(change: object) -> None:
        raise ontology_yaml.KeptChanging("three tries")

    monkeypatch.setattr(ontology_yaml, "update", kept_changing)

    refused = _delete(
        client, {"paths": [glossary], "extracted": ["passages", "statements"]}
    )

    assert refused.status_code == 409
    assert document_requests.requests() == before


def test_the_job_reads_no_new_request_while_the_yaml_update_runs(
    client, files: Files, system: Path, monkeypatch, no_requests
) -> None:
    """While ontology.yaml is updated, a read of the requests, as the
    documents job makes one, finds them as they were before the call: no
    request of the handbook, and the glossary's first one with what it
    keeps. Once the update is written, both are there."""
    from auto_ontology.dal import document_requests
    from auto_ontology.hopsworks import ontology_yaml

    job_api(monkeypatch, ingest_job(), _documents_job())
    glossary, handbook = f"{ROOT}/wwi_glossary.pdf", f"{ROOT}/wwi_handbook.md"
    rows = {document_id(p): _row(p, 1) for p in (glossary, handbook)}
    monkeypatch.setattr(files_router, "_rows", lambda: rows)
    first = _delete(client, {"paths": [glossary]})
    assert first.status_code == 200, first.text
    before = document_requests.requests()
    seen: list[dict[str, dict[str, Any]]] = []
    update = ontology_yaml.update

    def reading(change: Any) -> Any:
        seen.append(document_requests.requests())
        return update(change)

    monkeypatch.setattr(ontology_yaml, "update", reading)

    done = _delete(client, {"paths": [glossary, handbook], "extracted": ["statements"]})

    assert done.status_code == 200, done.text
    (during,) = seen
    assert during.get(document_id(handbook), {}).get("delete_requested_at") is None
    assert (
        during[document_id(glossary)]["delete_keeps"]
        == before[document_id(glossary)]["delete_keeps"]
        == ["passages", "statements"]
    )
    # Both held, so a run then keeps them as they are.
    assert during[document_id(handbook)]["delete_held"] is True
    assert during[document_id(glossary)]["delete_held"] is True
    after = document_requests.requests()
    assert after[document_id(glossary)]["delete_keeps"] == ["passages"]
    assert after[document_id(handbook)]["delete_keeps"] == ["passages"]
    assert not after[document_id(handbook)]["delete_held"]
    assert not after[document_id(glossary)]["delete_held"]


def _handbook_with_its_own_entry(client, monkeypatch) -> tuple[str, str]:
    """The handbook, with an entry of its own beside the directory's, and a
    documents row; its path and document id."""
    handbook = f"{ROOT}/wwi_handbook.md"
    added = client.post(
        "/api/documents/entries",
        json={"entries": [{"path": handbook, "kinds": ["guide"]}], "run": False},
        headers=_signed(OWNER),
    )
    assert added.status_code == 200, added.text
    identifier = document_id(handbook)
    monkeypatch.setattr(files_router, "_rows", lambda: {identifier: _row(handbook, 1)})
    return handbook, identifier


def _record_fails_after_the_update(monkeypatch) -> Any:
    """Every write of the requests fails once ontology.yaml was updated;
    returns the write as it was, to set back."""
    from auto_ontology.dal import document_requests
    from auto_ontology.hopsworks import ontology_yaml

    updated: list[bool] = []
    update = ontology_yaml.update

    def updating(change: Any) -> Any:
        written = update(change)
        updated.append(True)
        return written

    write = document_requests.write_transaction

    def failing() -> Any:
        if updated:
            raise ConnectionError("RonDB is not answering")
        return write()

    monkeypatch.setattr(ontology_yaml, "update", updating)
    monkeypatch.setattr(document_requests, "write_transaction", failing)
    return write


def _later(monkeypatch, seconds: float) -> None:
    from datetime import timedelta

    from auto_ontology.dal import document_requests
    from auto_ontology.dal.types import utcnow

    later = utcnow() + timedelta(seconds=seconds)
    monkeypatch.setattr(document_requests, "utcnow", lambda: later)


def test_a_deletion_whose_record_failed_after_the_yaml_update_stays_pending(
    client, files: Files, system: Path, monkeypatch, no_requests
) -> None:
    """The handbook, which has an entry of its own, is asked to be deleted
    keeping everything; ontology.yaml loses the entry, and the write that
    records the request fails. Past the hold time the document is still held,
    so no run takes it out, and the job's reconciliation records the request
    as asked: what it keeps and the file it deletes."""
    from auto_ontology.dal import document_requests

    job_api(monkeypatch, ingest_job(), _documents_job())
    handbook, identifier = _handbook_with_its_own_entry(client, monkeypatch)
    write = _record_fails_after_the_update(monkeypatch)

    with pytest.raises(ConnectionError):
        _delete(client, {"paths": [handbook]})

    monkeypatch.setattr(document_requests, "write_transaction", write)
    entries = yaml.safe_load((system / "ontology.yaml").read_text())["documents"]
    assert [entry["path"] for entry in entries] == [ROOT]
    _later(monkeypatch, document_requests.HOLD_SECONDS + 1)
    found = document_requests.requests()[identifier]
    assert found["delete_held"] is True and found["delete_requested_at"] is None

    done = document_requests.reconcile_deletes(lambda: {ROOT})

    assert list(done.values()) == ["completed"]
    found = document_requests.requests()[identifier]
    assert found["delete_keeps"] == ["passages", "statements"]
    assert found["delete_file_id"] == files.inode(handbook)
    assert (found["delete_requested_by"], found["delete_held"]) == (OWNER, False)


def test_a_deletion_asked_again_completes_the_one_left_pending_first(
    client, files: Files, system: Path, monkeypatch, no_requests
) -> None:
    """The first deletion of the handbook, keeping its statements, took its
    entry out of ontology.yaml and could not be recorded. Asked again past
    the hold time, keeping everything, the route records the first as it
    was asked, and the second keeps only what both keep."""
    from auto_ontology.dal import document_requests

    job_api(monkeypatch, ingest_job(), _documents_job())
    handbook, identifier = _handbook_with_its_own_entry(client, monkeypatch)
    write = _record_fails_after_the_update(monkeypatch)
    with pytest.raises(ConnectionError):
        _delete(client, {"paths": [handbook], "extracted": ["passages"]})
    monkeypatch.setattr(document_requests, "write_transaction", write)
    _later(monkeypatch, document_requests.HOLD_SECONDS + 1)

    again = _delete(client, {"paths": [handbook]})

    assert again.status_code == 200, again.text
    assert again.json()["data"]["files"][0]["kept"] == ["statements"]
    found = document_requests.requests()[identifier]
    assert (found["delete_keeps"], found["delete_held"]) == (["statements"], False)
    assert found["delete_file_id"] == files.inode(handbook)


def test_a_deletion_asked_again_drops_the_one_whose_update_never_happened(
    client, system: Path, monkeypatch, no_requests
) -> None:
    """The first deletion of the handbook, keeping nothing, was refused by
    the update of ontology.yaml, and the app could not drop it. Asked again
    past the hold time, keeping everything, the route drops the first, whose
    entry is still there, and records the second as asked."""
    from auto_ontology.dal import document_requests
    from auto_ontology.hopsworks import ontology_yaml

    job_api(monkeypatch, ingest_job(), _documents_job())
    handbook, identifier = _handbook_with_its_own_entry(client, monkeypatch)
    update, drop = ontology_yaml.update, document_requests.drop_delete

    def kept_changing(change: object) -> None:
        raise ontology_yaml.KeptChanging("three tries")

    def undroppable(hold: str) -> None:
        raise ConnectionError("RonDB is not answering")

    monkeypatch.setattr(ontology_yaml, "update", kept_changing)
    monkeypatch.setattr(document_requests, "drop_delete", undroppable)
    with pytest.raises(ConnectionError):
        _delete(client, {"paths": [handbook], "extracted": ["passages", "statements"]})
    monkeypatch.setattr(ontology_yaml, "update", update)
    monkeypatch.setattr(document_requests, "drop_delete", drop)
    entries = yaml.safe_load((system / "ontology.yaml").read_text())["documents"]
    assert handbook in [entry["path"] for entry in entries]
    _later(monkeypatch, document_requests.HOLD_SECONDS + 1)

    again = _delete(client, {"paths": [handbook]})

    assert again.status_code == 200, again.text
    found = document_requests.requests()[identifier]
    assert found["delete_keeps"] == ["passages", "statements"]


def test_a_deletion_whose_file_cannot_be_read_asks_for_nothing(
    client, system: Path, monkeypatch, no_requests
) -> None:
    """Without the file's id the job could not tell it from one put at the
    path later: 503, and nothing written."""
    from auto_ontology.dal import document_requests

    api = job_api(monkeypatch, ingest_job(), _documents_job())
    glossary = f"{ROOT}/wwi_glossary.pdf"
    monkeypatch.setattr(
        files_router, "_rows", lambda: {document_id(glossary): _row(glossary, 1)}
    )

    class Down:
        def stat(self, path: str) -> None:
            raise ConnectionError("Hopsworks is not answering")

    monkeypatch.setattr(files_router, "_files", Down)
    before = (system / "ontology.yaml").read_text()

    refused = _delete(client, {"paths": [glossary]})

    assert refused.status_code == 503, refused.text
    assert document_requests.requests() == {}
    assert (system / "ontology.yaml").read_text() == before
    assert len(api.jobs["sales-ontology-documents"].executions) == 0


def test_a_document_asked_again_keeps_only_what_both_requests_keep(
    client, system: Path, monkeypatch, no_requests
) -> None:
    """A document whose file is deleted, its row and passages with it, is
    found by its request alone: asked again it loses what the new request
    lets go, and gets back nothing the first did."""
    from auto_ontology.dal import document_requests

    job_api(monkeypatch, ingest_job(), _documents_job())
    glossary = f"{ROOT}/wwi_glossary.pdf"
    identifier = document_id(glossary)
    monkeypatch.setattr(files_router, "_rows", lambda: {identifier: _row(glossary, 1)})
    first = _delete(client, {"paths": [glossary], "extracted": ["passages"]})
    assert first.json()["data"]["files"][0]["kept"] == ["statements"]
    document_requests.files_deleted([identifier])
    monkeypatch.setattr(files_router, "_rows", lambda: {})

    wider = _delete(client, {"ids": [identifier]})

    assert wider.status_code == 200, wider.text
    (answer,) = wider.json()["data"]["files"]
    assert (answer["path"], answer["deletes"], answer["kept"]) == (
        glossary,
        True,
        ["statements"],
    )
    narrower = _delete(client, {"ids": [identifier], "extracted": ["statements"]})
    assert narrower.json()["data"]["files"][0]["kept"] == []
    found = document_requests.requests()[identifier]
    assert found["delete_keeps"] == [] and found["file_deleted_at"] is not None


def test_only_the_systems_owner_deletes_files_one_to_two_hundred_at_a_time(
    client, system: Path, monkeypatch, no_requests
) -> None:
    from auto_ontology.dal import document_requests

    job_api(monkeypatch, ingest_job(), _documents_job())
    glossary = f"{ROOT}/wwi_glossary.pdf"
    rows = {document_id(glossary): _row(glossary, 1)}
    monkeypatch.setattr(files_router, "_rows", lambda: rows)

    # Another Data owner may remove documents, and may not delete their files.
    other = _delete(client, {"paths": [glossary], "dry_run": True}, CURATOR)
    assert other.status_code == 403, other.text
    assert f"Only {OWNER} deletes files through the app" in other.json()["detail"]
    for who in (SCIENTIST, OBSERVER):
        assert _delete(client, {"paths": [glossary]}, who).status_code == 403
    assert document_requests.requests() == {}

    for body in (
        {},
        {"paths": []},
        {"paths": [glossary], "extracted": ["everything"]},
        {"paths": [glossary], "keep": ["statements"]},
        {"ids": ["a" * 32] * 150, "paths": [glossary] * 51},
    ):
        assert _delete(client, body).status_code == 422, body


def test_a_dry_run_that_cannot_count_the_passages_answers_503(
    client, system: Path, monkeypatch, no_requests
) -> None:
    """The documents feature groups cannot be read, and the glossary is
    found by what it stated in the graph: a dry run that counts passages
    answers 503, never a count of none; one that counts none is answered."""
    glossary = f"{ROOT}/wwi_glossary.pdf"
    _stated(glossary, "Backorder")
    asked = {"paths": [glossary], "extracted": ["passages"], "dry_run": True}

    class Unreadable(PassageStore):
        def delete_document(self, identifier: str, *, dry_run: bool = False) -> int:
            raise ConnectionError("the passages feature group cannot be read")

    rows = {document_id(glossary): _row(glossary, 1)}
    for found, store in ((None, None), (rows, None), (rows, Unreadable({}))):
        monkeypatch.setattr(files_router, "_rows", lambda found=found: found)
        monkeypatch.setattr(files_router, "_store", lambda store=store: store)
        for refused in (
            _delete(client, asked),
            _remove(client, {"paths": [glossary], "dry_run": True}),
        ):
            assert refused.status_code == 503, refused.text
            assert "cannot be counted right now" in refused.json()["detail"]

    kept = _delete(client, {"paths": [glossary], "dry_run": True})
    assert kept.status_code == 200, kept.text
    assert kept.json()["data"]["counts"]["passages"] == 0


# endregion
