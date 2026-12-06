// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { useQuery } from '@tanstack/react-query';

import { sourcesApi } from '@/api/sources';
import { EmptyState } from '@/common/EmptyState';
import { SkeletonRows } from '@/common/Skeleton';
import { Table } from '@/common/Table';
import { EmptyStateVariant } from '@/enums/emptyState';
import { t, tx } from '@/lib/i18n';
import type { Source, SourceSelection } from '@/types/sources';
import type { TableColumn } from '@/types/table';

/** The file a system's sources are set in, named as it is. */
const CONFIG_FILE = 'ontology.yaml';

const withExcept = (selection: string, exclude: string[] | undefined): string =>
	exclude?.length
		? t('settings.sources.except', { selection, names: exclude.join(', ') })
		: selection;

/** The `ontology.yaml` entry that selected a schema, in a line. */
const describeSelection = (selection: SourceSelection): string => {
	if ('data_source' in selection) {
		const tables = withExcept(
			selection.tables === 'all'
				? t('settings.sources.allTables')
				: t('settings.sources.tables', { names: selection.tables.join(', ') }),
			selection.exclude,
		);
		return selection.database == null
			? t('settings.sources.dataSource', { name: selection.data_source, tables })
			: t('settings.sources.dataSourceInDatabase', {
					name: selection.data_source,
					database: selection.database,
					tables,
				});
	}
	const groups = withExcept(
		selection.feature_groups === 'all'
			? t('settings.sources.allFeatureGroups')
			: t('settings.sources.featureGroups', {
					names: selection.feature_groups
						.map((group) =>
							t('settings.sources.featureGroupVersion', {
								name: group.name,
								version: String(group.version),
							}),
						)
						.join(', '),
				}),
		selection.exclude,
	);
	return selection.implied_by
		? t('settings.sources.impliedBy', { selection: groups, name: selection.implied_by })
		: groups;
};

const readSources = async (): Promise<Source[]> => {
	const res = await sourcesApi.list();
	if (res.error) throw new Error(res.message ?? t('settings.sources.loadFailed'));
	return res;
};

const columns = (): TableColumn<Source>[] => [
	{
		key: 'database',
		header: t('settings.sources.database'),
		truncate: true,
		cell: (source) => source.database_name,
	},
	{
		key: 'schema',
		header: t('settings.sources.schema'),
		truncate: true,
		className: 'font-mono text-xs',
		cell: (source) => source.schema,
	},
	{
		key: 'tables',
		header: t('settings.sources.tablesHeader'),
		width: 'w-24',
		cell: (source) => source.tables,
	},
	{
		key: 'selection',
		header: t('settings.sources.selectedBy'),
		truncate: true,
		cell: (source) => describeSelection(source.source),
	},
];

export const SourcesSettingsPage = () => {
	const {
		data: sources,
		error,
		isPending,
	} = useQuery({
		queryKey: ['sources'],
		queryFn: readSources,
	});

	return (
		<main className="min-h-0 min-w-0 flex-1 overflow-y-auto px-5 py-5">
			<div className="w-full max-w-5xl space-y-4">
				<div>
					<h2 className="text-base font-semibold text-foreground">
						{t('settings.sources.title')}
					</h2>
					<p className="mt-1 text-sm text-muted-foreground">
						{tx('settings.sources.intro', { file: <code>{CONFIG_FILE}</code> })}
					</p>
				</div>

				{isPending ? (
					<SkeletonRows rows={4} />
				) : error != null ? (
					<EmptyState
						variant={EmptyStateVariant.Inline}
						title={t('settings.sources.loadError')}
						description={error.message}
					/>
				) : (
					<Table
						columns={columns()}
						rows={sources ?? []}
						rowKey={(source) => `${source.database_name}|${source.schema}`}
						emptyMessage={t('settings.sources.empty')}
					/>
				)}
			</div>
		</main>
	);
};
