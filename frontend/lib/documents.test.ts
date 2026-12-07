// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { describe, expect, it } from 'vitest';

import { item } from '@/test/documents';
import { DOCUMENTS, ENTRIES, NOTICES, entry } from '@/test/documentsData';
import {
	AppClassificationState,
	DocumentClass,
	DocumentsTab,
	FileChange,
	KindFilter,
} from '@/enums/documents';
import {
	appClassificationText,
	classOf,
	documentsHref,
	entryFileCounts,
	entryFilesText,
	extractionNote,
	filterByKind,
	matchesKind,
	itemTitle,
	kindsOf,
	passagePlace,
	selectionWarning,
	statementText,
	synonymsText,
} from './documents';

const rule = { kind: 'BusinessRule', id: 'b1', name: 'Unit prices are stored in US cents.' };
const column = { kind: 'Column', id: 'c1', name: 'unit_price' };

describe('how statements of documents read', () => {
	it('says where in its file a passage is', () => {
		expect(passagePlace({ page: 2 })).toBe('page 2');
		expect(passagePlace({ heading: 'Handbook > 1. Glossary' })).toBe('Handbook > 1. Glossary');
		expect(passagePlace({ sheet: 'Order status', cell_range: 'A2:D4' })).toBe(
			'sheet Order status, cells A2:D4',
		);
		expect(passagePlace({})).toBe('');
	});

	it('reads a relationship as a sentence', () => {
		expect(itemTitle(item({ kind: 'ABOUT', source: rule, target: column }))).toBe(
			'Unit prices are stored in US cents, about unit_price',
		);
		expect(
			itemTitle(
				item({
					kind: 'RELATED_TO',
					name: 'places',
					source: { kind: 'Term', id: 't1', name: 'Customer' },
					target: { kind: 'Term', id: 't2', name: 'Sales order' },
				}),
			),
		).toBe('Customer places Sales order');
		expect(statementText('IS_A', 'Backorder IS_A Order line')).toBe(
			'Backorder is a kind of Order line',
		);
		expect(statementText('Term', 'Backorder')).toBe('Term Backorder');
	});

	it('marks the synonyms that are translations with their language', () => {
		expect(synonymsText({ synonyms: ['client', 'kund'], languages: { kund: 'sv' } })).toBe(
			'client, kund (sv)',
		);
	});
});

describe('what a member says a file is, and the warning of a large selection', () => {
	it('maps the four choices to the kinds an entry takes and back', () => {
		expect(kindsOf(DocumentClass.Both)).toEqual(['glossary', 'guide']);
		expect(kindsOf(DocumentClass.Other)).toEqual(['other']);
		expect(classOf(['guide', 'glossary'])).toBe(DocumentClass.Both);
		expect(classOf(['glossary'])).toBe(DocumentClass.Glossary);
		expect(classOf(['other', 'guide'])).toBeNull();
		expect(classOf([])).toBeNull();
	});

	it('warns above 200 files or 5,000 passages, and names OpenSearch above 2,000 or 30,000', () => {
		expect(selectionWarning(200, 5_000)).toBeNull();
		const files = selectionWarning(340, 6_100);
		expect(files?.strong).toBe(false);
		expect(files?.text).toBe(
			'These 340 files make about 6,100 passages: on CPU, the first documents run embeds them in about 68 minutes, and extraction reads about 200 sections a run, so their terms and processes reach the ontology over about 6 runs. Their passages are searchable after the first run.',
		);
		expect(selectionWarning(12, 5_001)?.strong).toBe(false);
		expect(selectionWarning(1, 5_001)?.text).toMatch(
			/^This file makes about 5,001 passages: .* over about 5 runs\./,
		);
		expect(selectionWarning(201, 10)?.text).toContain(
			'These 201 files make about 10 passages: on CPU, the first documents run embeds them in about 1 minute,',
		);
		expect(selectionWarning(201, 10)?.text).toContain('over about 1 run.');
		const strong = selectionWarning(2_001, 100);
		expect(strong?.strong).toBe(true);
		expect(strong?.text).toContain("Passages live in the cluster's OpenSearch");
		expect(selectionWarning(10, 30_001)?.strong).toBe(true);
	});
});

