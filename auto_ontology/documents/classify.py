# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The system's fast model on documents a member is about to add: what each
file is, and which files of a directory a sentence of theirs means.

:func:`samples` takes the beginning of each file's text, the first
:data:`SAMPLE_CHARS` characters, so a PDF is judged by its text layer. A
file of at most :data:`PARSE_BYTES` is read, or the first
:data:`HEAD_BYTES` of Markdown or text. A PDF's text is what poppler's
``pdftotext`` finds on its first :data:`PDF_PAGES` pages (:func:`pdf_text`):
a child process given a private copy of the file, within
:data:`PDF_MEMORY` of address space, killed past :data:`PARSE_SECONDS`,
and read for :data:`HEAD_BYTES` of output at most. Where ``pdftotext`` is
not on ``PATH``, and for the other formats, the reader reads the file in a
worker process that is killed past :data:`PARSE_SECONDS` (:class:`Parser`),
as the documents job reads it. Either way a malformed file cannot stall the
app. A file that cannot be read, a PDF without a text layer, or a member's
choice to send names only, leaves the file's name alone to judge it by.
The text goes to the system's own fast model, which reads the same
documents for extraction, before personal identifiers are removed.

:func:`classify` answers one of the kinds a documents entry takes for each
path asked, and nothing for a path not asked; :func:`patterns` answers the
include and exclude patterns of a directory entry from the sentence and up
to :data:`MAX_NAMES` paths below the directory, without their content,
and refuses the whole answer when one pattern cannot be an entry's or a
list holds more than :data:`MAX_PATTERNS`, as hopsworks-ee's factory does:
dropping an ``include`` pattern would read more files than were asked for.
"""

from __future__ import annotations

import logging
import multiprocessing
import os
import selectors
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from multiprocessing.connection import Connection
from types import TracebackType
from typing import Any, Literal, TypeVar

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel

from auto_ontology.documents.model import ReadDocument
from auto_ontology.documents.reader import format_of
from auto_ontology.hopsworks.config import pattern_problem
from auto_ontology.utils.llm_invoke import StrictLLMOutputModel

logger = logging.getLogger(__name__)

SAMPLE_CHARS = 2_000
#: Bytes of Markdown or text read for a sample, cut at a line, and of
#: ``pdftotext``'s output: 2,000 characters in any encoding the reader takes.
HEAD_BYTES = 16 * 1024
#: The largest file read for a sample.
PARSE_BYTES = 16 * 1024 * 1024
PARSE_SECONDS = 20.0
#: Pages of a PDF ``pdftotext`` reads: a page of prose holds about 3,000
#: characters, so five reach :data:`SAMPLE_CHARS` past a title page and a
#: contents page that hold little text.
PDF_PAGES = 5
#: The address space ``pdftotext`` may take, in bytes; a few pages of a PDF
#: take under 64 MiB, so only a file built to exhaust memory reaches it.
PDF_MEMORY = 512 * 1024 * 1024
#: Seconds a new worker may take to start, which the time a file is read in
#: does not count.
START_SECONDS = 60.0
#: What a worker sends once it can read.
READY = "ready"
#: Files classified in one request.
MAX_PATHS = 50
#: Paths below a directory the model is shown to write its patterns.
MAX_NAMES = 500
#: Patterns of each list an answer may hold, once each.
MAX_PATTERNS = 20
_REASON_CHARS = 200

#: What each kind the model answers is as a documents entry's ``kinds``.
KINDS = {
    "glossary": ["glossary"],
    "guide": ["guide"],
    "both": ["glossary", "guide"],
    "other": ["other"],
}

T = TypeVar("T", bound=BaseModel)
#: ``(messages, schema) -> answer``, ``None`` when the model did not answer.
Ask = Callable[[list[BaseMessage], type[T]], T | None]


def default_ask(messages: list[BaseMessage], schema: type[T]) -> T | None:
    from auto_ontology.utils.llm_invoke import safe_invoke_structured_nr

    return safe_invoke_structured_nr(messages, schema)


# region Samples


def text_of(document: ReadDocument) -> str:
    """The text of ``document``'s blocks in order, each under its heading
    where the heading changes, a table's header and rows one line each."""
    lines: list[str] = []
    heading: tuple[str, ...] = ()
    for block in document.blocks:
        if block.headings and block.headings != heading:
            lines.append(block.headings[-1])
        heading = block.headings
        if block.text:
            lines.append(block.text)
        for row in (block.header, *block.rows) if block.header else block.rows:
            lines.append(" | ".join(row))
    return "\n".join(lines)


