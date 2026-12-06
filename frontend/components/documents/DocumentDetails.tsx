// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { useState, type ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router';

import { documentsApi } from '@/api/documents';
import { Button } from '@/common/Button';
import { CHECKBOX_CLASS } from '@/common/fieldClasses';
import { formatDate } from '@/common/date';
import { Icon, IconName } from '@/common/icons';
import { notify } from '@/common/notifier';
import { SkeletonRows } from '@/common/Skeleton';
import { DOCUMENT_TIME, StateBadge } from '@/components/documents/DocumentRows';
import { ReviewStateChip } from '@/components/documents/ReviewStateChip';
import { Permission } from '@/enums/auth';
import { ButtonTheme, Size } from '@/enums/button';
import {
	AppClassificationState,
	DocumentKind,
	DocumentsTab,
	KindFilter,
	ReviewState,
} from '@/enums/documents';
import { useMe } from '@/hooks/useMe';
import {
	appClassificationText,
	documentsHref,
	extractionNote,
	fileName,
	itemTitle,
	kindsLabel,
} from '@/lib/documents';
import { plural } from '@/lib/plural';
import { documentQueries } from '@/lib/queries/documents';
import type { DocumentItem, DocumentSummary, DocumentsEntryView } from '@/types/documents';

const KIND_LABEL: Record<DocumentKind, string> = {
	[DocumentKind.Glossary]: 'Glossary',
	[DocumentKind.Guide]: 'Guide',
	[DocumentKind.Other]: 'Other',
};

/** `other` stands alone: choosing it clears the others, and choosing another clears it. */
const withKind = (current: string[], kind: string, checked: boolean): string[] => {
	if (!checked) return current.filter((other) => other !== kind);
	if (kind === DocumentKind.Other) return [kind];
	return [...current.filter((other) => other !== DocumentKind.Other), kind];
};

const pagesText = (document: DocumentSummary): string | null => {
	if (document.pages == null) return null;
	if (document.pages === 0) return 'No pages';
	return [
		plural(document.pages, 'page'),
		`${document.pages_with_text ?? 0} with text`,
		`${document.pages_scanned ?? 0} scanned`,
		`${document.pages_skipped ?? 0} skipped`,
		`${document.pages_failed ?? 0} failed`,
	].join(' · ');
};

/** A file without pages, or one whose pages all have text or were scanned, has nothing to scan. */
const hasPagesToScan = (document: DocumentSummary): boolean =>
	document.pages !== 0 && !(document.pages_skipped === 0 && document.pages_failed === 0);

const statementsText = (items: DocumentSummary['items']): string =>
	[ReviewState.Extracted, ReviewState.Certified, ReviewState.Rejected]
		.filter((state) => items[state] != null)
		.map((state) => `${items[state]} ${state}`)
		.join(' · ');

/** What a document states, by kind, in the order the panel lists them. */
const STATEMENT_GROUPS: { label: string; kinds: string[] }[] = [
	{ label: 'Terms', kinds: ['Term'] },
	{ label: 'Acronyms', kinds: ['Acronym'] },
	{ label: 'Is a', kinds: ['IS_A'] },
	{ label: 'Part of', kinds: ['PART_OF'] },
	{ label: 'Processes', kinds: ['Process'] },
	{ label: 'Steps', kinds: ['Step'] },
	{ label: 'Roles', kinds: ['Role'] },
	{ label: 'Systems', kinds: ['System'] },
	{ label: 'Business rules', kinds: ['BusinessRule'] },
	{
		label: 'Other relationships',
		kinds: ['RELATED_TO', 'PERFORMS', 'USES', 'ABOUT', 'SAME_AS'],
	},
	{ label: 'Added to Terms', kinds: ['addition'] },
];

const semanticNode = (id: string | null | undefined): string | null =>
	id ? `/exploration?semanticId=${encodeURIComponent(id)}` : null;

