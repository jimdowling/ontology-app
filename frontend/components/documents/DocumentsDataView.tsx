// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useSearchParams } from 'react-router';

import { documentsApi } from '@/api/documents';
import { Button } from '@/common/Button';
import { formatDate } from '@/common/date';
import { EmptyState } from '@/common/EmptyState';
import { ConfirmModal } from '@/common/modal/ConfirmModal';
import { notify } from '@/common/notifier';
import { SkeletonRows } from '@/common/Skeleton';
import { Tab, TabList } from '@/common/Tabs';
import { AddDocumentsDialog } from '@/components/documents/AddDocumentsDialog';
import { DocumentTable, type DocumentGroup } from '@/components/documents/DocumentRows';
import { ExtractedItemsView } from '@/components/documents/ExtractedItemsView';
import { FilesView } from '@/components/documents/FilesView';
import { KindFilterControl } from '@/components/documents/KindFilterControl';
import { RemoveBar, useDocumentSelection } from '@/components/documents/RemoveDocuments';
import { Permission } from '@/enums/auth';
import { ButtonTheme, Size } from '@/enums/button';
import { AppClassificationState, DocumentsTab, FileChange, KindFilter } from '@/enums/documents';
import { EmptyStateVariant } from '@/enums/emptyState';
import { TabsVariant } from '@/enums/tabs';
import { useDocumentEntries } from '@/hooks/useDocumentEntries';
import { useKindFilter } from '@/hooks/useKindFilter';
import { useMe } from '@/hooks/useMe';
import {
	appClassificationText,
	documentsByEntry,
	entryFileCounts,
	entryFilesText,
	entryKindsLabel,
	filterByKind,
	jobErrorTitle,
	matchesKind,
} from '@/lib/documents';
import { t, tx, type TextKey } from '@/lib/i18n';
import { documentQueries } from '@/lib/queries/documents';
import type {
	DocumentSummary,
	DocumentsEntryView,
	DocumentsJob,
	EntryFileCounts,
} from '@/types/documents';

const CONFIG_FILE = 'ontology.yaml';

/** When the files waiting are read, as the job's schedule says. */
export const jobText = (job: DocumentsJob | undefined): string => {
	if (job == null || !job.exists) return t('documents.job.none');
	if (job.error) return t('documents.job.unreadable', { error: job.error });
	if (job.next_run)
		return t('documents.job.nextRun', { date: formatDate(job.next_run, 'dateTime') });
	return t('documents.job.unscheduled');
};

type EntryHeaderProps = {
	entry: DocumentsEntryView;
	counts: EntryFileCounts;
	canManage: boolean;
	onRemove: (entry: DocumentsEntryView) => void;
};

const EntryHeader = ({ entry, counts, canManage, onRemove }: EntryHeaderProps) => {
	const chips = [
		...entry.include.map((pattern) => t('documents.entry.only', { pattern })),
		...entry.exclude.map((pattern) => t('documents.entry.not', { pattern })),
	];
	return (
		<div className="space-y-2">
			<div className="flex flex-wrap items-center gap-2">
				<h3 className="min-w-0 flex-1 font-mono text-sm wrap-anywhere text-foreground">
					{entry.path}
				</h3>
				<span className="rounded-full border border-border bg-muted px-2 py-0.5 text-[11px] font-medium">
					{entryKindsLabel(entry)}
				</span>
				{canManage && (
					<Button
						theme={ButtonTheme.DangerSubtle}
						size={Size.SMALL}
						type="button"
						aria-label={t('documents.entry.removeLabel', { path: entry.path })}
						onClick={() => onRemove(entry)}
					>
						{t('common.actions.remove')}
					</Button>
				)}
			</div>
			<p className="text-xs text-muted-foreground">
				{entry.files != null && entryFilesText(entry, counts)}
				{entry.truncated && t('documents.files.listingStopped', { limit: 10000 })}
				{chips.length > 0 && ` · ${chips.join(' · ')}`}
			</p>
			{entry.app_classification != null && (
				<p
					className={`text-xs ${
						entry.app_classification.state === AppClassificationState.Unclassified
							? 'text-warning-foreground'
							: 'text-muted-foreground'
					}`}
				>
					{appClassificationText(entry.app_classification)}
				</p>
			)}
			{entry.error && (
				<p role="alert" className="text-xs text-destructive-foreground">
					{entry.error}
				</p>
			)}
		</div>
	);
};

