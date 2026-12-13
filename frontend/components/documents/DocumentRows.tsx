// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useEffect, useRef, type ReactNode } from 'react';

import { formatDate } from '@/common/date';
import { Icon, IconName } from '@/common/icons';
import { Tooltip } from '@/common/Tooltip';
import { RemovalCheckbox, type DocumentSelection } from '@/components/documents/RemoveDocuments';
import { DocumentState } from '@/enums/documents';
import { extractionNote, fileName, kindsLabel } from '@/lib/documents';
import { formatNumber, t, type TextKey } from '@/lib/i18n';
import type { DocumentSummary } from '@/types/documents';

const STATE_LABEL: Record<DocumentState, TextKey> = {
	[DocumentState.Indexed]: 'documents.state.indexed',
	[DocumentState.Pending]: 'documents.state.pending',
	[DocumentState.Failed]: 'documents.state.failed',
	[DocumentState.Removing]: 'documents.state.removing',
	[DocumentState.Deleting]: 'documents.state.deleting',
	[DocumentState.Deleted]: 'documents.state.deleted',
};

const STATE_CLASS: Record<DocumentState, string> = {
	[DocumentState.Indexed]: 'border-primary/30 bg-primary/10 text-primary-strong',
	[DocumentState.Pending]: 'border-border bg-muted text-foreground',
	[DocumentState.Failed]: 'border-destructive/30 bg-destructive/10 text-destructive-foreground',
	[DocumentState.Removing]: 'border-warning/40 bg-warning/10 text-warning-foreground',
	[DocumentState.Deleting]: 'border-warning/40 bg-warning/10 text-warning-foreground',
	[DocumentState.Deleted]: 'border-border bg-muted text-muted-foreground',
};

export const StateBadge = ({ state }: { state: DocumentState | null | undefined }) =>
	state == null ? null : (
		<span
			className={`rounded-full border px-2 py-0.5 text-[11px] font-medium whitespace-nowrap ${STATE_CLASS[state]}`}
		>
			{t(STATE_LABEL[state])}
		</span>
	);

type FileCellProps = {
	document: DocumentSummary;
	selected: boolean;
	onOpen?: (document: DocumentSummary) => void;
};

const FileCell = ({ document, selected, onOpen }: FileCellProps) => {
	const name = document.name ?? fileName(document.path);
	return (
		<>
			<span className="inline-flex items-center gap-1">
				{onOpen != null ? (
					<button
						type="button"
						aria-pressed={selected}
						onClick={() => onOpen(document)}
						className="rounded-sm text-left font-medium text-primary-strong underline-offset-2 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50 aria-pressed:underline"
					>
						{name}
					</button>
				) : (
					<span className="font-medium text-foreground">{name}</span>
				)}
				{document.link && (
					<a
						href={document.link}
						target="_blank"
						rel="noopener noreferrer"
						aria-label={t('documents.file.openNamedInFileBrowser', { name })}
						title={t('documents.file.openInFileBrowser')}
						className="rounded-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
					>
						<Icon name={IconName.ExternalLink} className="size-3 shrink-0" />
					</a>
				)}
			</span>
			<span className="block font-mono text-[11px] text-muted-foreground">
				{document.path}
			</span>
		</>
	);
};

/** When a file was extracted, or a dash whose tooltip says why there is no date. */
const ExtractedCell = ({ document }: { document: DocumentSummary }) => {
	if (document.extracted_at)
		return t('documents.rows.extractedVersion', {
			date: formatDate(document.extracted_at, 'dateTime'),
			version: String(document.extraction_version ?? '?'),
		});
	const note = extractionNote(document);
	return (
		<Tooltip content={note}>
			{/* relative holds the absolute sr-only note inside the list that scrolls; placed
			    against the page, the notes made the page itself scroll. */}
			<span className="relative cursor-help text-muted-foreground">
				<span aria-hidden>–</span>
				<span className="sr-only">{note}</span>
			</span>
		</Tooltip>
	);
};

/** Files under a header row of their own, as an entry and the files indexed from it. */
export type DocumentGroup = {
	key: string;
	header: ReactNode;
	documents: DocumentSummary[];
	/** Said in place of the files when there are none. */
	empty?: ReactNode;
	/** Under the files, across the columns. */
	footer?: ReactNode;
	/** Scrolled to and marked, as the entry a file's details link to. */
	marked?: boolean;
};

const COLUMNS = 6;

