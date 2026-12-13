# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The process's Hopsworks login, with a client that logs nowhere."""

from __future__ import annotations

import importlib.abc
import importlib.machinery
import sys
import types
from collections.abc import Iterator

import pytest

from auto_ontology.hopsworks import client


class _FeatureStorePackage(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Stands in for the client's ``hsfs`` package, and keeps whether the
    login lock was held each time it was imported."""

    def __init__(self) -> None:
        self.imported: list[bool] = []

    def find_spec(
        self, name: str, path: object, target: object = None
    ) -> importlib.machinery.ModuleSpec | None:
        return importlib.machinery.ModuleSpec(name, self) if name == "hsfs" else None

    def create_module(self, spec: importlib.machinery.ModuleSpec) -> None:
        return None

    def exec_module(self, module: types.ModuleType) -> None:
        self.imported.append(client._lock.locked())


@pytest.fixture
def package(monkeypatch: pytest.MonkeyPatch) -> Iterator[_FeatureStorePackage]:
    hopsworks = types.ModuleType("hopsworks")
    hopsworks.login = lambda: "the project"  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "hopsworks", hopsworks)
    monkeypatch.setattr(client, "_project", None)
    finder = _FeatureStorePackage()
    real = sys.modules.pop("hsfs", None)
    sys.meta_path.insert(0, finder)
    try:
        yield finder
    finally:
        sys.meta_path.remove(finder)
        sys.modules.pop("hsfs", None)
        if real is not None:
            sys.modules["hsfs"] = real


def test_the_first_login_imports_the_feature_store_package_under_its_lock(
    package: _FeatureStorePackage,
) -> None:
    assert client.login() == "the project"
    assert client.login() == "the project"

    # Once, and while no other caller can be past the login: two threads that
    # first use a feature store at once would import it at once.
    assert package.imported == [True]


def test_a_client_without_a_feature_store_package_still_logs_in(
    package: _FeatureStorePackage, monkeypatch: pytest.MonkeyPatch
) -> None:
    sys.meta_path.remove(package)
    monkeypatch.setitem(sys.modules, "hsfs", None)
    try:
        assert client.login() == "the project"
        assert client.login() == "the project"
    finally:
        sys.meta_path.insert(0, package)

    assert package.imported == []