const AvailableFiles = ({ entry }: { entry: DocumentsEntryView }) => (
	<div className="space-y-1">
		<h4 className="text-xs font-semibold text-foreground">
			{t('documents.available.title', { count: entry.available.length })}
		</h4>
		<ul
			aria-label={t('documents.available.label', { path: entry.path })}
			className="space-y-0.5"
		>
			{entry.available.map((file) => (
				<li key={file.path} className="flex items-center gap-2 text-xs">
					<span className="rounded-full border border-border px-1.5 text-[10px] text-muted-foreground">
						{file.change === FileChange.New
							? t('documents.available.new')
							: t('documents.available.changed')}
					</span>
					<span className="font-mono wrap-anywhere text-foreground">
						{file.path.startsWith(`${entry.path}/`)
							? file.path.slice(entry.path.length + 1)
							: file.path}
					</span>
				</li>
			))}
		</ul>
	</div>
);

const OrphansHeader = () => (
	<div className="space-y-1">
		<h3 className="text-sm font-semibold text-foreground">{t('documents.orphans.title')}</h3>
		<p className="text-xs text-muted-foreground">{t('documents.orphans.help')}</p>
	</div>
);

const TAB_LABEL: Record<DocumentsTab, TextKey> = {
	[DocumentsTab.Files]: 'documents.tab.files',
	[DocumentsTab.Entries]: 'documents.tab.entries',
	[DocumentsTab.Items]: 'documents.tab.items',
};

const tabOf = (value: string | null): DocumentsTab =>
	Object.values(DocumentsTab).includes(value as DocumentsTab)
		? (value as DocumentsTab)
		: DocumentsTab.Files;

/**
 * The documents of the Data section: the indexed files as folders and
 * files with the details of the one selected, each `documents` entry of
 * `ontology.yaml` with the files indexed from it and the files waiting to
 * be, and what the documents state, with its review; all under one kind
 * filter, which the URL and the browser keep. A Data owner adds files,
 * removes an entry and starts the documents job.
 */
