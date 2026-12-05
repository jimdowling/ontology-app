# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""Adding documents from the app, through the app's identity check and route
permissions: the project's files behind the path guard, the counts, the fast
model's kinds and patterns, and ontology.yaml's entries with the documents
job, over the wwi order desk's documents."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from auto_ontology.documents.model import document_id
from auto_ontology.documents.tests.fakes import Files, dataset_files
from auto_ontology.hopsworks import current_files, identity, ontology_yaml
from auto_ontology.hopsworks.tests.system_files import (
    NEXT_RUN,
    ingest_job,
    job_api,
    system_directory,
)
from auto_ontology.server import authz
from auto_ontology.server.document_files import router as files_router
from auto_ontology.server.document_files.guard import Guard, PathRefused, configured
from auto_ontology.server.entities.tests.test_router import KEY, _signed

OWNER, SCIENTIST, OBSERVER = "meb10000", "scientist", "observer"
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
    roles = {OWNER: "admin", SCIENTIST: "editor", OBSERVER: "reader"}
    monkeypatch.setattr(identity.member_roles, "role", roles.get)
    monkeypatch.setattr(files_router, "_guard", lambda: GUARD)
    monkeypatch.setattr(files_router, "_rows", lambda: {})
    app = FastAPI(dependencies=[Depends(authz.authorize)])
    app.add_middleware(authz.IdentityMiddleware)
    app.include_router(files_router.router, prefix="/api")
    return TestClient(app)


def test_the_guard_keeps_other_homes_and_the_system_directory_out() -> None:
    assert GUARD.readable("/Resources/wwi_documents/") == ROOT
    assert GUARD.readable("Users/meb10000/handbooks/desk.md")
    assert GUARD.entry("Users/meb10000", recursive=False) == "Users/meb10000"
    for refused, match in [
        ("Users/colleague/private", "a member's home"),
        (f"{SYSTEM}/relate/graph", "system's own directory"),
        (SYSTEM, "system's own directory"),
        ("Resources/../Users/colleague", "not a path in the project"),
        ("hdfs://nn/Projects/p/Resources", "not a path in the project"),
    ]:
        with pytest.raises(PathRefused, match=match):
            GUARD.readable(refused)
    with pytest.raises(PathRefused, match="holds the system's own directory"):
        GUARD.entry("Users/meb10000")
    with pytest.raises(PathRefused, match="every member's home"):
        GUARD.entry("Users", recursive=False)
    assert GUARD.browsable("") == ""
    assert GUARD.listed("Users", "Users/meb10000")
    assert not GUARD.listed("Users", "Users/colleague")
    assert not GUARD.listed("Users/meb10000", SYSTEM)
    with pytest.raises(PathRefused, match="a member's home"):
        Guard(None, None).readable("Users/meb10000/handbooks")


def test_the_configured_guard_opens_only_the_home_of_the_member_the_app_runs_as(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    system_directory(tmp_path / "Users" / OWNER, monkeypatch)
    monkeypatch.setattr(current_files, "HOPSFS_MOUNT", tmp_path)
    monkeypatch.setenv(identity.HOME_ENV, f"/hopsfs/Users/{OWNER}")
    guard = configured()
    assert (guard.system, guard.owner) == (SYSTEM, OWNER)
    assert guard.readable("Users/meb10000/handbooks") == "Users/meb10000/handbooks"
    with pytest.raises(PathRefused, match="a member's home"):
        guard.readable("Users/colleague/private")
    with pytest.raises(PathRefused, match="system's own directory"):
        guard.readable(f"{SYSTEM}/chats")

    monkeypatch.delenv(identity.HOME_ENV)
    with pytest.raises(PathRefused, match="a member's home"):
        configured().readable("Users/meb10000/handbooks")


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
        {"path": paths[0], "kinds": ["glossary"], "reason": "Terms"},
        {"path": paths[1], "kinds": ["glossary", "guide"], "reason": "Both"},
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
            "include": ["*.pdf", "*.md", "/etc/*", "../*", "*.pdf"],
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
    assert (job["name"], job["exists"], job["schedule"]) == (
        "sales-ontology-documents",
        True,
        "0 30 2 * * ?",
    )
    assert job["next_run"].startswith(NEXT_RUN.date().isoformat())

    run = client.post("/api/documents/run", headers=_signed(OWNER))
    assert run.status_code == 200, run.text
    assert (run.json()["job"]["created"], run.json()["job"]["started"]) == (False, True)
    assert (
        client.post("/api/documents/run", headers=_signed(OBSERVER)).status_code == 403
    )


def _documents_job() -> Any:
    from auto_ontology.hopsworks.tests.system_files import FakeJob

    job = FakeJob("sales-ontology-documents", {"appPath": "jobs/documents.py"})
    job.schedule("0 30 2 * * ?")
    return job


def _row(path: str, size: int) -> Any:
    return SimpleNamespace(
        document_id=document_id(path),
        path=path,
        size_bytes=size,
        modified_at=WHEN,
        status="read",
    )
