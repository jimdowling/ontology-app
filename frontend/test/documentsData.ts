// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

/** The wwi example documents as Data > Documents reads them: two entries, five files. */

import { vi } from 'vitest';

import { documentsApi } from '@/api/documents';
import { DocumentState, FileChange } from '@/enums/documents';
import { summary } from '@/test/documents';
import type { DocumentSummary, DocumentsEntryView, DocumentsJob } from '@/types/documents';

export const DOCS = 'Resources/wwi_documents';
export const NOTICES = 'Resources/wwi_notices';

export const fileLink = (folder: string, name: string) =>
	`/p/119/settings/fb/path/${folder}?file=${name}`;

export const JOB: DocumentsJob = {
	name: 'sales-ontology-documents',
	exists: true,
	created: false,
	started: false,
	running: false,
	schedule: '0 30 2 * * ?',
	next_run: '2026-12-06T02:30:00Z',
	error: null,
};

export const entry = (overrides: Partial<DocumentsEntryView>): DocumentsEntryView => ({
	path: DOCS,
	kinds: ['glossary', 'guide'],
	recursive: true,
	include: [],
	exclude: [],
	scan: false,
	language: null,
	role_addresses: [],
	document_ids: [],
	available: [],
	files: 6,
	truncated: false,
	error: null,
	directory: true,
	...overrides,
});

export const ENTRIES: DocumentsEntryView[] = [
	entry({
		exclude: ['*draft*'],
		document_ids: ['doc-glossary', 'doc-guide', 'doc-handbook'],
		available: [
			{ path: `${DOCS}/wwi_codes.xlsx`, size: 8_621, modified: null, change: FileChange.New },
			{
				path: `${DOCS}/wwi_handbook.md`,
				size: 4_305,
				modified: null,
				change: FileChange.Changed,
			},
		],
	}),
	entry({
		path: NOTICES,
		kinds: ['other'],
		document_ids: ['doc-notice'],
		available: [
			{
				path: `${NOTICES}/wwi_recall_notice.pdf`,
				size: 51_200,
				modified: null,
				change: FileChange.New,
			},
		],
		files: 2,
	}),
];

export const DOCUMENTS: DocumentSummary[] = [
	summary({
		id: 'doc-glossary',
		path: `${DOCS}/wwi_glossary.pdf`,
		name: 'wwi_glossary.pdf',
		kinds: ['glossary'],
		state: DocumentState.Indexed,
		pages: 4,
		pages_with_text: 4,
		pages_skipped: 0,
		passages: 12,
		extracted_at: '2026-12-01T15:00:00Z',
		extraction_version: 17,
		link: fileLink(DOCS, 'wwi_glossary.pdf'),
	}),
	summary({
		id: 'doc-guide',
		path: `${DOCS}/orders/wwi_order_guide.docx`,
		name: 'wwi_order_guide.docx',
		kinds: ['guide'],
		state: DocumentState.Pending,
		link: fileLink(`${DOCS}/orders`, 'wwi_order_guide.docx'),
	}),
	summary({
		id: 'doc-handbook',
		path: `${DOCS}/wwi_handbook.md`,
		name: 'wwi_handbook.md',
		kinds: ['glossary', 'guide'],
		state: DocumentState.Indexed,
		pages: 0,
		link: fileLink(DOCS, 'wwi_handbook.md'),
	}),
	summary({
		id: 'doc-notice',
		path: `${NOTICES}/wwi_returns_notice.pdf`,
		name: 'wwi_returns_notice.pdf',
		kinds: ['other'],
		state: DocumentState.Failed,
		error: 'The file could not be read.',
		link: fileLink(NOTICES, 'wwi_returns_notice.pdf'),
	}),
	summary({
		id: 'doc-gone',
		path: 'Users/owner/old/wwi_old_notice.pdf',
		name: 'wwi_old_notice.pdf',
		kinds: ['guide'],
		state: DocumentState.Removing,
		link: null,
	}),
];

/** `api/documents/entries` and `api/documents` answered with the example, or what is given. */
export const mockDocuments = (entries = ENTRIES, documents = DOCUMENTS) => {
	vi.spyOn(documentsApi, 'entries').mockResolvedValue({ data: entries, job: JOB });
	vi.spyOn(documentsApi, 'list').mockResolvedValue({ data: documents, count: documents.length });
	vi.spyOn(documentsApi, 'indexedCount').mockResolvedValue({
		data: {
			indexed: documents.filter((document) => document.state === DocumentState.Indexed)
				.length,
		},
	});
};
