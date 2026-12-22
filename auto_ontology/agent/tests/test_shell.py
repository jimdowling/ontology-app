# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path

import pytest

from auto_ontology.agent import shell
from auto_ontology.agent.shell import Shell


def _shell(directory: Path, seconds: int = 20) -> Shell:
    return Shell(directory, seconds=seconds, most_seconds=seconds)


def _gone(pid: int) -> bool:
    for _ in range(100):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        # A killed orphan is a zombie until whoever adopted it reaps it.
        if Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] == "Z":
            return True
        time.sleep(0.05)
    return False


def _pid(file: Path) -> int:
    return int(file.read_text())


def test_a_command_answers_what_it_prints_and_its_exit_code(tmp_path: Path) -> None:
    found = asyncio.run(_shell(tmp_path).aexecute("pwd; echo no >&2; exit 3"))

    assert found.output == f"{tmp_path}\nno\n\nExit code: 3"
    assert (found.exit_code, found.truncated) == (3, False)
    assert asyncio.run(_shell(tmp_path).aexecute("true")).output == "<no output>"


def test_a_command_past_its_time_ends_with_what_it_started(tmp_path: Path) -> None:
    command = "echo before; sleep 60 & echo $! > child; wait"

    found = asyncio.run(_shell(tmp_path, seconds=1).aexecute(command, timeout=3600))

    assert found.exit_code == 124
    assert found.output == "before\n\nThe command was stopped after 1 seconds."
    assert _gone(_pid(tmp_path / "child"))


def test_the_command_of_a_cancelled_turn_ends(tmp_path: Path) -> None:
    child = tmp_path / "child"

    async def run() -> None:
        turn = asyncio.create_task(
            _shell(tmp_path).aexecute("sleep 60 & echo $! > child; wait")
        )
        while not (child.exists() and child.read_text().strip()):
            await asyncio.sleep(0.02)
        turn.cancel()
        with pytest.raises(asyncio.CancelledError):
            await turn

    asyncio.run(run())

    assert _gone(_pid(child))


def test_output_past_the_limit_is_dropped_not_held(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(shell, "OUTPUT_BYTES", 10)

    found = asyncio.run(
        _shell(tmp_path).aexecute("head -c 1000000 /dev/zero | tr '\\0' x")
    )

    assert found.truncated
    assert found.output == (
        "x" * 10 + "\n\n... The output's last 999990 bytes are left out."
    )
