// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { cleanup, fireEvent, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { documentsApi } from '@/api/documents';
import { DocumentState } from '@/enums/documents';
import { summary } from '@/test/documents';
import { ADMIN, READER, renderWithMe } from '@/test/renderWithMe';
import type { DocumentsEntryView, DocumentsJob } from '@/types/documents';
import { FILES_OPEN_KEY, IndexedFilesSection } from './IndexedFilesSection';

const DOCS = 'Resources/wwi_documents';
const NOTICES = 'Resources/wwi_notices';

const JOB: DocumentsJob = {
	name: 'sales-ontology-documents',
	exists: true,
	created: false,
	started: false,
	schedule: null,
	next_run: null,
	error: null,
};

const entry = (overrides: Partial<DocumentsEntryView>): DocumentsEntryView => ({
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
	files: 3,
	truncated: false,
	error: null,
	...overrides,
});

const fileLink = (folder: string, name: string) => `/p/119/settings/fb/path/${folder}?file=${name}`;

const ENTRIES = [
	// `doc-refused` is a file the path guard refuses: the documents list leaves it out.
	entry({ document_ids: ['doc-glossary', 'doc-guide', 'doc-refused'] }),
	entry({ path: NOTICES, kinds: ['other'], document_ids: ['doc-notice'] }),
	entry({ path: 'Resources/wwi_empty', kinds: ['guide'], document_ids: [] }),
];

const DOCUMENTS = [
	summary({
		id: 'doc-glossary',
		path: `${DOCS}/wwi_glossary.pdf`,
		name: 'wwi_glossary.pdf',
		kinds: ['glossary'],
		state: DocumentState.Indexed,
		pages: 4,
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
		path: 'Resources/old/wwi_old_notice.pdf',
		name: 'wwi_old_notice.pdf',
		state: DocumentState.Removing,
		link: null,
	}),
];

const mocked = (entries = ENTRIES, documents = DOCUMENTS) => {
	vi.spyOn(documentsApi, 'entries').mockResolvedValue({ data: entries, job: JOB });
	vi.spyOn(documentsApi, 'list').mockResolvedValue({
		data: documents,
		count: documents.length,
	});
};

beforeEach(() => localStorage.clear());

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
});

