// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

// The rows of a chat answer from one of the app's graph queries
// (`auto_ontology/retrieval/semantic_chat/graph_queries.py`): each names an
// item of the ontology by its `type` (a label) and `id`, and a table, column,
// schema or database also by `focus`, its path in the catalog.

import { catalogPathFromFocusId } from '@/lib/data/data-catalog-path';
import { documentHref } from '@/lib/documents';
import type { TableRow } from '@/lib/parseSqlResponse';
import { tagPath } from '@/pages/settings/tags/tags-path';
import type { ChatMessage } from '@/types/chat';

/** The columns of a graph answer's rows that name its items for links, not shown. */
export const GRAPH_LINK_COLUMNS = ['id', 'focus'];

/** Where the app shows an item a graph answer's row names; null for one no page shows. */
export const graphItemHref = (row: TableRow): string | null => {
	const id = row.id;
	if (!id) return null;
	switch (row.type) {
		case 'Term':
			return `/terms?focus=${encodeURIComponent(id)}`;
		case 'Process':
		case 'Step':
			return '/exploration?view=processes';
		case 'Role':
		case 'System':
		case 'BusinessRule':
			return `/exploration?semanticId=${encodeURIComponent(id)}`;
		case 'Document':
			return documentHref(id);
		case 'Database':
		case 'Schema':
		case 'Table':
		case 'Column':
			return row.focus ? catalogPathFromFocusId(row.focus) : null;
		case 'Tag':
			return tagPath(id);
		default:
			return null;
	}
};

/**
 * Whether `messages[index]`, a Message 2, shows the rows of a graph query: the
 * answer before it is a graph answer, or shows one's rows again.
 */
export const showsGraphItems = (messages: ChatMessage[], index: number): boolean => {
	const answer = messages[index - 1];
	return answer?.role === 'assistant' && answer.semanticQuery?.graph != null;
};