describe('the kind filter of the documents views', () => {
	it('shows a glossary and guide under both, and Other alone', () => {
		const both = ['glossary', 'guide'];
		expect(matchesKind(both, KindFilter.Glossary)).toBe(true);
		expect(matchesKind(both, KindFilter.Guide)).toBe(true);
		expect(matchesKind(both, KindFilter.Other)).toBe(false);
		expect(matchesKind(['other'], KindFilter.Other)).toBe(true);
		expect(matchesKind(['other'], KindFilter.All)).toBe(true);
	});

	it('keeps an entry that owns a file of the kind, without the files waiting under it', () => {
		const [documents] = ENTRIES;
		const guideOnly = { ...documents, kinds: ['guide'] };
		const shown = filterByKind([guideOnly, ENTRIES[1]], DOCUMENTS, KindFilter.Glossary);
		expect(shown.documents.map((document) => document.id)).toEqual([
			'doc-glossary',
			'doc-handbook',
		]);
		expect(shown.entries).toEqual([{ ...guideOnly, available: [] }]);
		expect(filterByKind(ENTRIES, DOCUMENTS, KindFilter.All).entries).toEqual(ENTRIES);
	});

	it('links to a tab, a kind and a file of Data > Documents', () => {
		expect(documentsHref({})).toBe('/data?view=documents');
		expect(
			documentsHref({ tab: DocumentsTab.Files, kind: KindFilter.Guide, file: 'doc a&b' }),
		).toBe('/data?view=documents&tab=files&kind=guide&file=doc+a%26b');
	});
});

describe('what the app made of an entry whose kinds say auto', () => {
	it('gives the reason when there is one, and the kinds alone when there is none', () => {
		const classified = { state: AppClassificationState.Classified, kinds: ['glossary'] };
		expect(
			appClassificationText({
				...classified,
				reason: '2 of 3 of its files read as glossary',
			}),
		).toBe('Classified by the app as Glossary: 2 of 3 of its files read as glossary');
		expect(appClassificationText({ ...classified, reason: null })).toBe(
			'Classified by the app as Glossary.',
		);
	});
});

describe('why a file has no extraction time', () => {
	it('says an older extraction has only its version, Other is not extracted, and the rest wait', () => {
		expect(extractionNote({ kinds: ['glossary', 'guide'], extraction_version: 14 })).toBe(
			'The date was not recorded for files indexed before this version of the app (extraction version 14).',
		);
		expect(extractionNote({ kinds: ['other'], extraction_version: null })).toBe(
			'Read as Other: indexed for search, not extracted.',
		);
		expect(extractionNote({ kinds: ['guide'], extraction_version: null })).toBe(
			'Not extracted yet.',
		);
	});
});

describe("the line under a documents entry's path", () => {
	const waiting = (path: string) => ({
		path,
		size: 51_200,
		modified: null,
		change: FileChange.New,
	});

	it('counts in a directory read without its subdirectories only the files directly in it', () => {
		const notices = entry({
			path: NOTICES,
			recursive: false,
			document_ids: ['doc-notice'],
		});
		const entries = [
			notices,
			entry({
				path: `${NOTICES}/wwi_recall_notice.pdf`,
				directory: false,
				available: [waiting(`${NOTICES}/wwi_recall_notice.pdf`)],
			}),
			entry({
				path: `${NOTICES}/archive`,
				available: [waiting(`${NOTICES}/archive/wwi_old_notice.pdf`)],
			}),
		];
		const counts = entryFileCounts(notices, entries, DOCUMENTS);
		expect(counts).toEqual({ own: 1, elsewhere: 1 });
		expect(entryFilesText(notices, counts)).toBe(
			'1 file listed, this directory only; 1 more in it shows under another entry',
		);
		expect(entryFileCounts({ ...notices, recursive: true }, entries, DOCUMENTS).elsewhere).toBe(
			2,
		);
	});
});