/**
 * Where the app shows a statement: a Term on the Terms page, a hierarchy in
 * the Taxonomy view, a process and its steps in the Processes view, the
 * other nodes and relationships on the Semantic layer. Null for an acronym,
 * which no page shows on its own.
 */
export const statementHref = (item: DocumentItem): string | null => {
	switch (item.kind) {
		case 'Term':
			return `/terms?focus=${encodeURIComponent(item.id)}`;
		case 'addition':
			return item.target?.id ? `/terms?focus=${encodeURIComponent(item.target.id)}` : null;
		case 'IS_A':
		case 'PART_OF':
			return '/exploration?view=taxonomy';
		case 'Process':
		case 'Step':
		case 'PERFORMS':
		case 'USES':
			return '/exploration?view=processes';
		case 'Role':
		case 'System':
		case 'BusinessRule':
			return semanticNode(item.id);
		case 'RELATED_TO':
		case 'SAME_AS':
		case 'ABOUT':
			return semanticNode(item.source?.id);
		default:
			return null;
	}
};

const LINK_CLASS =
	'font-medium text-primary-strong underline-offset-2 hover:underline focus-visible:underline outline-none';

type KindsEditorProps = {
	document: DocumentSummary;
	onSaved: (document: DocumentSummary) => void;
};

const KindsEditor = ({ document, onSaved }: KindsEditorProps) => {
	const [kinds, setKinds] = useState<string[]>(document.kinds);
	const [busy, setBusy] = useState(false);
	const [error, setError] = useState<string | null>(null);
	const changed =
		kinds.length !== document.kinds.length ||
		kinds.some((kind) => !document.kinds.includes(kind));

	const save = async (next: string[] | null) => {
		setBusy(true);
		const res = await documentsApi.setKinds(document.id, next);
		setBusy(false);
		if (res.error || res.data == null) {
			setError(res.message ?? 'The kinds were not saved.');
			return;
		}
		setError(null);
		setKinds(res.data.kinds);
		onSaved(res.data);
		notify.success(
			'Kinds saved',
			`The next documents job reads ${res.data.name ?? 'the document'} as set.`,
		);
	};

	return (
		<div className="space-y-1">
			<div role="group" aria-label="Read as" className="flex flex-wrap items-center gap-3">
				{Object.values(DocumentKind).map((kind) => (
					<label
						key={kind}
						className="flex cursor-pointer items-center gap-1.5 text-foreground"
					>
						<input
							type="checkbox"
							checked={kinds.includes(kind)}
							disabled={busy}
							onChange={(event) =>
								setKinds((current) => withKind(current, kind, event.target.checked))
							}
							className={CHECKBOX_CLASS}
						/>
						{KIND_LABEL[kind]}
					</label>
				))}
				<Button
					theme={ButtonTheme.Soft}
					size={Size.SMALL}
					type="button"
					disabled={busy || !changed}
					aria-label={`Save the kinds of ${document.name ?? document.path}`}
					onClick={() => save(kinds)}
				>
					Save kinds
				</Button>
				{document.kinds_set_by != null && (
					<Button
						theme={ButtonTheme.Minimal}
						size={Size.SMALL}
						type="button"
						disabled={busy}
						onClick={() => save(null)}
					>
						Use the entry&apos;s kinds
					</Button>
				)}
			</div>
			{error && (
				<p role="alert" className="text-xs text-destructive-foreground">
					{error}
				</p>
			)}
		</div>
	);
};

const Field = ({ label, children }: { label: string; children: ReactNode }) => (
	<>
		<dt className="text-muted-foreground">{label}</dt>
		<dd className="min-w-0 wrap-anywhere text-foreground">{children}</dd>
	</>
);

