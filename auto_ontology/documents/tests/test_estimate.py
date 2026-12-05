# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""What a selection of the wwi order desk's documents makes, from sizes."""

from __future__ import annotations

from datetime import UTC, datetime

from auto_ontology.documents.estimate import (
    CPU_RATE_PER_CORE,
    count,
    embed_rate,
    passages,
)
from auto_ontology.documents.sources import FileInfo
from auto_ontology.hopsworks.config import DocumentsEntry

WHEN = datetime(2026, 12, 1, tzinfo=UTC)
ROOT = "Resources/wwi_documents"


def _info(name: str, size: int) -> FileInfo:
    return FileInfo(f"{ROOT}/{name}", size, WHEN)


LISTED = [
    _info("wwi_glossary.pdf", 8_258),
    _info("wwi_handbook.md", 3_416),
    _info("orders/wwi_order_guide.docx", 37_591),
    _info("orders/wwi_order_guide_draft.docx", 37_000),
    _info("wwi_codes.xlsx", 8_621),
    _info("logo.png", 12_000),
]


def test_passages_follow_the_readmes_sizes() -> None:
    assert passages("a.pdf", 48_001) == 3
    assert passages("a.md", 3_416) == 5
    assert passages("a.docx", 37_591) == 6
    assert passages("a.txt", 0) == 1
    assert passages("a.png", 12_000) == 0
    assert embed_rate("cpu") == 2 * CPU_RATE_PER_CORE
    assert embed_rate("gateway") == 100.0
    assert embed_rate("unknown") == 1.5


def test_a_count_follows_the_entrys_recursion_and_patterns() -> None:
    every = count(DocumentsEntry(ROOT, ("guide",), exclude=("*draft*",)), LISTED)
    assert (every.files, every.matched, every.readable) == (6, 5, 4)
    assert every.by_extension == {"pdf": 1, "md": 1, "docx": 1, "xlsx": 1}
    assert every.bytes == 8_258 + 3_416 + 37_591 + 8_621
    assert every.passages_estimate == 1 + 5 + 6 + 2
    assert every.matched_sample == [
        "wwi_glossary.pdf",
        "wwi_handbook.md",
        "orders/wwi_order_guide.docx",
        "wwi_codes.xlsx",
    ]
    assert every.left_out_sample == ["orders/wwi_order_guide_draft.docx", "logo.png"]
    assert not every.truncated

    flat = count(
        DocumentsEntry(ROOT, ("other",), include=("*.pdf",), recursive=False), LISTED
    )
    assert (flat.matched, flat.readable, flat.matched_sample) == (
        1,
        1,
        ["wwi_glossary.pdf"],
    )

    cut = count(DocumentsEntry(ROOT, ("guide",)), LISTED, limit=3)
    assert (cut.files, cut.truncated) == (3, True)