def _serve(connection: Connection) -> None:
    """A worker's loop: :data:`READY` out once it can read, then a file's
    ``(name, bytes)`` in, the beginning of its text out, ``None`` for one
    that cannot be read; ``None`` in ends it."""
    from auto_ontology.documents.reader import read

    connection.send(READY)
    while True:
        item = connection.recv()
        if item is None:
            return
        name, data = item
        try:
            connection.send(text_of(read(name, data))[:SAMPLE_CHARS])
        except Exception:
            connection.send(None)


class Parser:
    """PDF, DOCX and XLSX files read into text in a worker process, one at a
    time, each within ``seconds``; a worker that overruns is killed, the
    file counts as unreadable and the next file gets a new worker. Use it in
    a ``with`` block, which ends the worker."""

    def __init__(
        self,
        seconds: float = PARSE_SECONDS,
        serve: Callable[[Connection], None] = _serve,
    ) -> None:
        self._seconds = seconds
        self._serve = serve
        self._context = multiprocessing.get_context("spawn")
        self._worker: Any = None
        self._connection: Connection | None = None

    def __enter__(self) -> Parser:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self._stop(gently=True)

    def _start(self) -> Connection | None:
        """The connection to a worker ready to read, started when there is
        none; ``None`` when one did not start in :data:`START_SECONDS`."""
        if self._connection is None:
            ours, theirs = self._context.Pipe()
            self._worker = self._context.Process(
                target=self._serve, args=(theirs,), daemon=True
            )
            self._worker.start()
            theirs.close()
            self._connection = ours
            try:
                ready = ours.poll(START_SECONDS) and ours.recv() == READY
            except (OSError, EOFError):
                ready = False
            if not ready:
                logger.warning("The worker that reads documents did not start")
                self._stop()
        return self._connection

    def _stop(self, *, gently: bool = False) -> None:
        if self._worker is None:
            return
        if gently and self._connection is not None:
            try:
                self._connection.send(None)
                self._worker.join(1.0)
            except (OSError, EOFError):
                pass
        if self._worker.is_alive():
            self._worker.kill()
            self._worker.join()
        if self._connection is not None:
            self._connection.close()
        self._worker = self._connection = None

    def text(self, name: str, data: bytes) -> str | None:
        """The beginning of the text of the file ``name`` holding ``data``;
        ``None`` when it cannot be read within the time allowed."""
        connection = self._start()
        if connection is None:
            return None
        try:
            connection.send((name, data))
            if connection.poll(self._seconds):
                return connection.recv()
        except (OSError, EOFError):
            logger.warning("The worker reading %s ended", name)
        else:
            logger.warning("Reading %s took over %.0f s; stopped", name, self._seconds)
        self._stop()
        return None


#: Run as ``python -c``: sets the address-space limit ``argv[1]`` and
#: becomes the program ``argv[2:]``. A fresh interpreter does it because
#: ``subprocess``'s ``preexec_fn`` can deadlock a process with threads, as
#: the app is.
_LIMITED = (
    "import os, resource, sys; "
    "limit = int(sys.argv[1]); "
    "resource.setrlimit(resource.RLIMIT_AS, (limit, limit)); "
    "resource.setrlimit(resource.RLIMIT_CORE, (0, 0)); "
    "os.execv(sys.argv[2], sys.argv[2:])"
)


