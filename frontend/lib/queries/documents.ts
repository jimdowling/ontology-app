// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { queryOptions } from '@tanstack/react-query';

import { documentsApi } from '@/api/documents';
import type { DocumentSummary } from '@/types/documents';
import { t } from '@/lib/i18n';

const readEntries = async () => {
	const res = await documentsApi.entries();
	if (res.error || res.data == null)
		throw new Error(res.message ?? t('common.queries.entriesLoadFailed'));
	return { entries: res.data, job: res.job };
};

const readDocuments = async (): Promise<DocumentSummary[]> => {
	const res = await documentsApi.list();
	if (res.error) throw new Error(res.message ?? t('common.queries.documentsLoadFailed'));
	return res.data ?? [];
};

const readIndexedCount = async (): Promise<number | null> => {
	const res = await documentsApi.indexedCount();
	if (res.error || res.data == null)
		throw new Error(res.message ?? t('common.queries.documentsCountFailed'));
	return res.data.indexed;
};

/** How often the entries are read while a documents run is under way. */
export const DOCUMENTS_RUN_POLL_MS = 5_000;

/**
 * The system's `documents` entries with the documents job, its documents, and
 * how many of them are indexed. The count's key is under the list's, so what
 * refreshes the list refreshes it. The entries and the list are read again
 * whenever the page is shown again, since `ontology.yaml` and the files are
 * changed outside the app too, and the entries every few seconds while a run
 * is under way, which tells the view when it ends.
 */
export const documentQueries = {
	entries: () =>
		queryOptions({
			queryKey: ['document-entries'],
			queryFn: readEntries,
			refetchOnWindowFocus: 'always',
			refetchInterval: (query) =>
				query.state.data?.job?.running ? DOCUMENTS_RUN_POLL_MS : false,
		}),
	list: () =>
		queryOptions({
			queryKey: ['documents'],
			queryFn: readDocuments,
			refetchOnWindowFocus: 'always',
		}),
	indexedCount: () =>
		queryOptions({ queryKey: ['documents', 'indexed-count'], queryFn: readIndexedCount }),
};
