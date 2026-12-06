// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { queryOptions } from '@tanstack/react-query';

import { documentsApi } from '@/api/documents';
import type { DocumentSummary } from '@/types/documents';

const readEntries = async () => {
	const res = await documentsApi.entries();
	if (res.error || res.data == null)
		throw new Error(res.message ?? 'Failed to load the documents entries.');
	return { entries: res.data, job: res.job };
};

const readDocuments = async (): Promise<DocumentSummary[]> => {
	const res = await documentsApi.list();
	if (res.error) throw new Error(res.message ?? 'Failed to load documents.');
	return res.data ?? [];
};

const readIndexedCount = async (): Promise<number | null> => {
	const res = await documentsApi.indexedCount();
	if (res.error || res.data == null)
		throw new Error(res.message ?? 'Failed to count the documents.');
	return res.data.indexed;
};

/**
 * The system's `documents` entries with the documents job, its documents, and
 * how many of them are indexed. The count's key is under the list's, so what
 * refreshes the list refreshes it.
 */
export const documentQueries = {
	entries: () => queryOptions({ queryKey: ['document-entries'], queryFn: readEntries }),
	list: () => queryOptions({ queryKey: ['documents'], queryFn: readDocuments }),
	indexedCount: () =>
		queryOptions({ queryKey: ['documents', 'indexed-count'], queryFn: readIndexedCount }),
};
