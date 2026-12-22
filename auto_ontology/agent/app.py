# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The system's chat agent, as a Hopsworks agent deployment serves it.

:func:`build_app` makes the ``AgentApp`` of the Hopsworks agent SDK. One
handler serves AG-UI (``/v1/run``), ``/v1/chat`` and A2A. A turn of a member
the app lets chat is :func:`think`: the system's model works on the question
with its tools (:mod:`.brain`), of which the app's chat (:mod:`.engine`,
:mod:`.turn`) is the one for the data. The answer ends with where it came from
(:mod:`.sources`). Until the model can be reached, a turn is the app's chat
alone (:func:`run_turn`).

The SDK keeps the conversation's memory as the deployment's policy says,
traces every turn and records the feedback given on it; each tool call, and
each step of the app's chat, is a span of the turn's trace, and so a tool call
in the chat page.

The deployment's entry script is two lines::

    from auto_ontology.agent.app import build_app

    agent_app = build_app("my-system")
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import aclosing
from pathlib import Path
from typing import Any, Protocol

from auto_ontology.agent import link
from auto_ontology.agent import tools as own_tools
from auto_ontology.agent import turn as turns
from auto_ontology.agent.brain import (
    TURN_SECONDS,
    Brain,
    GaveUp,
    NoInstructions,
    unreachable,
)
from auto_ontology.agent.engine import Engine, EngineError, conversation_of
from auto_ontology.agent.sources import Cited, Sources, asks_back, unsigned

logger = logging.getLogger("ontology_agent")

HOME_ENV = "HOPSFS_USER_HOME_DIR"
#: The name of the deployment the agent runs as, which Hopsworks gives its pod.
DEPLOYMENT_ENV = "DEPLOYMENT_NAME"
_NO_MEMBER = (
    "I answer for a member of this project, and this conversation names none. "
    "Open the chat from the ontology app in Hopsworks."
)
_MAY_NOT_CHAT = (
    "Your role in this project does not let you chat with its ontology. Ask a "
    "Data owner of the project for the Data scientist role."
)
_NO_ANSWER = "The model gave no answer. Ask the question again."
_NO_INSTRUCTIONS = (
    "The organisation's instructions and policies could not be read, so I did not "
    "answer without them. Ask again in a minute."
)
#: Seconds after the system's model could not be loaded that the next turn
#: tries again; the turns between are the app's chat alone at once.
RELOAD_SECONDS = 30.0
_SPAN_KIND = "openinference.span.kind"

#: Shows the events of a turn's tool calls and yields the text of its model,
#: as ``ctx.stream_langchain`` of the SDK does.
Show = Callable[[AsyncIterator[dict[str, Any]]], AsyncIterator[str]]


def system_directory(system: str) -> Path:
    """The directory of the system named ``system`` in its owner's home,
    which the deployment mounts; ``system`` itself when it is a path."""
    given = Path(system)
    if given.is_absolute():
        return given
    return Path(os.environ.get(HOME_ENV) or Path.home()) / system


def announce(directory: Path) -> None:
    """Record in the system's directory which deployment this agent is, so
    that the app finds the agent's chat app; nothing outside a deployment."""
    deployment = os.environ.get(DEPLOYMENT_ENV)
    if not deployment:
        return
    try:
        link.write_agent(directory, deployment)
    except OSError:
        logger.warning(
            "Could not record the agent in %s: the app serves its own chat",
            directory,
            exc_info=True,
        )


class Steps(Protocol):
    """Where a turn's steps are shown as they open and close."""

    async def open(self, opened: turns.Opened) -> None: ...

    async def close(self, closed: turns.Closed) -> None: ...


async def run_turn(
    chat: Engine, question: str, *, member: str, thread: str, steps: Steps
) -> AsyncIterator[str | turns.Reply]:
    """One question of ``member`` in the agent's conversation ``thread``:
    the reply's text as the app sends it, then the whole :class:`~.turn.Reply`.

    A turn that ends before the app is done, because the asker stopped it,
    stops the app's work on the question too, which then keeps nothing of it.
    """
    conversation = conversation_of(thread)
    turn = turns.Turn(conversation, chat.public_address())
    done = False

    async def act(actions: list[turns.Action]) -> list[str]:
        said = []
        for action in actions:
            if isinstance(action, turns.Opened):
                await steps.open(action)
            elif isinstance(action, turns.Closed):
                await steps.close(action)
            else:
                said.append(action.text)
        return said

    try:
        try:
            async for event in chat.ask(
                question, member=member, conversation=conversation
            ):
                for text in await act(turn.take(event)):
                    yield text
            for text in await act(turn.closing()):
                yield text
        except EngineError as error:
            logger.warning("The app did not take a question: %s", error)
            done = True
            yield turns.Reply(
                text=str(error),
                citations=[],
                metadata={"ontology": {"failed": True}},
                failed=True,
            )
            return
        done = True
        yield turn.reply()
    finally:
        if not done:
            # Shielded: the turn's own task is the one being cancelled.
            await asyncio.shield(chat.stop(member=member, conversation=conversation))


