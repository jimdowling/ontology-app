// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import {
	AppClassificationState,
	DocumentClass,
	DocumentKind,
	DocumentState,
	DocumentsTab,
	FileChange,
	KindFilter,
} from '@/enums/documents';
import { plural } from '@/lib/plural';
import type {
	AppClassification,
	DocumentItem,
	DocumentSummary,
	DocumentsEntryView,
	DocumentsJob,
	EntryFileCounts,
} from '@/types/documents';

/** How each kind of statement is named on screen. */
export const ITEM_KIND_LABEL: Record<string, string> = {
	Term: 'Term',
	Acronym: 'Acronym',
	Role: 'Role',
	System: 'System',
	Process: 'Process',
	Step: 'Step',
	BusinessRule: 'Business rule',
	IS_A: 'Is a',
	PART_OF: 'Part of',
	RELATED_TO: 'Related to',
	PERFORMS: 'Performs',
	USES: 'Uses',
	ABOUT: 'About',
	SAME_AS: 'Same as',
	addition: 'Added to',
	Document: 'Document',
	Table: 'Table',
	Column: 'Column',
	Schema: 'Schema',
};

export const itemKindLabel = (kind: string | null | undefined): string =>
	kind == null ? '' : (ITEM_KIND_LABEL[kind] ?? kind);

/** The file name of a project-relative path. */
export const fileName = (path: string | null | undefined): string =>
	path == null ? '' : (path.split('/').pop() ?? path);

type Place = {
	page?: number | null;
	heading?: string | null;
	sheet?: string | null;
	cell_range?: string | null;
};

/** Where in its file a passage is: its page, heading path, and sheet and cells. */
export const passagePlace = ({ page, heading, sheet, cell_range }: Place): string =>
	[
		page != null ? `page ${page}` : null,
		heading || null,
		sheet ? (cell_range ? `sheet ${sheet}, cells ${cell_range}` : `sheet ${sheet}`) : null,
	]
		.filter(Boolean)
		.join(' · ');

/** A statement in a line: a node's name, or what a relationship or addition says. */
export const itemTitle = (item: DocumentItem): string => {
	const source = item.source?.name ?? '';
	const target = item.target?.name ?? '';
	switch (item.kind) {
		case 'IS_A':
			return `${source} is a kind of ${target}`;
		case 'PART_OF':
			return `${source} is part of ${target}`;
		case 'RELATED_TO':
			return `${source} ${item.name ?? 'is related to'} ${target}`;
		case 'PERFORMS':
			return `${source} performs: ${target}`;
		case 'USES':
			return `${source} uses ${target}`;
		case 'ABOUT':
			return `${source.replace(/\.$/, '')}, about ${target}`;
		case 'SAME_AS':
			return `${source} is the same as ${target}`;
		case 'addition':
			return `${itemKindLabel(item.target?.kind)} ${target}`;
		default:
			return item.name ?? '';
	}
};

/** Synonyms with the language of each translation, as "kund (sv)". */
export const synonymsText = (item: Pick<DocumentItem, 'synonyms' | 'languages'>): string =>
	item.synonyms
		.map((synonym) => {
			const language = item.languages?.[synonym];
			return language ? `${synonym} (${language})` : synonym;
		})
		.join(', ');

const RELATION_WORDS: Record<string, string> = {
	IS_A: 'is a kind of',
	PART_OF: 'is part of',
	RELATED_TO: 'is related to',
	PERFORMS: 'performs',
	USES: 'uses',
	ABOUT: 'is about',
	SAME_AS: 'is the same as',
};

/**
 * A statement named by its kind and name, as a chat answer's sources list
 * it; a relationship's name as the backend gives it (`Backorder IS_A Order
 * line`) reads as a sentence.
 */
export const statementText = (kind: string, name: string | null): string => {
	const words = RELATION_WORDS[kind];
	if (words != null && name?.includes(` ${kind} `))
		return name.replace(` ${kind} `, ` ${words} `);
	return `${itemKindLabel(kind)} ${name ?? ''}`.trim();
};

/** The Data section's view of the documents, beside the catalog. */
export const DOCUMENTS_VIEW = '/data?view=documents';

/** `value` as a kind filter; null for anything else. */
export const kindFilterOf = (value: string | null): KindFilter | null =>
	Object.values(KindFilter).find((kind) => kind === value) ?? null;

/**
 * Data > Documents at a tab, with a kind filter, a file open and, on the
 * Entries tab, an entry scrolled to and marked; what is left out the view
 * decides.
 */
export const documentsHref = ({
	tab,
	kind,
	file,
	entry,
}: {
	tab?: DocumentsTab;
	kind?: KindFilter | null;
	file?: string | null;
	entry?: string | null;
}): string => {
	const params = new URLSearchParams({ view: 'documents' });
	if (tab != null) params.set('tab', tab);
	if (kind != null) params.set('kind', kind);
	if (file) params.set('file', file);
	if (entry) params.set('entry', entry);
	return `/data?${params}`;
};

