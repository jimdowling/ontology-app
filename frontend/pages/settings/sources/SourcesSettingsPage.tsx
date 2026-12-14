// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';

import { sourcesApi } from '@/api/sources';
import { Badge } from '@/common/Badge';
import { Button } from '@/common/Button';
import { EmptyState } from '@/common/EmptyState';
import { Icon, IconName } from '@/common/icons';
import { ConfirmModal } from '@/common/modal';
import { SkeletonRows } from '@/common/Skeleton';
import { Table } from '@/common/Table';
import { Toast } from '@/common/Toast';
import { Permission } from '@/enums/auth';
import { BadgeVariant } from '@/enums/badge';
import { ButtonTheme, Size } from '@/enums/button';
import { EmptyStateVariant } from '@/enums/emptyState';
import { ToastVariant } from '@/enums/toast';
import { useMe } from '@/hooks/useMe';
import { t, tx, type TextKey } from '@/lib/i18n';
import type {
	IngestJob,
	Source,
	SourceSelection,
	SourceState,
	SourcesWritten,
} from '@/types/sources';
import type { TableColumn } from '@/types/table';
import { SourceDialog } from './SourceDialog';
import { CONFIG_FILE, FEATURE_GROUPS_SCHEMA, RemovalConsequences } from './sourceTexts';

const SOURCES_KEY = ['sources'] as const;
/** While a change waits for the ingest job, whose run takes minutes. */
export const PENDING_POLL_MS = 10_000;

const STATE_TEXT: Record<SourceState, TextKey> = {
	ingested: 'settings.sources.state.ingested',
	added: 'settings.sources.state.added',
	changed: 'settings.sources.state.changed',
	removed: 'settings.sources.state.removed',
};

type Notice = { message: string; variant: ToastVariant };

const withExcept = (selection: string, exclude: string[] | undefined): string =>
	exclude?.length
		? t('settings.sources.except', { selection, names: exclude.join(', ') })
		: selection;

/** An `ontology.yaml` entry, in a line. */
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

/** What a change did, and what became of the ingest run that takes it in. */
const ingestNotice = (done: string, ingest: IngestJob): Notice => {
	if (ingest.error != null)
		return {
			message: `${done} ${t('settings.sources.ingestNotStarted', { reason: ingest.error })}`,
			variant: ToastVariant.Error,
		};
	if (!ingest.started)
		return {
			message: `${done} ${t('settings.sources.ingestWaits')}`,
			variant: ToastVariant.Info,
		};
	return {
		message: `${done} ${t('settings.sources.ingestStarted')}`,
		variant: ToastVariant.Success,
	};
};

/** The feature groups a data source over the project's online database stands for. */
const impliedBy = (sources: Source[], schema: string): Source[] =>
	sources.filter(
		(source) =>
			source.configured == null &&
			'feature_groups' in source.source &&
			source.source.implied_by === schema,
	);

type Actions = {
	/** The only source `ontology.yaml` names, which is not removed. */
	only: boolean;
	onChange: (source: Source) => void;
	onRemove: (source: Source) => void;
};

const columns = (actions: Actions | null): TableColumn<Source>[] => [
	{
		key: 'database',
		header: t('settings.sources.database'),
		truncate: true,
		cell: (source) => source.database_name ?? '',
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
		width: 'w-20',
		cell: (source) => source.tables,
	},
	{
		key: 'selection',
		header: t('settings.sources.selectedBy'),
		truncate: true,
		cell: (source) => describeSelection(source.configured ?? source.source),
	},
	{
		key: 'status',
		header: t('settings.sources.status'),
		width: 'w-52',
		cell: (source) => (
			<Badge
				variant={source.state === 'ingested' ? BadgeVariant.Success : BadgeVariant.Notice}
			>
				{t(STATE_TEXT[source.state])}
			</Badge>
		),
	},
	...(actions == null
		? []
		: [
				{
					key: 'actions',
					header: '',
					width: 'w-24',
					cell: (source: Source) =>
						source.configured != null && (
							<div className="flex justify-end gap-1">
								<Button
									theme={ButtonTheme.IconNeutral}
									size={Size.SMALL}
									iconOnly
									onClick={() => actions.onChange(source)}
									aria-label={t('settings.sources.changeTablesOf', {
										name: source.schema,
									})}
								>
									<Icon name={IconName.Pencil} className="size-4" />
								</Button>
								<Button
									theme={ButtonTheme.IconDanger}
									size={Size.SMALL}
									iconOnly
									disabled={actions.only}
									onClick={() => actions.onRemove(source)}
									aria-label={t('settings.sources.removeNamed', {
										name: source.schema,
									})}
									title={
										actions.only ? t('settings.sources.onlySource') : undefined
									}
								>
									<Icon name={IconName.Trash} className="size-4" />
								</Button>
							</div>
						),
				},
			]),
];

