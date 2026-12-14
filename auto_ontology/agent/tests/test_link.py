# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The link between the chat agent and the app: its key, its signature and
where the app is."""

from __future__ import annotations

import hashlib
import hmac
import os
import stat
from pathlib import Path

import pytest

from auto_ontology.agent import link
from auto_ontology.hopsworks.identity import MAX_SIGNATURE_AGE_SECONDS, IdentityError


def test_the_key_is_written_once_for_its_owner_only(tmp_path: Path) -> None:
    key = link.ensure_key(tmp_path)

    assert len(key) == 64
    assert link.ensure_key(tmp_path) == key
    assert link.read_key(tmp_path) == key
    mode = stat.S_IMODE(os.stat(tmp_path / "agent" / "key").st_mode)
    assert mode == 0o600


def test_a_system_without_a_key_has_none(tmp_path: Path) -> None:
    assert link.read_key(tmp_path) is None


@pytest.mark.parametrize("left", [b"", b"0123abcd", b"g" * 64, b"\xff" * 64])
def test_a_file_that_holds_no_key_is_replaced_with_one(
    tmp_path: Path, left: bytes
) -> None:
    (tmp_path / "agent").mkdir()
    (tmp_path / "agent" / "key").write_bytes(left)
    assert link.read_key(tmp_path) is None

    key = link.ensure_key(tmp_path)

    assert len(key) == 64
    assert link.read_key(tmp_path) == key
    assert os.listdir(tmp_path / "agent") == ["key"]
    mode = stat.S_IMODE(os.stat(tmp_path / "agent" / "key").st_mode)
    assert mode == 0o600


def test_a_key_another_start_wrote_meanwhile_is_the_one_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = "b" * 64
    create = os.open

    def raced(path: Path, flags: int, mode: int = 0o777) -> int:
        # Another start of the app, between this one's read and its write.
        (tmp_path / "agent" / "key").write_text(other)
        return create(path, flags, mode)

    monkeypatch.setattr(link.os, "open", raced)

    assert link.ensure_key(tmp_path) == other
    assert os.listdir(tmp_path / "agent") == ["key"]


def test_the_member_the_agent_signed_is_verified() -> None:
    headers = link.sign("scientist", "k", now=1_000)

    assert link.signed(headers)
    assert link.verify(headers, "k", now=1_000 + MAX_SIGNATURE_AGE_SECONDS) == (
        "scientist"
    )


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({link.USER_HEADER: "owner"}, "bad signature"),
        ({link.SIGNATURE_HEADER: "0" * 64}, "bad signature"),
        ({link.TIME_HEADER: "soon"}, "malformed"),
        ({link.TIME_HEADER: ""}, "not signed"),
    ],
)
def test_a_changed_signature_is_refused(change: dict[str, str], reason: str) -> None:
    headers = {**link.sign("scientist", "k", now=1_000), **change}

    with pytest.raises(IdentityError, match=reason):
        link.verify(headers, "k", now=1_000)


def test_a_signature_of_another_key_or_time_is_refused() -> None:
    headers = link.sign("scientist", "k", now=1_000)

    with pytest.raises(IdentityError, match="bad signature"):
        link.verify(headers, "other", now=1_000)
    with pytest.raises(IdentityError, match="stale"):
        link.verify(headers, "k", now=1_001 + MAX_SIGNATURE_AGE_SECONDS)


def test_no_agent_signature_is_taken_without_a_key() -> None:
    headers = link.sign("scientist", "k", now=1_000)

    for missing in (None, ""):
        with pytest.raises(IdentityError, match="no chat agent"):
            link.verify(headers, missing, now=1_000)


def test_the_app_proxys_signature_is_not_the_agents() -> None:
    # What the app proxy signs for a browser, under the same key.
    proxy = hmac.new(b"k", b"scientist\n1000", hashlib.sha256).hexdigest()
    headers = {
        link.USER_HEADER: "scientist",
        link.TIME_HEADER: "1000",
        link.SIGNATURE_HEADER: proxy,
    }

    with pytest.raises(IdentityError, match="bad signature"):
        link.verify(headers, "k", now=1_000)


def test_the_address_is_recorded_under_a_new_name_when_it_changes(
    tmp_path: Path,
) -> None:
    first = link.Address("http://app-svc:8080", "https://host/app/")
    link.write_address(tmp_path, first)
    names = sorted(os.listdir(tmp_path / "agent"))

    link.write_address(tmp_path, first)
    assert sorted(os.listdir(tmp_path / "agent")) == names
    assert link.read_address(tmp_path) == first

    second = link.Address("http://10.0.0.7:8080", None)
    link.write_address(tmp_path, second)
    after = sorted(os.listdir(tmp_path / "agent"))
    assert len(after) == 1 and after != names
    assert link.read_address(tmp_path) == second


def test_no_address_is_read_before_the_app_started(tmp_path: Path) -> None:
    assert link.read_address(tmp_path) is None
    (tmp_path / "agent").mkdir()
    (tmp_path / "agent" / "app-1.json").write_text("{")
    assert link.read_address(tmp_path) is None


def test_the_app_is_addressed_by_its_service() -> None:
    address = link.own_address(
        {
            "HOSTNAME": "pythonapp-shop--bank-ontology-6bb464f989-6c8gc",
            "APP_PORT": "8080",
            "HOPSWORKS_PUBLIC_HOST": "hopsworks.example.com",
            "APP_PUBLIC_PATH": "/hopsworks-api/pythonapp/shop/bank-ontology",
        }
    )

    assert address == link.Address(
        internal="http://pythonapp-shop--bank-ontology-svc:8080",
        public="https://hopsworks.example.com/hopsworks-api/pythonapp/shop/bank-ontology/",
    )


def test_the_agent_says_which_deployment_it_is(tmp_path: Path) -> None:
    assert link.read_agent(tmp_path) is None

    link.write_agent(tmp_path, "bankontologyagent")
    names = sorted(os.listdir(tmp_path / "agent"))
    link.write_agent(tmp_path, "bankontologyagent")

    assert sorted(os.listdir(tmp_path / "agent")) == names
    assert link.read_agent(tmp_path) == "bankontologyagent"
    # Beside where the app is, neither read for the other.
    link.write_address(tmp_path, link.Address("http://app-svc:8080"))
    assert link.read_agent(tmp_path) == "bankontologyagent"
    assert link.read_address(tmp_path) == link.Address("http://app-svc:8080")