describe('the indexed files under the Data view', () => {
	it('lists the files grouped by their entry, with the count in its header', async () => {
		mocked();
		renderWithMe(<IndexedFilesSection />, READER);

		const toggle = await screen.findByRole('button', { name: 'Indexed files (4)' });
		expect(toggle.getAttribute('aria-expanded')).toBe('true');
		const groups = within(
			screen.getByRole('list', { name: 'Indexed files by entry' }),
		).getAllByRole('listitem');
		expect(groups.map((group) => within(group).getByRole('heading').textContent)).toEqual([
			DOCS,
			NOTICES,
			'Resources/wwi_empty',
			'In no entry',
		]);

		const [docs, notices, empty, none] = groups;
		expect(docs.textContent).toContain('Both');
		const rows = within(docs).getAllByRole('row');
		expect(rows).toHaveLength(3);
		expect(
			within(rows[1])
				.getAllByRole('cell')
				.map((cell) => cell.textContent),
		).toEqual([
			`wwi_glossary.pdf${DOCS}/wwi_glossary.pdf`,
			'Glossary',
			'Indexed',
			'4',
			'12',
			expect.stringMatching(/^Dec 01 2026 \d\d:\d\d \(version 17\)$/),
		]);
		expect(rows[2].textContent).toContain(`${DOCS}/orders/wwi_order_guide.docx`);
		expect(rows[2].textContent).toContain('Indexed; extraction pending');
		expect(notices.textContent).toContain('Other');
		expect(notices.textContent).toContain('Failed');
		expect(notices.textContent).toContain('The file could not be read.');
		expect(empty.textContent).toContain('No file of it is indexed yet.');
		expect(none.textContent).toContain('wwi_old_notice.pdf');
		expect(none.textContent).toContain('Leaves at the next run');
	});

	it('opens a file from its name, as its link says', async () => {
		mocked();
		renderWithMe(<IndexedFilesSection />, READER);

		const link = await screen.findByRole('link', { name: 'wwi_order_guide.docx' });
		expect(link.getAttribute('href')).toBe(fileLink(`${DOCS}/orders`, 'wwi_order_guide.docx'));
		expect(link.getAttribute('target')).toBe('_blank');
		expect(screen.queryByRole('link', { name: 'wwi_old_notice.pdf' })).toBeNull();
		expect(screen.getByText('wwi_old_notice.pdf')).toBeTruthy();
	});

	it('shows nothing the reads leave out', async () => {
		mocked();
		renderWithMe(<IndexedFilesSection />, READER);

		await screen.findByRole('button', { name: 'Indexed files (4)' });
		expect(screen.getAllByRole('row')).toHaveLength(4 + 3);
		expect(screen.queryByText(/doc-refused/)).toBeNull();
	});

	it('collapses, and the browser remembers it', async () => {
		mocked();
		const { unmount } = renderWithMe(<IndexedFilesSection />, READER);

		fireEvent.click(await screen.findByRole('button', { name: 'Indexed files (4)' }));
		expect(
			screen.getByRole('button', { name: 'Indexed files (4)' }).getAttribute('aria-expanded'),
		).toBe('false');
		expect(screen.queryByRole('list', { name: 'Indexed files by entry' })).toBeNull();
		expect(localStorage.getItem(FILES_OPEN_KEY)).toBe('false');
		unmount();

		renderWithMe(<IndexedFilesSection />, READER);
		const toggle = await screen.findByRole('button', { name: 'Indexed files (4)' });
		expect(screen.queryByRole('list', { name: 'Indexed files by entry' })).toBeNull();
		fireEvent.click(toggle);
		expect(screen.getByRole('list', { name: 'Indexed files by entry' })).toBeTruthy();
		expect(localStorage.getItem(FILES_OPEN_KEY)).toBe('true');
	});

	it('links to Data > Documents to add and index files', async () => {
		mocked();
		renderWithMe(<IndexedFilesSection />, ADMIN);

		const manage = await screen.findByRole('link', { name: 'Manage documents' });
		expect(manage.getAttribute('href')).toBe('/data?view=documents');
	});

	it('says so in one line when no documents are configured, and links there', async () => {
		mocked([], []);
		renderWithMe(<IndexedFilesSection />, ADMIN);

		await screen.findByRole('button', { name: 'Indexed files (0)' });
		const line = screen.getByText(/No documents are configured yet/);
		expect(line.textContent).toBe(
			'No documents are configured yet; add files for indexing in Data > Documents.',
		);
		expect(
			within(line).getByRole('link', { name: 'Data > Documents' }).getAttribute('href'),
		).toBe('/data?view=documents');
		expect(screen.queryByRole('list', { name: 'Indexed files by entry' })).toBeNull();
	});

	it('tells a member who may not add files who does', async () => {
		mocked([], []);
		renderWithMe(<IndexedFilesSection />, READER);

		expect((await screen.findByText(/No documents are configured yet/)).textContent).toContain(
			'a Data owner adds files for indexing in Data > Documents',
		);
	});

	it('says why when the documents cannot be read', async () => {
		vi.spyOn(documentsApi, 'entries').mockResolvedValue({
			error: true,
			message: 'The server failed.',
		} as unknown as Awaited<ReturnType<typeof documentsApi.entries>>);
		vi.spyOn(documentsApi, 'list').mockResolvedValue({ data: [], count: 0 });
		renderWithMe(<IndexedFilesSection />, READER);

		expect((await screen.findByRole('alert')).textContent).toBe(
			'Could not load the indexed files: The server failed.',
		);
		expect(screen.getByRole('button', { name: 'Indexed files' })).toBeTruthy();
	});
});