/** A document's details, in the Files tab of Data > Documents, under `kind` when given. */
export const documentHref = (documentId: string, kind?: KindFilter | null): string =>
	documentsHref({ tab: DocumentsTab.Files, kind, file: documentId });

/** Whether a document of `kinds` shows under `filter`: one of a glossary and a guide shows under both. */
export const matchesKind = (kinds: readonly string[], filter: KindFilter): boolean =>
	filter === KindFilter.All || kinds.includes(filter);

/**
 * The entries and documents a kind filter shows: an entry whose kinds match
 * or that owns a document that does, with only those documents and, when its
 * own kinds match, the files available under it.
 */
export const filterByKind = (
	entries: readonly DocumentsEntryView[],
	documents: readonly DocumentSummary[],
	filter: KindFilter,
) => {
	const shown = documents.filter((document) => matchesKind(document.kinds, filter));
	const ids = new Set(shown.map((document) => document.id));
	return {
		documents: shown,
		entries: entries
			.filter(
				(entry) =>
					matchesKind(entry.kinds, filter) ||
					entry.document_ids.some((id) => ids.has(id)),
			)
			.map((entry) =>
				matchesKind(entry.kinds, filter) ? entry : { ...entry, available: [] },
			),
	};
};

/** What a request that set the documents job up and asked it to start says of its `error`. */
export const jobErrorTitle = (job: DocumentsJob): string =>
	job.started
		? 'The documents job started; its setup is not complete'
		: 'The documents job did not start';

/** How a member names what a file is when adding it. */
export const CLASS_LABEL: Record<DocumentClass, string> = {
	[DocumentClass.Glossary]: 'Glossary',
	[DocumentClass.Guide]: 'Guide or processes',
	[DocumentClass.Both]: 'Both',
	[DocumentClass.Other]: 'Other',
};

/** A documents entry's `kinds` for what a member says a file is. */
export const kindsOf = (choice: DocumentClass): string[] => {
	if (choice === DocumentClass.Both) return [DocumentKind.Glossary, DocumentKind.Guide];
	return [choice];
};

/** What an entry's `kinds` say a file is; null for kinds no choice gives. */
export const classOf = (kinds: readonly string[]): DocumentClass | null => {
	const set = new Set(kinds);
	if (set.size === 2 && set.has(DocumentKind.Glossary) && set.has(DocumentKind.Guide))
		return DocumentClass.Both;
	if (set.size !== 1) return null;
	const [only] = set;
	return Object.values(DocumentClass).includes(only as DocumentClass)
		? (only as DocumentClass)
		: null;
};

/** What `kinds` say a file is, as a member names it when adding it; the kinds as they are when no choice gives them. */
export const kindsLabel = (kinds: readonly string[]): string => {
	const found = classOf(kinds);
	return found != null ? CLASS_LABEL[found] : kinds.join(', ');
};

/** How many of `documents` are indexed: the count the Data page's Documents tab and the Indexed files section show. */
export const indexedCount = (documents: readonly DocumentSummary[]): number =>
	documents.filter((document) => document.state === DocumentState.Indexed).length;

/** What an entry's files are read as, or that the app has yet to classify an entry whose kinds say `auto`. */
export const entryKindsLabel = (entry: DocumentsEntryView): string =>
	entry.app_classification?.state === AppClassificationState.Waiting
		? 'To be classified'
		: kindsLabel(entry.kinds);

/**
 * What the app made of an entry whose kinds say `auto`, as a sentence. A
 * member who may not read the passages gets no reason for one file, whose
 * model's reason may quote it.
 */
export const appClassificationText = (classification: AppClassification): string => {
	if (classification.state === AppClassificationState.Waiting)
		return 'The app classifies it at the next documents run that finds a file in it.';
	if (classification.state === AppClassificationState.Classified) {
		const said = `Classified by the app as ${kindsLabel(classification.kinds)}`;
		return classification.reason != null ? `${said}: ${classification.reason}` : `${said}.`;
	}
	return `The app could not classify it (${classification.reason ?? 'no answer'}): it is read as Other until its kinds are chosen.`;
};

/**
 * Each entry with the listed documents it owns, and the listed documents no
 * entry owns that the next run takes out. A document an entry names that
 * the list leaves out is in no group.
 */
export const documentsByEntry = (
	entries: readonly DocumentsEntryView[],
	documents: readonly DocumentSummary[],
) => {
	const owned = new Set(entries.flatMap((entry) => entry.document_ids));
	return {
		groups: entries.map((entry) => ({
			entry,
			documents: documents.filter((document) => entry.document_ids.includes(document.id)),
		})),
		orphans: documents.filter(
			(document) => !owned.has(document.id) && document.state === DocumentState.Removing,
		),
	};
};