export const SourcesSettingsPage = () => {
	const { can } = useMe();
	const canManage = can(Permission.ConnectionManage);
	const queryClient = useQueryClient();
	const {
		data: sources,
		error,
		isPending,
	} = useQuery({
		queryKey: SOURCES_KEY,
		queryFn: readSources,
		refetchInterval: (query) =>
			query.state.data?.some((source) => source.state !== 'ingested')
				? PENDING_POLL_MS
				: false,
	});
	// `undefined`: closed; `null`: adding a source; a source: changing its tables.
	const [editing, setEditing] = useState<Source | null | undefined>(undefined);
	const [removing, setRemoving] = useState<Source | null>(null);
	const [removeBusy, setRemoveBusy] = useState(false);
	const [removeError, setRemoveError] = useState<string | null>(null);
	const [ingesting, setIngesting] = useState(false);
	const [notice, setNotice] = useState<Notice | null>(null);

	const rows = sources ?? [];
	const configured = rows.filter((source) => source.configured != null);
	const pending = rows.filter((source) => source.state !== 'ingested').length;
	const implied = removing == null ? [] : impliedBy(rows, removing.schema);
	const impliedTables = implied.reduce((total, source) => total + source.tables, 0);

	// Exact: the dialog's listings share the key's prefix, and each asks Hopsworks again.
	const refresh = () => queryClient.invalidateQueries({ queryKey: SOURCES_KEY, exact: true });

	const saved = (name: string, written: SourcesWritten) => {
		const done =
			editing == null
				? t('settings.sources.addedToast', { name })
				: t('settings.sources.changedToast', { name });
		setEditing(undefined);
		setNotice(ingestNotice(done, written.ingest));
		void refresh();
	};

	const remove = async () => {
		if (removing == null) return;
		setRemoveBusy(true);
		setRemoveError(null);
		const res = await sourcesApi.remove(removing.schema);
		setRemoveBusy(false);
		if (res.error) {
			setRemoveError(res.message ?? t('settings.sources.removeFailed'));
			return;
		}
		setNotice(
			ingestNotice(t('settings.sources.removedToast', { name: removing.schema }), res.ingest),
		);
		setRemoving(null);
		void refresh();
	};

	const runIngest = async () => {
		setIngesting(true);
		const res = await sourcesApi.ingest();
		setIngesting(false);
		if (res.error) {
			setNotice({
				message: res.message ?? t('settings.sources.ingestFailed'),
				variant: ToastVariant.Error,
			});
			return;
		}
		const { ingest } = res;
		if (ingest.error != null)
			setNotice({
				message: t('settings.sources.ingestNotStarted', { reason: ingest.error }),
				variant: ToastVariant.Error,
			});
		else if (ingest.started)
			setNotice({
				message: t('settings.sources.ingestStarted'),
				variant: ToastVariant.Success,
			});
		else
			setNotice({
				message: t('settings.sources.ingestRunning'),
				variant: ToastVariant.Info,
			});
		void refresh();
	};

	return (
		<main className="min-h-0 min-w-0 flex-1 overflow-y-auto px-5 py-5">
			<div className="w-full max-w-5xl space-y-4">
				<div className="flex items-start justify-between gap-4">
					<div>
						<h2 className="text-base font-semibold text-foreground">
							{t('settings.sources.title')}
						</h2>
						<p className="mt-1 text-sm text-muted-foreground">
							{tx('settings.sources.intro', { file: <code>{CONFIG_FILE}</code> })}
						</p>
					</div>
					{canManage && sources != null && (
						<Button
							theme={ButtonTheme.Primary}
							size={Size.REGULAR}
							onClick={() => setEditing(null)}
						>
							<Icon name={IconName.Plus} className="size-4" />
							{t('settings.sources.add')}
						</Button>
					)}
				</div>

				{pending > 0 && (
					<div
						role="status"
						className="flex items-center justify-between gap-4 rounded-lg border border-warning/30 bg-warning/10 px-4 py-3"
					>
						<p className="text-sm text-warning-foreground">
							{t('settings.sources.pending', { count: pending })}
						</p>
						{canManage && (
							<Button
								theme={ButtonTheme.Secondary}
								size={Size.REGULAR}
								onClick={runIngest}
								loading={ingesting}
							>
								{t('settings.sources.runIngest')}
							</Button>
						)}
					</div>
				)}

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
						columns={columns(
							canManage
								? {
										only: configured.length <= 1,
										onChange: setEditing,
										onRemove: (source) => {
											setRemoveError(null);
											setRemoving(source);
										},
									}
								: null,
						)}
						rows={rows}
						rowKey={(source) => `${source.database_name}|${source.schema}`}
						emptyMessage={t('settings.sources.empty')}
					/>
				)}
			</div>

			{editing !== undefined && (
				<SourceDialog
					source={editing}
					featureGroupsTaken={configured.some(
						(source) => source.schema === FEATURE_GROUPS_SCHEMA,
					)}
					onClose={() => setEditing(undefined)}
					onSaved={saved}
				/>
			)}

			<ConfirmModal
				open={removing != null}
				title={t('settings.sources.removeConfirm.title', { name: removing?.schema ?? '' })}
				message={
					removing != null && (
						<div className="space-y-2">
							{removing.tables + impliedTables === 0 ? (
								<p>
									{tx('settings.sources.removeConfirm.notIngested', {
										name: removing.schema,
										file: <code>{CONFIG_FILE}</code>,
									})}
								</p>
							) : (
								<>
									<p>
										{tx('settings.sources.removeConfirm.catalog', {
											count: removing.tables,
											name: removing.schema,
											file: <code>{CONFIG_FILE}</code>,
										})}
									</p>
									{implied.length > 0 && (
										<p>
											{t('settings.sources.removeConfirm.implied', {
												count: impliedTables,
												schema: FEATURE_GROUPS_SCHEMA,
											})}
										</p>
									)}
									<p>{t('settings.sources.removeConfirm.terms')}</p>
									<RemovalConsequences />
								</>
							)}
						</div>
					)
				}
				confirmLabel={t('settings.sources.remove')}
				onConfirm={remove}
				onCancel={() => setRemoving(null)}
				confirming={removeBusy}
				error={removeError}
				className="w-full max-w-lg"
			/>

			<Toast
				open={notice != null}
				message={notice?.message ?? ''}
				variant={notice?.variant ?? ToastVariant.Info}
				onClose={() => setNotice(null)}
			/>
		</main>
	);
};
