// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useEffect, useRef } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';

import { documentQueries } from '@/lib/queries/documents';

/**
 * The documents entries with the documents job, read as
 * `documentQueries.entries` says. When a read shows that the run under way
 * has ended, the documents, their count and what they state are read again.
 */
export const useDocumentEntries = () => {
	const queryClient = useQueryClient();
	const entries = useQuery(documentQueries.entries());
	const running = entries.data?.job?.running === true;
	const wasRunning = useRef(running);
	useEffect(() => {
		if (wasRunning.current && !running)
			for (const key of [
				'documents',
				'document-items',
				'document-graph',
				'document-processes',
			])
				void queryClient.invalidateQueries({ queryKey: [key] });
		wasRunning.current = running;
	}, [running, queryClient]);
	return entries;
};