const Statements = ({ documentId }: { documentId: string }) => {
	const query = { document_id: documentId };
	const { data, error, isPending } = useQuery({
		queryKey: ['document-items', query],
		queryFn: async (): Promise<DocumentItem[]> => {
			const res = await documentsApi.items(query);
			if (res.error) throw new Error(res.message ?? 'Failed to load what it states.');
			return res.data ?? [];
		},
	});
	if (isPending) return <SkeletonRows rows={2} />;
	if (error != null)
		return (
			<p role="alert" className="text-xs text-destructive-foreground">
				{error.message}
			</p>
		);
	const groups = STATEMENT_GROUPS.map((group) => ({
		...group,
		items: (data ?? []).filter((item) => group.kinds.includes(item.kind)),
	})).filter((group) => group.items.length > 0);
	if (groups.length === 0)
		return <p className="text-xs text-muted-foreground">It states nothing in the ontology.</p>;
	return (
		<ul aria-label="What it states" className="space-y-1">
			{groups.map((group) => (
				<li key={group.label}>
					<details className="group rounded-md border border-border">
						<summary className="flex cursor-pointer items-center gap-2 px-2 py-1 text-xs font-medium text-foreground">
							<Icon
								name={IconName.ChevronRight}
								className="size-3.5 shrink-0 text-muted-foreground transition-transform group-open:rotate-90"
							/>
							{group.label}
							<span className="text-muted-foreground tabular-nums">
								{group.items.length}
							</span>
						</summary>
						<ul
							aria-label={group.label}
							className="space-y-1 border-t border-border px-2 py-1.5"
						>
							{group.items.map((item) => {
								const href = statementHref(item);
								const title = itemTitle(item) || item.id;
								return (
									<li
										key={`${item.kind}-${item.id}`}
										className="flex flex-wrap items-center gap-2 text-xs"
									>
										{href != null ? (
											<Link to={href} className={LINK_CLASS}>
												{title}
											</Link>
										) : (
											<span className="text-foreground">{title}</span>
										)}
										<ReviewStateChip state={item.state} />
									</li>
								);
							})}
						</ul>
					</details>
				</li>
			))}
		</ul>
	);
};

type DocumentDetailsProps = {
	document: DocumentSummary;
	/** The entry that owns it; null when none does. */
	entry: DocumentsEntryView | null;
	/** The kind filter its links to Data > Documents keep. */
	kind?: KindFilter;
	onClose?: () => void;
};

/**
 * One indexed file: where it is, its entry, how far it got into the
 * ontology and what it states there, each statement linking to where it is
 * shown; and, for a member who may, its kinds and a scan of its pages.
 */
