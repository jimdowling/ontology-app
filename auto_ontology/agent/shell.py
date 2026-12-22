# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The agent's shell, whose commands end with their time or their turn.

Every member's turns share the agent's pod. deepagents 0.7.32, which the
agent's image has, stops only the shell of a command past its time, leaves the
command of a cancelled turn running, and holds all a command prints in memory.
"""

from __future__ import annotations

import asyncio
import os
import signal
from pathlib import Path

from deepagents.backends import LocalShellBackend
from deepagents.backends.protocol import ExecuteResponse

#: Bytes of a command's output that are kept; the rest is read and dropped.
OUTPUT_BYTES = 100_000
_CHUNK = 65_536
#: The exit code of a command past its time, as ``timeout`` has it.
_TIMED_OUT = 124


def _kill(process: asyncio.subprocess.Process) -> None:
    """End the command and what it started: it leads its own process group."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


class Shell(LocalShellBackend):
    """A shell in ``directory`` with the pod's environment. A command runs for
    ``seconds`` unless the model gives it another time, and for
    ``most_seconds`` at most."""

    def __init__(self, directory: Path, *, seconds: int, most_seconds: int) -> None:
        super().__init__(
            root_dir=directory, virtual_mode=True, inherit_env=True, timeout=seconds
        )
        self._seconds = seconds
        self._most_seconds = most_seconds

    async def aexecute(
        self,
        command: str,
        *,
        timeout: int | None = None,  # noqa: ASYNC109
    ) -> ExecuteResponse:
        """What ``command`` prints, errors included, and its exit code."""
        seconds = min(timeout or self._seconds, self._most_seconds)
        try:
            process = await asyncio.create_subprocess_shell(
                command,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                cwd=self.cwd,
                start_new_session=True,
            )
        except (OSError, ValueError) as error:
            return ExecuteResponse(
                output=f"The command did not start: {error}", exit_code=1
            )
        kept = bytearray()
        dropped = 0

        async def read() -> None:
            nonlocal dropped
            while chunk := await process.stdout.read(_CHUNK):
                room = OUTPUT_BYTES - len(kept)
                kept.extend(chunk[:room])
                dropped += len(chunk) - len(chunk[:room])
            await process.wait()

        timed_out = False
        try:
            async with asyncio.timeout(seconds):
                await read()
        except TimeoutError:
            timed_out = True
        finally:
            # Also when the turn is cancelled. A command that ended by itself
            # may have left one in the background, which is let run.
            if process.returncode is None or timed_out:
                _kill(process)
                await asyncio.shield(process.wait())
        parts = [kept.decode("utf-8", errors="replace").rstrip()]
        if dropped:
            parts.append(f"... The output's last {dropped} bytes are left out.")
        if timed_out:
            parts.append(f"The command was stopped after {seconds} seconds.")
        elif process.returncode:
            parts.append(f"Exit code: {process.returncode}")
        return ExecuteResponse(
            output="\n\n".join(filter(None, parts)) or "<no output>",
            exit_code=_TIMED_OUT if timed_out else process.returncode,
            truncated=bool(dropped),
        )