def _output(name: str, command: list[str], seconds: float) -> bytes | None:
    """The first :data:`HEAD_BYTES` of what ``command`` writes, its error
    output discarded, the process killed once that much is read; ``None``
    when it exits other than 0 first or runs past ``seconds``."""
    deadline = time.monotonic() + seconds
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={},
        )
    except OSError as error:
        logger.warning("Cannot run pdftotext on %s: %s", name, error)
        return None
    assert process.stdout is not None
    output = bytearray()
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while len(output) < HEAD_BYTES:
                left = deadline - time.monotonic()
                if left <= 0 or not selector.select(left):
                    raise subprocess.TimeoutExpired(command, seconds)
                chunk = os.read(process.stdout.fileno(), HEAD_BYTES - len(output))
                if not chunk:
                    break
                output += chunk
        if len(output) >= HEAD_BYTES:
            return bytes(output)
        if process.wait(max(deadline - time.monotonic(), 0)) != 0:
            logger.warning("pdftotext could not read %s", name)
            return None
        return bytes(output)
    except subprocess.TimeoutExpired:
        logger.warning("pdftotext took over %.0f s on %s; stopped", seconds, name)
        return None
    finally:
        process.kill()
        process.wait()
        process.stdout.close()


def pdf_text(
    name: str, data: bytes, program: str, *, seconds: float = PARSE_SECONDS
) -> str | None:
    """The beginning of the text layer of the PDF ``name`` holding ``data``,
    as ``program`` (``pdftotext``) reads its first :data:`PDF_PAGES`
    pages, one line of single spaces per line it writes, without blank
    lines, at most :data:`SAMPLE_CHARS` characters. The bytes are written
    to a file in a directory only the app can read, removed on return.
    ``None`` when the program fails, runs past ``seconds`` or finds no
    text."""
    with tempfile.TemporaryDirectory(prefix="pdf-sample-") as directory:
        path = os.path.join(directory, "sample.pdf")
        with open(path, "xb") as file:
            file.write(data)
        output = _output(
            name,
            [
                sys.executable,
                "-I",
                "-S",
                "-c",
                _LIMITED,
                str(PDF_MEMORY),
                program,
                "-q",
                "-f",
                "1",
                "-l",
                str(PDF_PAGES),
                "-enc",
                "UTF-8",
                "-nopgbrk",
                path,
                "-",
            ],
            seconds,
        )
    if output is None:
        return None
    lines = (
        " ".join(line.split()) for line in output.decode("utf-8", "ignore").splitlines()
    )
    return "\n".join(line for line in lines if line)[:SAMPLE_CHARS] or None


def samples(
    paths: Sequence[str],
    read: Callable[[str, int], bytes],
    *,
    read_text: bool = True,
    parser: Callable[[], Parser] = Parser,
) -> dict[str, str | None]:
    """The beginning of each file's text by path, ``None`` for one judged
    by its name: every file unless ``read_text``, and one that ``read``
    (``(path, max_bytes) -> bytes``), ``pdftotext`` or the parser cannot
    read. A PDF goes to :func:`pdf_text` when ``pdftotext`` is on
    ``PATH``."""
    found: dict[str, str | None] = dict.fromkeys(paths)
    if not read_text:
        return found
    pdftotext = shutil.which("pdftotext")
    with parser() as parsing:
        for path in paths:
            kind = format_of(path)
            if kind is None:
                continue
            try:
                data = read(path, PARSE_BYTES)
            except Exception as error:
                logger.warning("Cannot read %s for a sample: %s", path, error)
                continue
            if kind == "pdf" and pdftotext is not None:
                found[path] = pdf_text(path, data, pdftotext)
                continue
            if kind in ("markdown", "text") and len(data) > HEAD_BYTES:
                head = data[:HEAD_BYTES]
                data = head[: head.rfind(b"\n") + 1] or head
            found[path] = parsing.text(path, data)
    return found


# endregion
# region Kinds


class FileKind(StrictLLMOutputModel):
    path: str
    kind: Literal["glossary", "guide", "both", "other"]
    reason: str


class FileKinds(StrictLLMOutputModel):
    files: list[FileKind]


_CLASSIFY = """\
You sort an organisation's documents before they are read into an ontology \
of its data. Say what each file is:
- glossary: it defines the organisation's terms, codes or abbreviations, as \
a glossary, a list of codes or a data dictionary does.
- guide: it describes how work is done or should be done: processes and \
procedures with their steps, the roles that perform them and the systems \
they use, guidelines, policies or business rules, as a handbook, a how-to, \
a process description, a set of guidelines or a policy does.
- both: it does both, as a handbook with a glossary in it does.
- other: it does neither but is worth searching, as a notice, a report, \
minutes or a letter is.
Answer each file once, by its path exactly as given, with a reason of at \
most twelve words. Judge a file by its text when the text is given, else by \
its name and path."""