export const DocumentDetails = ({ document, entry, kind, onClose }: DocumentDetailsProps) => {
	const queryClient = useQueryClient();
	const { can } = useMe();
	const canDecide = can(Permission.CatalogEdit);
	const [busy, setBusy] = useState(false);
	const [refusal, setRefusal] = useState<string | null>(null);
	const name = document.name ?? fileName(document.path);
	const pages = pagesText(document);
	const statements = statementsText(document.items);

	const changed = (next: DocumentSummary) =>
		queryClient.setQueryData(documentQueries.list().queryKey, (current) =>
			current?.map((other) => (other.id === next.id ? next : other)),
		);

	const askForAScan = async () => {
		setBusy(true);
		const res = await documentsApi.scan(document.id);
		setBusy(false);
		if (res.error || res.data == null) {
			setRefusal(res.message ?? 'The scan was not asked for.');
			return;
		}
		setRefusal(null);
		changed(res.data);
		notify.success('Scan asked for', `The next documents job scans ${name}.`);
	};

	return (
		<section aria-label={`Details of ${name}`} className="min-w-0 space-y-3 text-xs">
			<header className="flex items-start gap-2">
				<div className="min-w-0 flex-1 space-y-1">
					<h3 className="text-sm font-semibold wrap-anywhere text-foreground">{name}</h3>
					<p className="font-mono text-[11px] wrap-anywhere text-muted-foreground">
						{document.path}
					</p>
				</div>
				{onClose != null && (
					<Button
						theme={ButtonTheme.IconNeutral}
						size={Size.SMALL}
						iconOnly
						type="button"
						aria-label={`Close the details of ${name}`}
						onClick={onClose}
					>
						<Icon name={IconName.Close} />
					</Button>
				)}
			</header>
			{document.link && (
				<a
					href={document.link}
					target="_blank"
					rel="noopener noreferrer"
					className={`inline-flex items-center gap-1 ${LINK_CLASS}`}
				>
					Open in the file browser
					<Icon name={IconName.ExternalLink} className="size-3 shrink-0" />
				</a>
			)}
			<dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-3 gap-y-1">
				<Field label="Read as">
					{canDecide ? (
						<KindsEditor
							key={document.kinds.join(',')}
							document={document}
							onSaved={changed}
						/>
					) : (
						kindsLabel(document.kinds)
					)}
				</Field>
				<Field label="Entry">
					{entry != null ? (
						<Link
							to={documentsHref({
								tab: DocumentsTab.Entries,
								kind,
								entry: entry.path,
							})}
							className={`font-mono ${LINK_CLASS}`}
						>
							{entry.path}
						</Link>
					) : (
						'In no entry; the next documents run takes it out'
					)}
				</Field>
				{document.state != null && (
					<Field label="State">
						<StateBadge state={document.state} />
					</Field>
				)}
				{pages != null && <Field label="Pages">{pages}</Field>}
				{document.passages != null && <Field label="Passages">{document.passages}</Field>}
				<Field label="Extracted">
					{document.extracted_at
						? `${formatDate(document.extracted_at, DOCUMENT_TIME)}, extraction version ${document.extraction_version ?? '?'}`
						: extractionNote(document)}
				</Field>
				{document.read_at != null && (
					<Field label="Read">{formatDate(document.read_at, DOCUMENT_TIME)}</Field>
				)}
				<Field label="Scan">
					{document.scan_requested
						? `Asked for by ${document.scan_requested_by ?? 'someone'}${
								document.scan_requested_at
									? ` on ${formatDate(document.scan_requested_at, DOCUMENT_TIME)}`
									: ''
							}; the next documents run reads the pages without text`
						: 'Not asked for'}
				</Field>
				{statements !== '' && <Field label="Statements">{statements}</Field>}
			</dl>
			{document.kinds_set_by != null && (
				<p className="text-muted-foreground">
					Kinds set by {document.kinds_set_by}; the next documents run extracts it again.
				</p>
			)}
			{document.app_classification != null && (
				<p
					className={
						document.app_classification.state === AppClassificationState.Unclassified
							? 'text-warning-foreground'
							: 'text-muted-foreground'
					}
				>
					{appClassificationText(document.app_classification)}
				</p>
			)}
			{document.error && (
				<p className="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-destructive-foreground">
					{document.error}
				</p>
			)}
			{canDecide && (hasPagesToScan(document) || refusal != null) && (
				<div className="space-y-2 border-t border-border pt-2">
					{hasPagesToScan(document) && (
						<div className="flex flex-wrap items-center gap-2">
							<Button
								theme={ButtonTheme.Outline}
								size={Size.SMALL}
								type="button"
								disabled={busy || document.scan_requested}
								aria-label={`Ask for a scan of ${name}`}
								onClick={askForAScan}
							>
								Ask for a scan
							</Button>
							<span className="text-muted-foreground">
								Reads its pages without text with the vision model; a page is
								scanned once.
							</span>
						</div>
					)}
					{refusal && (
						<p
							role="alert"
							className="rounded-lg border border-warning/40 bg-warning/10 px-3 py-2 text-warning-foreground"
						>
							{refusal}
						</p>
					)}
				</div>
			)}
			<div className="space-y-1.5 border-t border-border pt-2">
				<h4 className="text-xs font-semibold text-foreground">What it gave the ontology</h4>
				<Statements documentId={document.id} />
			</div>
		</section>
	);
};
