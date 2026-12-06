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
import {
	DOCUMENT_TIME,
	DocumentTable,
	type DocumentGroup,
} from '@/components/documents/DocumentRows';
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
import { documentQueries } from '@/lib/queries/documents';
import type {
	DocumentSummary,
	DocumentsEntryView,
	DocumentsJob,
	EntryFileCounts,
} from '@/types/documents';

/** When the files waiting are read, as the job's schedule says. */
export const jobText = (job: DocumentsJob | undefined): string => {
	if (job == null || !job.exists)
		return 'The system has no documents job yet; adding files or Index now makes one.';
	if (job.error) return `The documents job cannot be read: ${job.error}`;
	if (job.next_run)
		return `The documents job reads new and changed files at its next run, ${formatDate(job.next_run, DOCUMENT_TIME)}, or now with Index now.`;
	return 'The documents job is not scheduled: new and changed files are read when it is started.';
};

type EntryHeaderProps = {
	entry: DocumentsEntryView;
	counts: EntryFileCounts;
	canManage: boolean;
	onRemove: (entry: DocumentsEntryView) => void;
};

const EntryHeader = ({ entry, counts, canManage, onRemove }: EntryHeaderProps) => {
	const chips = [
		...entry.include.map((pattern) => `only ${pattern}`),
		...entry.exclude.map((pattern) => `not ${pattern}`),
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
						aria-label={`Remove ${entry.path}`}
						onClick={() => onRemove(entry)}
					>
						Remove
					</Button>
				)}
			</div>
			<p className="text-xs text-muted-foreground">
				{entry.files != null && entryFilesText(entry, counts)}
				{entry.truncated && '; the listing stopped at 10,000 files'}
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
			Available for indexing ({entry.available.length})
		</h4>
		<ul aria-label={`Available for indexing in ${entry.path}`} className="space-y-0.5">
			{entry.available.map((file) => (
				<li key={file.path} className="flex items-center gap-2 text-xs">
					<span className="rounded-full border border-border px-1.5 text-[10px] text-muted-foreground">
						{file.change === FileChange.New ? 'New' : 'Changed'}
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

const ORPHANS_HEADER = (
	<div className="space-y-1">
		<h3 className="text-sm font-semibold text-foreground">In no entry</h3>
		<p className="text-xs text-muted-foreground">
			The next documents run takes these out of the search and the ontology.
		</p>
	</div>
);

const TAB_LABEL: Record<DocumentsTab, string> = {
	[DocumentsTab.Files]: 'Files',
	[DocumentsTab.Entries]: 'Entries',
	[DocumentsTab.Items]: 'Extracted items',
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
			notify.error('The documents job did not start', res.message);
			return;
		}
		if (res.job.error) notify.error(jobErrorTitle(res.job), res.job.error);
		else if (res.job.started) notify.success('The documents job started');
		else notify.success('A documents run is under way', 'The next one reads what is new.');
		refresh();
	};

	const remove = async () => {
		if (removing == null) return;
		setBusy(true);
		const res = await documentsApi.removeEntry(removing.path);
		setBusy(false);
		if (res.error) {
			setRemoveError(res.message ?? 'The entry was not removed.');
			return;
		}
		notify.success('Entry removed', `The next documents run takes ${removing.path} out.`);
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
		empty: 'No file of it is indexed yet.',
		footer: entry.available.length > 0 ? <AvailableFiles entry={entry} /> : undefined,
		marked: entry.path === markedEntry,
	}));
	if (orphans.length > 0)
		entryGroups.push({ key: '/orphans', header: ORPHANS_HEADER, documents: orphans });

	return (
		<div className="w-full max-w-6xl space-y-4 px-5 py-5">
			<div className="flex flex-wrap items-start gap-3">
				<div className="min-w-0 flex-1">
					<h2 className="text-base font-semibold text-foreground">Documents</h2>
					<p className="mt-1 text-sm text-muted-foreground">
						The files of the system&apos;s documents entries, set in its{' '}
						<code>ontology.yaml</code>. Every file is indexed for search; glossaries and
						guides are also read for terms, processes, roles and rules, which are used
						at once, with their citation, until a person certifies or rejects them.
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
							Index now
						</Button>
						<Button
							theme={ButtonTheme.Primary}
							size={Size.SMALL}
							type="button"
							onClick={() => setAdding(true)}
						>
							Add files for indexing
						</Button>
					</div>
				)}
			</div>
			{/* h-12 and no wrapping: the Entries table's column names stick at top-12, below it. */}
			<div className="sticky top-0 z-20 -mx-5 flex h-12 items-center gap-3 overflow-x-auto bg-background px-5">
				<KindFilterControl value={kind} onChange={chooseKind} />
				<TabList label="Documents views" variant={TabsVariant.Segmented}>
					{Object.values(DocumentsTab).map((value) => (
						<Tab
							key={value}
							variant={TabsVariant.Segmented}
							selected={tab === value}
							onClick={() => show({ tab: value })}
						>
							{TAB_LABEL[value]}
						</Tab>
					))}
				</TabList>
			</div>
			{entries.isPending || documents.isPending ? (
				<SkeletonRows rows={4} />
			) : entries.error != null || documents.error != null ? (
				<EmptyState
					variant={EmptyStateVariant.Inline}
					title="Could not load the documents"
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
							title="No documents yet"
							description={
								canManage
									? 'Add files for indexing to have them searched and read into the ontology.'
									: 'A Data owner adds the files to index.'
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
									No entry holds a file of this kind.
								</p>
							)}
							{entryGroups.length > 0 && (
								<div className="rounded-lg border border-border bg-card px-4 pb-3">
									<DocumentTable
										label="Documents entries"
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
				title="Remove the entry"
				message={`The next documents run takes the passages and statements of the files of ${removing?.path ?? ''} out, unless another entry covers them.`}
				confirmLabel="Remove"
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
