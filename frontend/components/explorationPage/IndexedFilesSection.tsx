// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useId, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router';

import { Icon, IconName } from '@/common/icons';
import { SkeletonRows } from '@/common/Skeleton';
import { DocumentDetails } from '@/components/documents/DocumentDetails';
import { DocumentTable, type DocumentGroup } from '@/components/documents/DocumentRows';
import { KindFilterControl } from '@/components/documents/KindFilterControl';
import { RemoveBar, useDocumentSelection } from '@/components/documents/RemoveDocuments';
import { Permission } from '@/enums/auth';
import type { KindFilter } from '@/enums/documents';
import { useDocumentEntries } from '@/hooks/useDocumentEntries';
import { useKindFilter } from '@/hooks/useKindFilter';
import { useMe } from '@/hooks/useMe';
import { useRememberedFlag } from '@/hooks/useRememberedFlag';
import {
	DOCUMENTS_VIEW,
	documentsByEntry,
	documentsHref,
	entryKindsLabel,
	filterByKind,
	indexedCount,
	matchesKind,
} from '@/lib/documents';
import { documentQueries } from '@/lib/queries/documents';
import type { DocumentSummary, DocumentsEntryView } from '@/types/documents';

export const FILES_OPEN_KEY = 'ontology.exploration.files.open';

const LINK_CLASS =
	'font-medium text-primary-strong underline underline-offset-2 hover:text-foreground';

const GROUP_HEADING_CLASS = 'flex flex-wrap items-center gap-2';

const entryGroup = ({
	entry,
	documents,
}: {
	entry: DocumentsEntryView;
	documents: DocumentSummary[];
}): DocumentGroup => ({
	key: entry.path,
	header: (
		<>
			<div className={GROUP_HEADING_CLASS}>
				<h3 className="min-w-0 font-mono text-xs font-semibold wrap-anywhere text-foreground">
					{entry.path}
				</h3>
				<span className="rounded-full border border-border bg-muted px-2 py-0.5 text-[11px] font-medium">
					{entryKindsLabel(entry)}
				</span>
			</div>
			{entry.error && (
				<p className="mt-1 text-xs text-destructive-foreground">{entry.error}</p>
			)}
		</>
	),
	documents,
	empty: 'No file of it is indexed yet.',
});

const ORPHANS_HEADER = (
	<div className={GROUP_HEADING_CLASS}>
		<h3 className="text-xs font-semibold text-foreground">In no entry</h3>
		<span className="text-xs text-muted-foreground">
			The next documents run takes these out.
		</span>
	</div>
);

/**
 * The files the system's documents entries have indexed, under the Data
 * view's graph: grouped by entry, from the reads Data > Documents makes, to
 * which it links for adding and indexing files, under the kind filter of
 * Data > Documents, which the browser remembers and its links there carry;
 * a file's name opens its details beside the list. Collapsible; open or
 * closed is remembered by the browser.
 */
export const IndexedFilesSection = () => {
	const bodyId = useId();
	const { can } = useMe();
	const [open, toggle] = useRememberedFlag(FILES_OPEN_KEY, () => true);
	// The Exploration page writes its own URL as the graph is explored, so the filter is not in it.
	const [kind, setKind] = useKindFilter({ inUrl: false });
	const [openedId, setOpenedId] = useState<string | null>(null);
	const entries = useDocumentEntries();
	const documents = useQuery(documentQueries.list());
	const canManage = can(Permission.DocumentManage);
	const selection = useDocumentSelection();

	const loaded = entries.data != null && documents.data != null;
	const failed = entries.error ?? documents.error;
	const allEntries = entries.data?.entries ?? [];
	const shown = filterByKind(allEntries, documents.data ?? [], kind);
	const { groups, orphans } = documentsByEntry(shown.entries, shown.documents);
	const count = indexedCount([...groups.flatMap((group) => group.documents), ...orphans]);
	const nothing = loaded && allEntries.length === 0 && orphans.length === 0;
	const tableGroups = groups.map(entryGroup);
	if (orphans.length > 0)
		tableGroups.push({ key: '/orphans', header: ORPHANS_HEADER, documents: orphans });
	const opened = documents.data?.find((document) => document.id === openedId) ?? null;
	const openDocument = (document: DocumentSummary) =>
		setOpenedId((current) => (current === document.id ? null : document.id));
	const chooseKind = (next: KindFilter) => {
		setKind(next);
		if (opened != null && !matchesKind(opened.kinds, next)) setOpenedId(null);
	};

	return (
		<section
			aria-label="Indexed files"
			className={`flex shrink-0 flex-col border-t border-border bg-card ${
				open && !nothing && failed == null ? 'h-[35%]' : ''
			}`}
		>
			<header className="flex min-h-10 shrink-0 flex-wrap items-center gap-3 px-4 py-1">
				<h2 className="min-w-0">
					<button
						type="button"
						aria-expanded={open}
						aria-controls={bodyId}
						onClick={toggle}
						className="inline-flex items-center gap-1.5 rounded-md text-sm font-semibold text-foreground outline-none hover:text-primary-strong focus-visible:ring-3 focus-visible:ring-ring/50"
					>
						<Icon
							name={open ? IconName.ChevronDown : IconName.ChevronRight}
							className="size-4 shrink-0 text-muted-foreground"
						/>
						{loaded ? `Indexed files (${count})` : 'Indexed files'}
					</button>
				</h2>
				<div className="ml-auto flex items-center gap-3">
					{open && <KindFilterControl value={kind} onChange={chooseKind} />}
					<Link to={documentsHref({ kind })} className={`text-xs ${LINK_CLASS}`}>
						Manage documents
					</Link>
				</div>
			</header>
			{open && (
				<div id={bodyId} className="flex min-h-0 flex-1">
					<div className="min-h-0 min-w-0 flex-1 overflow-y-auto px-4 pb-3">
						{failed != null ? (
							<p role="alert" className="text-xs text-destructive-foreground">
								Could not load the indexed files: {failed.message}
							</p>
						) : !loaded ? (
							<SkeletonRows rows={2} />
						) : (
							<>
								{allEntries.length === 0 && (
									<p className="text-xs text-muted-foreground">
										No documents are configured yet;{' '}
										{canManage
											? 'add files for indexing in '
											: 'a Data owner adds files for indexing in '}
										<Link to={DOCUMENTS_VIEW} className={LINK_CLASS}>
											Data &gt; Documents
										</Link>
										.
									</p>
								)}
								{!nothing && groups.length + orphans.length === 0 && (
									<p className="text-xs text-muted-foreground">
										No file of this kind is indexed.
									</p>
								)}
								{canManage && (
									<RemoveBar
										documents={documents.data ?? []}
										selection={selection}
									/>
								)}
								{tableGroups.length > 0 && (
									<DocumentTable
										label="Indexed files by entry"
										groups={tableGroups}
										onOpen={openDocument}
										selectedId={openedId}
										selection={canManage ? selection : undefined}
									/>
								)}
							</>
						)}
					</div>
					{opened != null && (
						<aside className="min-h-0 w-[26rem] shrink-0 overflow-y-auto border-l border-border px-4 py-3">
							<DocumentDetails
								key={opened.id}
								document={opened}
								entry={
									allEntries.find((entry) =>
										entry.document_ids.includes(opened.id),
									) ?? null
								}
								kind={kind}
								onClose={() => setOpenedId(null)}
							/>
						</aside>
					)}
				</div>
			)}
		</section>
	);
};
