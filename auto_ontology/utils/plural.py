# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""A count and its noun, as the web UI's ``lib/plural.ts`` writes them."""

from __future__ import annotations


def plural(count: int, one: str, many: str | None = None) -> str:
    """``count`` with ``one`` for 1 and ``many`` (``one`` and an s unless
    given) for any other count, with thousands separated: ``1 file``,
    ``0 files``, ``1,200 files``."""
    return f"{count:,} {one if count == 1 else many or f'{one}s'}"