async def think(
    brain: Brain,
    chat: Engine,
    question: str,
    *,
    member: str,
    thread: str,
    steps: Steps,
    show: Show,
    history: Sequence[dict[str, str]] = (),
    about: str = "",
) -> AsyncIterator[str | turns.Reply]:
    """One question of ``member``, worked on by ``brain``: the reply's text as
    it is written, then the whole :class:`~.turn.Reply`.

    After the model's words come where they came from, the figures no tool
    gave, and last the links to the answers the app kept: the chat page shows
    the result of a reply that ends with such a link.
    """
    sources = Sources()
    earlier = [
        {"role": turn["role"], "content": unsigned(turn["content"])} for turn in history
    ]

    async def plan(asked: str) -> turns.Reply:
        async for part in run_turn(
            chat, asked, member=member, thread=thread, steps=steps
        ):
            if isinstance(part, turns.Reply):
                return part
        raise EngineError(_NO_ANSWER)

    said: list[str] = []
    speaks_again = False

    async def watched() -> AsyncIterator[dict[str, Any]]:
        nonlocal speaks_again
        async for event in brain.events(
            [*earlier, {"role": "user", "content": question}],
            tools=own_tools.build(chat, member, sources, plan=plan),
            sources=sources,
            thread=thread,
            member=member,
            about=about,
        ):
            if event.get("event") == "on_chat_model_start":
                speaks_again = True
            yield event

    failure = ""
    cited = Cited(sources)
    ends = asyncio.get_running_loop().time() + TURN_SECONDS
    try:
        async with aclosing(show(watched())) as shown:
            while True:
                # Around the turn's own work only: a timeout that spans a yield
                # cancels whoever is sending the text to a slow reader.
                try:
                    async with asyncio.timeout_at(ends):
                        text = await anext(shown)
                except StopAsyncIteration:
                    break
                if speaks_again and said:
                    text = f"{cited.rest()}\n\n{text}"
                speaks_again = False
                if text := cited.take(text):
                    said.append(text)
                    yield text
        if text := cited.rest():
            said.append(text)
            yield text
    except GaveUp as error:
        failure = str(error)
    except NoInstructions:
        logger.exception("A turn was not answered without its policies")
        failure = _NO_INSTRUCTIONS
    except TimeoutError:
        failure = (
            f"I stopped after {TURN_SECONDS // 60} minutes without finishing. Ask "
            "for a smaller part of the question."
        )
    except Exception as error:
        if unreachable(error) and not said and not sources.held:
            logger.warning("The system's model did not answer: the app's chat does")
            async for part in run_turn(
                chat, question, member=member, thread=thread, steps=steps
            ):
                yield part
            return
        logger.exception("A turn failed")
        failure = (
            f"The system's model did not answer ({type(error).__name__}). The "
            "agent's log says why."
        )
    if not failure and not "".join(said).strip():
        failure = _NO_ANSWER

    answer = "".join(said)
    sources.asked_back = asks_back(answer)
    figures = sources.worked_out(
        answer, [question, about, *(turn["content"] for turn in earlier)]
    )
    # What a failed turn changed stands: the member is told so.
    closing = [failure, *sources.changes()] if failure else sources.signature(figures)
    tail = "\n\n".join([*closing, *sources.links])
    if said and tail:
        tail = f"\n\n{tail}"
    if tail:
        yield tail
    used = {
        **sources.answer,
        "conversation_id": str(conversation_of(thread)),
        "source": None if failure else (sources.label() or None),
        "metrics": sources.metrics or None,
        "context_files": sources.files or None,
        "changed": [done for done, _ in sources.changed] or None,
        "worked_out": figures or None,
        "failed": bool(failure) or None,
    }
    yield turns.Reply(
        text=answer + tail,
        citations=sources.citations,
        metadata={"ontology": {k: v for k, v in used.items() if v is not None}},
        failed=bool(failure),
    )


#: What a turn drew on, on its span, where the app's review reads it
#: (:mod:`auto_ontology.server.context.review`).
USED = ("source", "metrics", "context_files")


def record_used(reply: turns.Reply) -> None:
    """Put what ``reply`` drew on onto the turn's span, as ``ontology.<key>``."""
    from opentelemetry import trace

    span = trace.get_current_span()
    found = reply.metadata.get("ontology", {})
    for key in USED:
        if found.get(key):
            span.set_attribute(f"ontology.{key}", json.dumps(found[key]))