/** Whether the file at `path` is in what `entry` lists: below its directory, directly unless it reads subdirectories. */
const listedBy = (entry: DocumentsEntryView, path: string): boolean =>
	path.startsWith(`${entry.path}/`) &&
	(entry.recursive || !path.slice(entry.path.length + 1).includes('/'));

/** The paths an entry shows as its files: its documents, then the new files available under it. */
const shownFiles = (entry: DocumentsEntryView, paths: ReadonlyMap<string, string>): string[] => [
	...entry.document_ids.flatMap((id) => paths.get(id) ?? []),
	...entry.available.filter((file) => file.change === FileChange.New).map((file) => file.path),
];

/**
 * The files `entry` shows as its own, and how many files of what its
 * directory lists show under other entries, each file belonging to the
 * entry that reads it. `entries` and `documents` unfiltered.
 */
export const entryFileCounts = (
	entry: DocumentsEntryView,
	entries: readonly DocumentsEntryView[],
	documents: readonly DocumentSummary[],
): EntryFileCounts => {
	const paths = new Map(documents.map((document) => [document.id, document.path]));
	return {
		own: shownFiles(entry, paths).length,
		elsewhere: entries
			.filter((other) => other.path !== entry.path)
			.flatMap((other) => shownFiles(other, paths))
			.filter((path) => listedBy(entry, path)).length,
	};
};

/** An entry's line: its own files, how its directory is read, and the files in it other entries show. */
export const entryFilesText = (
	entry: Pick<DocumentsEntryView, 'directory' | 'recursive'>,
	{ own, elsewhere }: EntryFileCounts,
): string => {
	const reading = !entry.directory
		? ''
		: entry.recursive
			? ', with subdirectories'
			: ', this directory only';
	const others =
		elsewhere === 0
			? ''
			: `; ${elsewhere} more in it ${elsewhere === 1 ? 'shows under another entry' : 'show under other entries'}`;
	return `${plural(own, 'file')} listed${reading}${others}`;
};

/**
 * Why a document has no `extracted_at`: extracted before the app recorded
 * the time, which leaves only its version; read as Other; or not yet.
 */
export const extractionNote = (
	document: Pick<DocumentSummary, 'kinds' | 'extraction_version'>,
): string => {
	if (document.extraction_version != null)
		return `The date was not recorded for files indexed before this version of the app (extraction version ${document.extraction_version}).`;
	const extractable =
		document.kinds.includes(DocumentKind.Glossary) ||
		document.kinds.includes(DocumentKind.Guide);
	return extractable ? 'Not extracted yet.' : 'Read as Other: indexed for search, not extracted.';
};

/** What being indexed for search means, said wherever documents are added. */
export const INDEXED_HELP =
	"Every file chosen here is indexed for search: its text is split into passages, which are embedded and stored in the system's passages feature group, where the app's chat searches them and cites them in its answers. Data owners and Data scientists of the project can search and read the passages. Glossaries and guides are also read for terms, processes, roles and rules; Other is only indexed.";

/** Readable files or estimated passages above which a selection is warned of (HWORKS-3744). */
export const WARN = { files: 200, passages: 5_000 };
/** ...and above which OpenSearch's memory is named too. */
export const WARN_STRONGLY = { files: 2_000, passages: 30_000 };
/** Passages a second a documents job embeds on its two CPU cores. */
const CPU_PASSAGES_A_SECOND = 1.5;
/** Model calls a documents run makes, each reading a section of up to six passages. */
const EXTRACT_CALLS = 200;
const PASSAGES_A_SECTION = 6;

/** The warning for a selection of `files` readable files making about `passages`; null below it. */
export const selectionWarning = (
	files: number,
	passages: number,
): { strong: boolean; text: string } | null => {
	if (files <= WARN.files && passages <= WARN.passages) return null;
	const minutes = Math.max(1, Math.round(passages / CPU_PASSAGES_A_SECOND / 60));
	const runs = Math.max(1, Math.ceil(passages / PASSAGES_A_SECTION / EXTRACT_CALLS));
	const text =
		`${files === 1 ? 'This file makes' : `These ${plural(files, 'file')} make`} about ${plural(passages, 'passage')}: ` +
		`on CPU, the first documents run embeds them in about ${plural(minutes, 'minute')}, and extraction reads ` +
		`about ${EXTRACT_CALLS} sections a run, so their terms and processes reach the ontology over ` +
		`about ${plural(runs, 'run')}. Their passages are searchable after the first run.`;
	const strong = files > WARN_STRONGLY.files || passages > WARN_STRONGLY.passages;
	return {
		strong,
		text: strong
			? `${text} Passages live in the cluster's OpenSearch, whose memory bounds them; ask an administrator first.`
			: text,
	};
};
