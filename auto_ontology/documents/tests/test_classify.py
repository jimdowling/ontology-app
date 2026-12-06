# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""Samples of the wwi documents for the fast model, read in a worker that a
file cannot stall, a PDF's through ``pdftotext`` where it is installed."""

from __future__ import annotations

import os
import shutil
import sys
import time
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any

import pytest

from auto_ontology.documents.classify import (
    PARSE_BYTES,
    PDF_MEMORY,
    PDF_PAGES,
    READY,
    SAMPLE_CHARS,
    Parser,
    classify,
    pdf_text,
    samples,
)

FIXTURES = Path(__file__).parent / "fixtures" / "wwi"
#: CI installs poppler-utils, so there the test of the real binary runs
#: and fails without it.
PDFTOTEXT = shutil.which("pdftotext")


def _stand_in(directory: Path, body: str) -> str:
    """A ``pdftotext`` in ``directory`` that runs the Python ``body`` with
    its arguments in ``sys.argv``."""
    program = directory / "pdftotext"
    program.write_text(
        f"#!{sys.executable} -I\nimport os, resource, sys, time\n{body}\n"
    )
    program.chmod(0o755)
    return str(program)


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


def test_a_pdf_is_read_by_pdftotext_on_its_first_pages_in_a_private_copy(
    tmp_path: Path,
) -> None:
    program = _stand_in(
        tmp_path,
        """
path = sys.argv[-2]
print(" ".join(sys.argv[1:-2]))
print("limit", resource.getrlimit(resource.RLIMIT_AS)[0])
print("mode", oct(os.stat(os.path.dirname(path)).st_mode & 0o777))
print("path", path)
print("  first   page  \\f\\n\\n")
sys.stdout.write(open(path).read())
""",
    )

    text = pdf_text("wwi_glossary.pdf", b"Customer: a business that buys", program)

    assert text is not None
    lines = text.splitlines()
    assert lines[0] == f"-q -f 1 -l {PDF_PAGES} -enc UTF-8 -nopgbrk"
    assert lines[1:3] == [f"limit {PDF_MEMORY}", "mode 0o700"]
    assert lines[4:] == ["first page", "Customer: a business that buys"]
    assert not Path(lines[3].removeprefix("path ")).parent.exists()


def test_pdftotext_past_its_time_is_stopped(tmp_path: Path) -> None:
    program = _stand_in(tmp_path, "print('Customer', flush=True)\ntime.sleep(60)")
    started = time.monotonic()
    assert pdf_text("stall.pdf", b"%PDF", program, seconds=1.0) is None
    assert time.monotonic() - started < 10


def test_pdftotext_output_is_read_to_a_bound_and_its_errors_discarded(
    tmp_path: Path,
) -> None:
    program = _stand_in(
        tmp_path,
        """
sys.stderr.write("warning " * 200_000)
while True:
    sys.stdout.write("order line " * 100 + "\\n")
""",
    )
    started = time.monotonic()
    text = pdf_text("endless.pdf", b"%PDF", program, seconds=10.0)
    assert text is not None and len(text) == SAMPLE_CHARS
    assert text.startswith("order line order line")
    assert time.monotonic() - started < 10


def test_a_failed_or_empty_pdftotext_leaves_the_name_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    failing = tmp_path / "failing"
    empty = tmp_path / "empty"
    failing.mkdir()
    empty.mkdir()
    _stand_in(failing, "print('Customer')\nsys.exit(1)")
    _stand_in(empty, "sys.stdout.write('\\f \\n\\n\\f')")
    data = (FIXTURES / "wwi_glossary.pdf").read_bytes()

    for directory in (failing, empty):
        monkeypatch.setenv("PATH", str(directory))
        found = samples(["wwi_glossary.pdf"], lambda path, max_bytes: data)
        assert found == {"wwi_glossary.pdf": None}


def test_without_pdftotext_a_pdf_is_read_by_the_reader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    marked = tmp_path / "marked"
    marked.mkdir()
    _stand_in(marked, "print('from pdftotext')")
    paths = ["wwi_glossary.pdf", "wwi_order_guide.docx"]

    def reading(path: str, max_bytes: int) -> bytes:
        return (FIXTURES / path).read_bytes()

    found = samples(paths, reading)
    assert "Customer" in (found["wwi_glossary.pdf"] or "")

    monkeypatch.setenv("PATH", str(marked))
    found = samples(paths, reading)
    assert found["wwi_glossary.pdf"] == "from pdftotext"
    assert "from pdftotext" not in (found["wwi_order_guide.docx"] or "")
    assert found["wwi_order_guide.docx"]


@pytest.mark.skipif(
    PDFTOTEXT is None and not os.environ.get("CI"),
    reason="poppler-utils is not installed here",
)
def test_pdftotext_reads_the_wwi_glossary() -> None:
    data = (FIXTURES / "wwi_glossary.pdf").read_bytes()
    text = pdf_text("wwi_glossary.pdf", data, PDFTOTEXT or "pdftotext")
    assert text is not None and len(text) <= SAMPLE_CHARS
    assert text.startswith("Wide World Importers: sales glossary\nTerms\nCustomer")
