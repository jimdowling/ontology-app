# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""Samples of the wwi documents for the fast model, read in a worker that a
file cannot stall."""

from __future__ import annotations

import time
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any

from auto_ontology.documents.classify import (
    PARSE_BYTES,
    READY,
    SAMPLE_CHARS,
    Parser,
    classify,
    samples,
)

FIXTURES = Path(__file__).parent / "fixtures" / "wwi"


def _stalls_on_the_first(connection: Connection) -> None:
    """A worker that never answers for ``stall.pdf`` and answers the name
    of any other file."""
    connection.send(READY)
    while True:
        item = connection.recv()
        if item is None:
            return
        name, _ = item
        if name == "stall.pdf":
            time.sleep(60)
        connection.send(name)


def test_each_format_is_sampled_by_its_text_or_left_to_its_name() -> None:
    names = ["wwi_glossary.pdf", "wwi_order_guide.docx", "wwi_codes.xlsx"]
    paths = [*names, "wwi_handbook.md", "logo.png", "gone.md"]
    read: list[tuple[str, int]] = []

    def reading(path: str, max_bytes: int) -> bytes:
        read.append((path, max_bytes))
        return (FIXTURES / path).read_bytes()

    found = samples(paths, reading)

    assert "Customer" in (found["wwi_glossary.pdf"] or "")
    assert found["wwi_order_guide.docx"] and found["wwi_codes.xlsx"]
    assert (found["wwi_handbook.md"] or "").startswith("Wide World Importers")
    assert all(len(text or "") <= SAMPLE_CHARS for text in found.values())
    assert (found["logo.png"], found["gone.md"]) == (None, None)
    assert {max_bytes for _, max_bytes in read} == {PARSE_BYTES}
    assert "logo.png" not in {path for path, _ in read}

    assert samples(paths, reading, read_text=False) == dict.fromkeys(paths)


def test_a_pptx_is_sampled_by_its_slides_in_the_worker() -> None:
    from auto_ontology.documents.tests.support import returns_deck

    deck = returns_deck()
    found = samples(["wwi_returns.pptx"], lambda path, max_bytes: deck)
    text = found["wwi_returns.pptx"] or ""
    assert text.startswith(
        "Slide 1: Wide World Importers: returns\nOrder desk training"
    )
    assert "Slide 2: Returning stock\nCheck the order line" in text
    assert "Ask the customer for the invoice number." in text
    assert "RET | Return" in text


def test_the_model_is_told_each_kind_in_the_terms_members_use() -> None:
    told: list[str] = []

    def ask(messages: list[Any], schema: Any) -> None:
        told.append(str(messages[0].content))

    assert classify({"wwi_handbook.md": None}, ask) is None
    kinds = {
        line[2:].split(":")[0]: line
        for line in told[0].splitlines()
        if line[:2] == "- "
    }
    assert list(kinds) == ["glossary", "guide", "both", "other"]
    assert "defines the organisation's terms" in kinds["glossary"]
    for word in ("processes", "procedures", "guidelines", "policies"):
        assert word in kinds["guide"]


def test_a_file_that_stalls_its_worker_is_left_and_the_next_one_read() -> None:
    with Parser(seconds=1.0, serve=_stalls_on_the_first) as parser:
        started = time.monotonic()
        assert parser.text("stall.pdf", b"%PDF") is None
        assert time.monotonic() - started < 30
        assert parser.text("next.pdf", b"%PDF") == "next.pdf"
