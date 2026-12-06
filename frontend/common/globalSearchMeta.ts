// SPDX-FileCopyrightText: Copyright (c) 2024-2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { IconName } from '@/common/icons';
import { SearchObjectType } from '@/enums/search';
import { t, type TextKey } from '@/lib/i18n';
import type { GlobalSearchItem } from '@/types/search';

const VIEW_TABLE_TYPES = new Set(['view', 'materialized view']);

export const isViewTableType = (tableType: string | null | undefined): boolean =>
	VIEW_TABLE_TYPES.has((tableType ?? '').toLowerCase());

/**
 * The hit types a tag can be applied to, as `TAGGABLE_SEARCH_TYPES` in
 * `auto_ontology/server/rules/service.py` lists them.
 *
 * Raw `type` rather than the tab a hit is shown under: a view arrives as a
 * `Table` whose `table_type` says so and is labelled as one, which is why
 * `View` is deliberately absent. Databases and Schemas are containers a tag is
 * not applied to, and an analysis has no tag column at all.
 */
const TAGGABLE_SEARCH_TYPES = new Set<SearchObjectType>([
	SearchObjectType.Term,
	SearchObjectType.Table,
	SearchObjectType.Column,
	SearchObjectType.Attribute,
]);

/**
 * Whether a rule saved over a search would put its tags on this hit.
 *
 * Mirrors `_taggable_targets`: a kind that cannot carry a tag is dropped, and
 * so is a hit with no id, because a label needs something to point at. `id` is
 * typed as a string, but the search normalises a missing one to null rather
 * than leaving the row out.
 */
export const isTaggableSearchHit = (item: GlobalSearchItem): boolean =>
	TAGGABLE_SEARCH_TYPES.has(item.type) && Boolean(item.id);

/** UI type for a hit. Graph labels pass through; Table + view table_type → View. */
export const searchObjectTypeFromHit = (
	item: Pick<GlobalSearchItem, 'type' | 'table_type'>,
): SearchObjectType => {
	if (item.type === SearchObjectType.Table && isViewTableType(item.table_type)) {
		return SearchObjectType.View;
	}
	return item.type;
};

const SEARCH_TYPE_LABEL: Record<SearchObjectType, TextKey> = {
	[SearchObjectType.Term]: 'common.searchType.term',
	[SearchObjectType.Attribute]: 'common.searchType.attribute',
	[SearchObjectType.Analysis]: 'common.searchType.analysis',
	[SearchObjectType.Db]: 'common.searchType.database',
	[SearchObjectType.Schema]: 'common.searchType.schema',
	[SearchObjectType.Table]: 'common.searchType.table',
	[SearchObjectType.View]: 'common.searchType.view',
	[SearchObjectType.Column]: 'common.searchType.column',
	[SearchObjectType.Tag]: 'common.searchType.tag',
};

const SEARCH_TYPE_TAB_LABEL: Record<SearchObjectType, TextKey> = {
	[SearchObjectType.Term]: 'common.searchTypeTab.terms',
	[SearchObjectType.Attribute]: 'common.searchTypeTab.attributes',
	[SearchObjectType.Analysis]: 'common.searchTypeTab.analyses',
	[SearchObjectType.Db]: 'common.searchTypeTab.databases',
	[SearchObjectType.Schema]: 'common.searchTypeTab.schemas',
	[SearchObjectType.Table]: 'common.searchTypeTab.tables',
	[SearchObjectType.View]: 'common.searchTypeTab.views',
	[SearchObjectType.Column]: 'common.searchTypeTab.columns',
	[SearchObjectType.Tag]: 'common.searchTypeTab.tags',
};

const labelOf = (labels: Record<string, TextKey>, type: string): string => {
	const key = labels[type];
	return key == null ? type : t(key);
};

/** The name of one hit of `type`; a type this app does not know is shown as it came. */
export const searchTypeLabel = (type: string): string => labelOf(SEARCH_TYPE_LABEL, type);

/** The name of the tab of the hits of `type`; a type this app does not know is shown as it came. */
export const searchTypeTabLabel = (type: string): string => labelOf(SEARCH_TYPE_TAB_LABEL, type);

export const SEARCH_TYPE_ICON: Record<SearchObjectType, IconName> = {
	[SearchObjectType.Term]: IconName.Terms,
	[SearchObjectType.Attribute]: IconName.Key,
	[SearchObjectType.Analysis]: IconName.ChartBar,
	[SearchObjectType.Db]: IconName.Database,
	[SearchObjectType.Schema]: IconName.Schema,
	[SearchObjectType.Table]: IconName.Table,
	[SearchObjectType.View]: IconName.View,
	[SearchObjectType.Column]: IconName.Column,
	[SearchObjectType.Tag]: IconName.Tag,
};

export const SEARCH_TYPE_TAB_ORDER: SearchObjectType[] = [
	SearchObjectType.Term,
	SearchObjectType.Attribute,
	SearchObjectType.Analysis,
	SearchObjectType.Db,
	SearchObjectType.Schema,
	SearchObjectType.Table,
	SearchObjectType.View,
	SearchObjectType.Column,
	SearchObjectType.Tag,
];
