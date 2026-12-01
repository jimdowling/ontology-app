# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""What compile writes back to the feature groups (plan D44).

A feature with no description takes its column's, which compile generated or
a person wrote in the app; a feature group with no description takes the
description of the Term its table represents. A description in Hopsworks is
never overwritten: it is what ingest reads next time. Hopsworks refuses the
change of a feature group that misses a mandatory tag; that one is logged and
skipped.
"""

from __future__ import annotations

import logging
from typing import Any

from auto_ontology.hopsworks.mount import cut

logger = logging.getLogger(__name__)


def write_back(database_name: str, store: Any = None) -> tuple[int, int]:
    """Fill the empty descriptions of the feature groups of
    ``database_name`` and of their features; returns how many feature groups
    were changed and how many refused. Never raises."""
    from auto_ontology.catalog.store.schemas import feature_group_tables
    from auto_ontology.dal.datasources import fetch_columns_for_table
    from auto_ontology.dal.terms import fetch_terms_and_attributes_for_table

    written = refused = 0
    try:
        if store is None:
            from auto_ontology.hopsworks.feature_groups import configured_feature_store

            store = configured_feature_store()
        tables = feature_group_tables(database_name)
    except Exception:
        logger.exception("Could not read the feature groups to describe")
        return written, refused
    for table in tables:
        name, version = table["feature_group"], int(table["feature_group_version"])
        try:
            info = store.feature_group(name, version)
            if info is None:
                continue
            columns = {
                column["column_name"]: column.get("description")
                for column in (fetch_columns_for_table(table["table_id"]) or {}).get(
                    "columns"
                )
                or ()
            }
            features = {
                feature.name: text
                for feature in info.features
                if not feature.description and (text := cut(columns.get(feature.name)))
            }
            description = None
            if not info.description:
                terms, _ = fetch_terms_and_attributes_for_table(table["table_id"])
                described = sorted(
                    (term["name"], term["description"])
                    for term in terms
                    if term.get("description")
                )
                description = cut(described[0][1]) if described else None
            if not features and not description:
                continue
            store.write_descriptions(name, version, description, features)
            written += 1
        except Exception as err:
            refused += 1
            if "mandatory" in str(err).lower():
                logger.warning(
                    "%s misses a mandatory tag: its descriptions were not written",
                    name,
                )
            else:
                logger.exception("Could not write the descriptions of %s", name)
    if written or refused:
        logger.info(
            "Described %d feature group(s) in Hopsworks; %d refused", written, refused
        )
    return written, refused