class _Minds:
    """The system's :class:`~.brain.Brain`, loaded by the first turn that
    can, and none while its model cannot be reached, which is tried again
    :data:`RELOAD_SECONDS` after it failed: turns wait for a load in line."""

    def __init__(self, directory: Path, brain: Brain | None) -> None:
        self._directory = directory
        self._brain = brain
        self._loading = asyncio.Lock()
        self._retry_at = 0.0

    async def get(self) -> Brain | None:
        async with self._loading:
            if self._brain is None and time.monotonic() >= self._retry_at:
                try:
                    self._brain = await asyncio.to_thread(Brain.load, self._directory)
                except Exception:
                    self._retry_at = time.monotonic() + RELOAD_SECONDS
                    logger.warning(
                        "The system's model is not available: the app's chat "
                        "answers this turn alone",
                        exc_info=True,
                    )
            return self._brain


class _Shown:
    """A turn's steps as spans of its trace, which the SDK shows as tool
    calls; as the SDK's own step events where tracing is off."""

    def __init__(self, provider: Any, ctx: Any, question: str) -> None:
        self._tracer = provider.get_tracer("ontology_agent") if provider else None
        self._ctx = ctx
        self._question = question
        self._spans: dict[str, Any] = {}
        self._labels: dict[str, str] = {}

    async def open(self, opened: turns.Opened) -> None:
        if self._tracer is None:
            self._labels[opened.key] = opened.label
            await self._ctx.emit_event(
                opened.label, status="running", event_id=opened.key
            )
            return
        self._spans[opened.key] = self._tracer.start_span(
            opened.node,
            attributes={
                _SPAN_KIND: "RETRIEVER" if opened.lookup else "TOOL",
                "tool.name": opened.node,
                "tool.description": opened.label,
                "input.value": turns.step_input(self._question, opened),
            },
        )

    async def close(self, closed: turns.Closed) -> None:
        if self._tracer is None:
            await self._ctx.emit_event(
                self._labels.pop(closed.key, closed.key),
                status="failed" if closed.failed else "done",
                message=closed.thought,
                data=closed.detail or None,
                event_id=closed.key,
            )
            return
        span = self._spans.pop(closed.key, None)
        if span is None:
            return
        span.set_attribute("output.value", turns.step_output(closed))
        if closed.failed:
            from opentelemetry.trace import Status, StatusCode

            span.set_status(Status(StatusCode.ERROR, closed.thought or "failed"))
        span.end()

    def end(self) -> None:
        """Close what a turn that was cut short left open."""
        for span in self._spans.values():
            span.end()
        self._spans.clear()


def build_app(
    system: str, *, engine: Engine | None = None, brain: Brain | None = None
) -> Any:
    """The ``AgentApp`` of the system ``system``: its directory's name in the
    owner's home, or the directory's absolute path."""
    from hopsworks_agents.protocol import AgentApp, AgentResponse

    directory = system_directory(system)
    chat = engine or Engine(directory)
    minds = _Minds(directory, brain)
    announce(directory)
    agent_app = AgentApp(
        name=f"{directory.name} ontology",
        description=(
            "Answers questions about the project's data from its ontology: the "
            "metrics and definitions of its semantic layer, and the documents "
            "that describe them. Answers general questions too, and says which "
            "an answer is."
        ),
        framework="langgraph",
        # No memory= here: the deployment's policy configures it.
        welcome_message="Ask a question about your data.",
        tool_events=True,
    )
    provider = getattr(agent_app, "tracer_provider", None)

    @agent_app.stream
    async def stream(request: Any, ctx: Any) -> AsyncIterator[Any]:
        if not ctx.has_subject:
            yield AgentResponse.text(_NO_MEMBER)
            return
        question = (request.text or "").strip()
        # The harness answers without the app, whose routes refuse a member
        # who may not chat.
        try:
            allowed = await chat.may_chat(ctx.subject)
        except EngineError as error:
            yield AgentResponse.text(
                str(error), metadata={"ontology": {"failed": True}}
            )
            return
        if not allowed:
            yield AgentResponse.text(_MAY_NOT_CHAT)
            return
        brain = await minds.get()
        shown = _Shown(provider, ctx, question)
        asked = {"member": ctx.subject, "thread": ctx.conversation_id, "steps": shown}
        if brain is None:
            parts = run_turn(chat, question, **asked)
        else:
            parts = think(
                brain,
                chat,
                question,
                **asked,
                show=ctx.stream_langchain,
                history=await ctx.ahistory(),
                about=await ctx.asystem_context(),
            )
        try:
            async for part in parts:
                if isinstance(part, turns.Reply):
                    record_used(part)
                    yield AgentResponse.text(
                        part.text, citations=part.citations, metadata=part.metadata
                    )
                else:
                    yield part
        finally:
            shown.end()

    return agent_app