def classify_message(found: Mapping[str, str | None]) -> str:
    parts = []
    for path, text in found.items():
        if text:
            parts.append(f"File: {path}\nText:\n{text}")
        else:
            parts.append(f"File: {path}\n(name only)")
    return "\n\n".join(parts)


def classify(
    found: Mapping[str, str | None], ask: Ask = default_ask
) -> list[dict[str, Any]] | None:
    """Each path of ``found`` the model answered, once, in the order asked,
    with ``kinds`` as an entry takes them and the model's ``reason``;
    ``None`` when the model did not answer."""
    answer = ask(
        [SystemMessage(_CLASSIFY), HumanMessage(classify_message(found))], FileKinds
    )
    if answer is None:
        return None
    kinds = {}
    for item in answer.files:
        if item.path in found and item.path not in kinds:
            kinds[item.path] = item
    return [
        {
            "path": path,
            "kinds": KINDS[kinds[path].kind],
            "reason": kinds[path].reason.strip()[:_REASON_CHARS],
        }
        for path in found
        if path in kinds
    ]


# endregion
# region Patterns


class Patterns(StrictLLMOutputModel):
    include: list[str]
    exclude: list[str]
    explanation: str


_PATTERNS = """\
You turn a member's description of which files of a directory to read into \
shell patterns. A pattern is matched against a file's path below the \
directory, such as orders/2026/notes.pdf: * matches any characters, / \
included, ? one character, and [abc] one of those; matching is \
case-sensitive, so cover each case the names show.
include: patterns a file must match one of to be read; empty for every \
file. exclude: patterns no file that is read matches.
Write only what the description asks for, as short as the names allow. \
explanation: in one short sentence, which files the patterns read."""


def patterns_message(directory: str, request: str, names: Sequence[str]) -> str:
    extensions = Counter(
        name.rsplit(".", 1)[1].lower() if "." in name.rsplit("/", 1)[-1] else "none"
        for name in names
    )
    shown = names[:MAX_NAMES]
    lines = [
        f"Directory: {directory}",
        f"Description: {request}",
        "Extensions: " + ", ".join(f"{ext} {n}" for ext, n in extensions.most_common()),
        f"Files below it ({len(shown)} of {len(names)}):",
        *shown,
    ]
    return "\n".join(lines)


class PatternsRefused(ValueError):
    """The model answered a pattern that cannot be an entry's, or too many."""


def _checked(found: Sequence[str]) -> list[str]:
    """The model's patterns without the spaces around them, each once, as
    a member would save them; checked as saved."""
    kept: list[str] = []
    for answered in found:
        pattern = answered.strip()
        problem = pattern_problem(pattern)
        if problem is not None:
            raise PatternsRefused(
                f"The model answered a pattern that cannot be used: {problem} "
                "Try other words."
            )
        if pattern not in kept:
            kept.append(pattern)
    if len(kept) > MAX_PATTERNS:
        raise PatternsRefused(
            f"The model answered more than {MAX_PATTERNS} patterns. Try other words."
        )
    return kept


def patterns(
    directory: str, request: str, names: Sequence[str], ask: Ask = default_ask
) -> Patterns | None:
    """The patterns of ``request`` over ``names``, the paths below
    ``directory``, each once; ``None`` when the model did not answer.
    Raises :class:`PatternsRefused` for an answer with a pattern that cannot
    be an entry's (:func:`~auto_ontology.hopsworks.config.pattern_problem`)
    or more than :data:`MAX_PATTERNS` in a list."""
    answer = ask(
        [
            SystemMessage(_PATTERNS),
            HumanMessage(patterns_message(directory, request, names)),
        ],
        Patterns,
    )
    if answer is None:
        return None
    return Patterns(
        include=_checked(answer.include),
        exclude=_checked(answer.exclude),
        explanation=answer.explanation.strip()[:_REASON_CHARS],
    )


# endregion