export const DocumentsDataView = () => {
	const queryClient = useQueryClient();
	const { can } = useMe();
	const canManage = can(Permission.DocumentManage);
	const canDecide = can(Permission.CatalogEdit);
	const [searchParams, setSearchParams] = useSearchParams();
	const tab = tabOf(searchParams.get('tab'));
	const fileId = searchParams.get('file');
	const [kind, setKind] = useKindFilter({ inUrl: true });
	const [adding, setAdding] = useState(false);
	const [removing, setRemoving] = useState<DocumentsEntryView | null>(null);
	const [removeError, setRemoveError] = useState<string | null>(null);
	const [busy, setBusy] = useState(false);
	const entries = useDocumentEntries();
	const documents = useQuery(documentQueries.list());
	const selection = useDocumentSelection();

	const markedEntry = tab === DocumentsTab.Entries ? searchParams.get('entry') : null;

	const show = (next: { tab?: DocumentsTab; file?: string | null }) =>
		setSearchParams((current) => {
			const params = new URLSearchParams(current);
			if (next.tab != null) {
				params.set('tab', next.tab);
				params.delete('entry');
			}
			if (next.file !== undefined) {
				if (next.file == null) params.delete('file');
				else params.set('file', next.file);
			}
			return params;
		});

	const refresh = () => {
		void queryClient.invalidateQueries({ queryKey: ['document-entries'] });
		void queryClient.invalidateQueries({ queryKey: ['documents'] });
	};

	const indexNow = async () => {
		setBusy(true);
		const res = await documentsApi.run();
		setBusy(false);
		if (res.error || res.job == null) {
			notify.error(t('documents.job.notStarted'), res.message);
			return;
		}
		if (res.job.error) notify.error(jobErrorTitle(res.job), res.job.error);
		else if (res.job.started) notify.success(t('documents.job.started'));
		else notify.success(t('documents.job.runUnderWay'), t('documents.job.nextReadsNew'));
		refresh();
	};

	const remove = async () => {
		if (removing == null) return;
		setBusy(true);
		const res = await documentsApi.removeEntry(removing.path);
		setBusy(false);
		if (res.error) {
			setRemoveError(res.message ?? t('documents.entry.notRemoved'));
			return;
		}
		notify.success(
			t('documents.entry.removed'),
			t('documents.entry.removedDetail', { path: removing.path }),
		);
		setRemoving(null);
		setRemoveError(null);
		refresh();
	};

	const allEntries = entries.data?.entries ?? [];
	const allDocuments = documents.data ?? [];
	const chooseKind = (next: KindFilter) => {
		const opened = allDocuments.find((document) => document.id === fileId);
		setKind(next, (params) => {
			if (opened != null && !matchesKind(opened.kinds, next)) params.delete('file');
		});
	};
	const shown = filterByKind(allEntries, allDocuments, kind);
	const { groups, orphans } = documentsByEntry(shown.entries, shown.documents);
	const open = (document: DocumentSummary) =>
		show({ tab: DocumentsTab.Files, file: document.id });
	const nothing = allEntries.length === 0 && allDocuments.length === 0;
	const entryGroups: DocumentGroup[] = groups.map(({ entry, documents: owned }) => ({
		key: entry.path,
		header: (
			<EntryHeader
				entry={entry}
				counts={entryFileCounts(
					allEntries.find((other) => other.path === entry.path) ?? entry,
					allEntries,
					allDocuments,
				)}
				canManage={canManage}
				onRemove={setRemoving}
			/>
		),
		documents: owned,
		empty: t('documents.entry.noFileIndexed'),
		footer: entry.available.length > 0 ? <AvailableFiles entry={entry} /> : undefined,
		marked: entry.path === markedEntry,
	}));
	if (orphans.length > 0)
		entryGroups.push({ key: '/orphans', header: <OrphansHeader />, documents: orphans });

	return (
		<div className="w-full max-w-6xl space-y-4 px-5 py-5">
			<div className="flex flex-wrap items-start gap-3">
				<div className="min-w-0 flex-1">
					<h2 className="text-base font-semibold text-foreground">
						{t('documents.view.title')}
					</h2>
					<p className="mt-1 text-sm text-muted-foreground">
						{tx('documents.view.intro', { file: <code>{CONFIG_FILE}</code> })}
					</p>
				</div>
				{canManage && (
					<div className="flex gap-2">
						<Button
							theme={ButtonTheme.Outline}
							size={Size.SMALL}
							type="button"
							loading={busy}
							disabled={busy}
							onClick={indexNow}
						>
							{t('documents.view.indexNow')}
						</Button>
						<Button
							theme={ButtonTheme.Primary}
							size={Size.SMALL}
							type="button"
							onClick={() => setAdding(true)}
						>
							{t('documents.view.addFiles')}
						</Button>
					</div>
				)}
			</div>
			{/* h-12 and no wrapping: the Entries table's column names stick at top-12, below it. */}
			<div className="sticky top-0 z-20 -mx-5 flex h-12 items-center gap-3 overflow-x-auto bg-background px-5">
				<KindFilterControl value={kind} onChange={chooseKind} />
				<TabList label={t('documents.view.tabs')} variant={TabsVariant.Segmented}>
					{Object.values(DocumentsTab).map((value) => (
						<Tab
							key={value}
							variant={TabsVariant.Segmented}
							selected={tab === value}
							onClick={() => show({ tab: value })}
						>
							{t(TAB_LABEL[value])}
						</Tab>
					))}
				</TabList>
			</div>
			{entries.isPending || documents.isPending ? (
				<SkeletonRows rows={4} />
			) : entries.error != null || documents.error != null ? (
				<EmptyState
					variant={EmptyStateVariant.Inline}
					title={t('documents.view.loadFailed')}
					description={(entries.error ?? documents.error)?.message}
				/>
			) : (
				<>
					<p className="text-xs text-muted-foreground">{jobText(entries.data?.job)}</p>
					{canManage && tab !== DocumentsTab.Items && (
						<RemoveBar documents={allDocuments} selection={selection} />
					)}
					{tab === DocumentsTab.Items ? (
						<ExtractedItemsView
							shown={kind === KindFilter.All ? null : shown.documents}
							documents={allDocuments}
							canDecide={canDecide}
						/>
					) : nothing ? (
						<EmptyState
							variant={EmptyStateVariant.Inline}
							title={t('documents.view.empty')}
							description={
								canManage
									? t('documents.view.emptyCanManage')
									: t('documents.view.emptyReader')
							}
						/>
					) : tab === DocumentsTab.Files ? (
						<FilesView
							documents={shown.documents}
							entries={shown.entries}
							allDocuments={allDocuments}
							allEntries={allEntries}
							fileId={fileId}
							onOpenFile={(id) => {
								if (id !== fileId) show({ file: id });
							}}
							kind={kind}
							selection={canManage ? selection : undefined}
						/>
					) : (
						<>
							{groups.length === 0 && (
								<p className="text-sm text-muted-foreground">
									{t('documents.view.noEntryOfKind')}
								</p>
							)}
							{entryGroups.length > 0 && (
								<div className="rounded-lg border border-border bg-card px-4 pb-3">
									<DocumentTable
										label={t('documents.view.entriesTable')}
										groups={entryGroups}
										onOpen={open}
										headerOffset="top-12"
										selection={canManage ? selection : undefined}
									/>
								</div>
							)}
						</>
					)}
				</>
			)}
			<AddDocumentsDialog open={adding} onClose={() => setAdding(false)} />
			<ConfirmModal
				open={removing != null}
				title={t('documents.entry.removeTitle')}
				message={t('documents.entry.removeMessage', { path: removing?.path ?? '' })}
				confirmLabel={t('common.actions.remove')}
				onConfirm={remove}
				onCancel={() => {
					setRemoving(null);
					setRemoveError(null);
				}}
				confirming={busy}
				error={removeError}
			/>
		</div>
	);
};