type DocumentTableProps = {
	label: string;
	groups: DocumentGroup[];
	/** Opens a file's details from its name. */
	onOpen?: (document: DocumentSummary) => void;
	/** The file whose details are open. */
	selectedId?: string | null;
	/** Where the column names stick, a `top-*` class: below a bar that sticks above the table. */
	headerOffset?: string;
	/** The files chosen for removal: a checkbox per file, for a member who may remove them. */
	selection?: DocumentSelection;
};

/**
 * The files of every group in one table, so that their columns line up from
 * one group to the next: name and path, kind, state, pages, passages and
 * extraction, the column names staying in view as the list scrolls.
 */
export const DocumentTable = ({
	label,
	groups,
	onOpen,
	selectedId = null,
	headerOffset = 'top-0',
	selection,
}: DocumentTableProps) => {
	const columns = COLUMNS + (selection != null ? 1 : 0);
	const marked = groups.find((group) => group.marked)?.key ?? null;
	const bodies = useRef(new Map<string, HTMLTableSectionElement>());
	useEffect(() => {
		if (marked != null) bodies.current.get(marked)?.scrollIntoView?.({ block: 'center' });
	}, [marked]);
	return (
		<table aria-label={label} className="w-full text-left text-xs">
			<thead className={`sticky ${headerOffset} z-10 bg-card text-muted-foreground`}>
				<tr>
					{selection != null && (
						<th className="w-6 py-1 pr-2 font-medium">
							<span className="sr-only">{t('documents.table.select')}</span>
						</th>
					)}
					<th className="py-1 pr-3 font-medium">{t('documents.table.file')}</th>
					<th className="py-1 pr-3 font-medium">{t('documents.table.kind')}</th>
					<th className="py-1 pr-3 font-medium">{t('documents.table.state')}</th>
					<th className="py-1 pr-3 font-medium">{t('documents.table.pages')}</th>
					<th className="py-1 pr-3 font-medium">{t('documents.table.passages')}</th>
					<th className="py-1 font-medium">{t('documents.table.extracted')}</th>
				</tr>
			</thead>
			{groups.map((group) => (
				<tbody
					key={group.key}
					ref={(element) => {
						if (element != null) bodies.current.set(group.key, element);
						else bodies.current.delete(group.key);
					}}
					aria-current={group.marked ? 'true' : undefined}
					className={`border-t border-border ${group.marked ? 'bg-primary/10' : ''}`}
				>
					<tr>
						<th scope="rowgroup" colSpan={columns} className="pt-3 pb-1.5 font-normal">
							{group.header}
						</th>
					</tr>
					{group.documents.length === 0 && group.empty != null && (
						<tr>
							<td colSpan={columns} className="pb-3 text-muted-foreground">
								{group.empty}
							</td>
						</tr>
					)}
					{group.documents.map((document) => (
						<tr
							key={document.id}
							className={`border-t border-border align-top ${
								document.id === selectedId ? 'bg-muted' : ''
							}`}
						>
							{selection != null && (
								<td className="py-1 pr-2">
									<RemovalCheckbox document={document} selection={selection} />
								</td>
							)}
							<td className="py-1 pr-3 wrap-anywhere">
								<FileCell
									document={document}
									selected={document.id === selectedId}
									onOpen={onOpen}
								/>
								{document.error && (
									<span className="block text-destructive-foreground">
										{document.error}
									</span>
								)}
								{selection?.selected.has(document.id) &&
									selection.failed.has(document.id) && (
										<span className="block text-destructive-foreground">
											{t('documents.rows.notRemoved', {
												reason: selection.failed.get(document.id) ?? '',
											})}
										</span>
									)}
							</td>
							<td className="py-1 pr-3">{kindsLabel(document.kinds)}</td>
							<td className="py-1 pr-3">
								<StateBadge state={document.state} />
							</td>
							<td className="py-1 pr-3 tabular-nums">
								{document.pages != null ? formatNumber(document.pages) : ''}
							</td>
							<td className="py-1 pr-3 tabular-nums">
								{document.passages != null ? formatNumber(document.passages) : ''}
							</td>
							<td className="py-1 tabular-nums">
								<ExtractedCell document={document} />
							</td>
						</tr>
					))}
					{group.footer != null && (
						<tr>
							<td colSpan={columns} className="pt-1 pb-3">
								{group.footer}
							</td>
						</tr>
					)}
				</tbody>
			))}
		</table>
	);
};
