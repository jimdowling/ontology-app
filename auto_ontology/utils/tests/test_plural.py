# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from auto_ontology.utils.plural import plural


def test_a_count_takes_the_singular_only_for_one() -> None:
    assert plural(1, "member") == "1 member"
    assert plural(0, "member") == "0 members"
    assert plural(1_200, "row") == "1,200 rows"
    assert plural(2, "statement of documents", "statements of documents") == (
        "2 statements of documents"
    )
