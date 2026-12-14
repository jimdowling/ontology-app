// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { requests } from './requests';
import type {
	AvailableFeatureGroup,
	AvailableTables,
	IngestJob,
	Source,
	SourceEntry,
	SourcesWritten,
} from '@/types/sources';

export const sourcesApi = {
	list: () => requests.get<Source[]>('sources'),
	/** The databases a data source lists and, of `database` or its only one, the tables. */
	tables: (dataSource: string, database?: string) =>
		requests.get<AvailableTables>('sources/available/tables', {
			data_source: dataSource,
			database,
		}),
	featureGroups: () =>
		requests.get<{ feature_groups: AvailableFeatureGroup[] }>(
			'sources/available/feature-groups',
		),
	add: (entry: SourceEntry) => requests.post<SourcesWritten>('sources', entry),
	/** Replaces the entry of the source `entry` names. */
	change: (entry: SourceEntry) => requests.put<SourcesWritten>('sources', entry),
	remove: (schema: string) =>
		requests.delete<SourcesWritten>(`sources?schema=${encodeURIComponent(schema)}`),
	ingest: () => requests.post<{ ingest: IngestJob }>('sources/ingest'),
};
