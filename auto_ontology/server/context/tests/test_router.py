# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The context file routes through the app's identity check, route
permissions and graph binding, and a project copy that holds the files."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import relate
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from auto_ontology.agent import link
from auto_ontology.dal import context as context_dal
from auto_ontology.hopsworks import identity
from auto_ontology.server import authz, graph_binding
from auto_ontology.server.agent_chat import service as agent_chat
from auto_ontology.server.context import router as context_routes
from auto_ontology.server.entities.tests.test_router import KEY, _signed
from auto_ontology.store import context, cypher, history, outline, project_copy
from auto_ontology.store.allowlist import ALLOWLIST
from auto_ontology.store.graph_schema import GRAPH_MODEL
from auto_ontology.store.testing import AppGraph

AGENT_KEY = "ab" * 32
OWNER, EDITOR, READER = "anna", "sara", "olle"
SKILL = (
    "---\nname: month-end\ndescription: Questions about the month-end close.\n"
    "---\nUse the fiscal calendar.\n"
)


@pytest.fixture
def client(app_graph: AppGraph, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv(identity.KEY_ENV, KEY)
    monkeypatch.delenv("ONTOLOGY_DEV_USER", raising=False)
    roles = {OWNER: "admin", EDITOR: "editor", READER: "reader"}
    monkeypatch.setattr(identity.member_roles, "role", roles.get)
    monkeypatch.setattr(agent_chat, "key", lambda: AGENT_KEY)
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
    app.include_router(context_routes.router, prefix="/api")
    return TestClient(app)


def _write(
    client: TestClient, who: str, path: str, body: str, agent: bool = False
) -> Any:
    headers = link.sign(who, AGENT_KEY) if agent else _signed(who)
    return client.post(
        "/api/context/file", json={"path": path, "body": body}, headers=headers
    )


def test_a_file_written_is_listed_read_and_deleted(client: TestClient) -> None:
    written = _write(client, EDITOR, "skills/month-end/SKILL.md", SKILL)
    assert written.status_code == 200, written.text
    assert written.json()["data"]["kind"] == "skill"
    assert _write(client, EDITOR, "guides/returns.md", "How returns work.").is_success
    assert _write(client, EDITOR, "guides/returns.md", "Returns, again.").is_success

    listed = client.get("/api/context", headers=_signed(READER)).json()["data"]
    assert [(f["path"], f["kind"], f["size"]) for f in listed] == [
        ("guides/returns.md", "guide", 15),
        ("skills/month-end/SKILL.md", "skill", len(SKILL)),
    ]
    read = client.get(
        "/api/context/file",
        params={"path": "guides/returns.md"},
        headers=link.sign(READER, AGENT_KEY),
    )
    assert read.json()["data"]["body"] == "Returns, again."
    assert read.json()["data"]["modified_by"] == EDITOR

    deleted = client.delete(
        "/api/context/file",
        params={"path": "guides/returns.md"},
        headers=link.sign(EDITOR, AGENT_KEY),
    )
    assert deleted.status_code == 200, deleted.text
    gone = client.get(
        "/api/context/file",
        params={"path": "guides/returns.md"},
        headers=_signed(READER),
    )
    assert gone.status_code == 404


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("notes.md", "x"),
        ("guides/Returns.md", "x"),
        ("guides/../AGENTS.md", "x"),
        ("skills/month-end/SKILL.md", "No front matter."),
        ("skills/month-end/SKILL.md", SKILL.replace("name: month-end", "name: other")),
        # Front matter YAML does not read, which deepagents leaves out.
        (
            "skills/month-end/SKILL.md",
            SKILL.replace("Questions about", "Questions: about"),
        ),
        ("guides/big.md", "x" * (context_dal.MAX_CHARS + 1)),
    ],
)
def test_a_path_or_body_no_context_file_has_is_refused(
    client: TestClient, path: str, body: str
) -> None:
    assert _write(client, EDITOR, path, body).status_code == 422


def test_a_file_the_agent_writes_for_a_member_says_so(
    client: TestClient, app_graph: AppGraph
) -> None:
    assert _write(client, EDITOR, "guides/desk.md", "x", agent=True).is_success
    assert _write(client, EDITOR, "guides/pick.md", "y").is_success

    with context.reading(app_graph.service):
        found = {
            row["path"]: (row["by"], row["ref"])
            for row in cypher.read(
                "MATCH (c:ContextFile) RETURN c.path AS path, c.by AS by, "
                "c.src_ref AS ref"
            )
        }
    assert found == {
        "guides/desk.md": (EDITOR, graph_binding.AGENT_REF),
        "guides/pick.md": (EDITOR, None),
    }


def test_a_policy_is_a_data_owners_alone(client: TestClient) -> None:
    for agent in (False, True):
        refused = _write(client, EDITOR, "policies/refunds.md", "Never.", agent)
        assert refused.status_code == 403, refused.text
    assert _write(client, OWNER, "policies/refunds.md", "Receipts.", True).is_success
    refused = client.delete(
        "/api/context/file",
        params={"path": "policies/refunds.md"},
        headers=_signed(EDITOR),
    )
    assert refused.status_code == 403


def test_a_reader_writes_nothing(client: TestClient) -> None:
    assert _write(client, READER, "guides/returns.md", "x").status_code == 403


def test_the_project_copy_holds_the_files_and_the_views(
    client: TestClient, app_graph: AppGraph, tmp_path: Path
) -> None:
    assert _write(client, EDITOR, "skills/month-end/SKILL.md", SKILL).is_success
    head = history.head(app_graph.lineage.store)

    built = project_copy.publish(
        app_graph.lineage.files.root / f"checkpoint-{head.id}",
        head,
        tmp_path / "copies",
        ALLOWLIST,
        system=app_graph.lineage.system,
        model=GRAPH_MODEL,
        accepted=project_copy.accepted_in(app_graph.lineage.store),
        scratch=tmp_path / "scratch",
    )

    assert built is not None
    context = built / outline.CONTEXT
    assert (context / "skills" / "month-end" / "SKILL.md").read_text() == SKILL
    assert (context / "AGENTS.md").read_text() == outline.DEFAULT_AGENTS
    assert (built / outline.VIEWS / "index.md").is_file()
    db = relate.connect(str(built), read_only=True)
    try:
        (row,) = db.execute("MATCH (c:ContextFile) RETURN c.path AS path")
    finally:
        db.close()
    assert row["path"] == "skills/month-end/SKILL.md"
