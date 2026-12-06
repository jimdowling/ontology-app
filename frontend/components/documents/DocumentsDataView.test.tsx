// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { notifyManager } from '@tanstack/react-query';
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { useLocation } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { documentsApi } from '@/api/documents';
import { AppClassificationState, FileChange } from '@/enums/documents';
import { KIND_FILTER_KEY } from '@/hooks/useKindFilter';
import { jobErrorTitle } from '@/lib/documents';
import { DOCUMENTS_RUN_POLL_MS } from '@/lib/queries/documents';
import { item } from '@/test/documents';
import { DOCS, DOCUMENTS, ENTRIES, entry, JOB, mockDocuments, NOTICES } from '@/test/documentsData';
import { ADMIN, EDITOR, READER, renderWithMe } from '@/test/renderWithMe';
import type { Me } from '@/types/auth';
import { DocumentsDataView, jobText } from './DocumentsDataView';

const Where = () => {
	const { search } = useLocation();
	return <output aria-label="Location">{search}</output>;
};

const at = (path: string, me: Me = READER) =>
	renderWithMe(
		<>
			<DocumentsDataView />
			<Where />
		</>,
		me,
		path,
	);

const params = () =>
	new URLSearchParams(screen.getByRole('status', { name: 'Location' }).textContent ?? '');

const tree = () => screen.findByRole('tree', { name: 'Indexed files' });
const shown = () => screen.getAllByRole('treeitem').map((row) => row.getAttribute('aria-label'));
const row = (name: string | RegExp) => screen.getByRole('treeitem', { name });
const pressed = (name: string) =>
	within(screen.getByRole('group', { name: 'Show the documents read as' }))
		.getByRole('button', { name })
		.getAttribute('aria-pressed');

/** The Entries table's row groups after its column names: an entry each, then the files in none. */
const entryGroups = () =>
	within(screen.getByRole('table', { name: 'Documents entries' }))
		.getAllByRole('rowgroup')
		.slice(1);

beforeEach(() => localStorage.clear());

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
});

describe('the files of Data > Documents', () => {
	it('shows the indexed files as folders of the project, each with its count', async () => {
		mockDocuments();
		at('/data?view=documents');

		await tree();
		expect(shown()).toEqual([
			'Resources, 4 indexed files, 2 available for indexing',
			'wwi_documents, 3 indexed files, 1 available for indexing',
			'wwi_notices, 1 indexed file, 1 available for indexing',
			'Users, 1 indexed file',
			'owner, 1 indexed file',
		]);
		const documents = row(/^wwi_documents/);
		expect(documents.getAttribute('aria-level')).toBe('2');
		expect(documents.getAttribute('aria-expanded')).toBe('false');
		expect(screen.getByRole('tab', { name: 'Files' }).getAttribute('aria-selected')).toBe(
			'true',
		);
	});

	it('opens and closes a folder, its folders first and its files by name', async () => {
		mockDocuments();
		at('/data?view=documents');

		await tree();
		fireEvent.click(row(/^wwi_documents/));
		expect(row(/^wwi_documents/).getAttribute('aria-expanded')).toBe('true');
		expect(shown().slice(2, 6)).toEqual([
			'orders, 1 indexed file',
			'wwi_codes.xlsx, available for indexing',
			'wwi_glossary.pdf',
			'wwi_handbook.md, changed since indexed',
		]);
		expect(row('orders, 1 indexed file').getAttribute('aria-level')).toBe('3');
		expect(row('wwi_glossary.pdf').getAttribute('aria-posinset')).toBe('3');
		expect(row('wwi_glossary.pdf').getAttribute('aria-setsize')).toBe('4');

		fireEvent.click(row(/^wwi_documents/));
		expect(row(/^wwi_documents/).getAttribute('aria-expanded')).toBe('false');
		expect(screen.queryByRole('treeitem', { name: 'wwi_glossary.pdf' })).toBeNull();
	});

	it('shows the files Index now would add, greyed and labelled', async () => {
		mockDocuments();
		at('/data?view=documents');

		await tree();
		fireEvent.click(row(/^wwi_notices/));
		const waiting = row('wwi_recall_notice.pdf, available for indexing');
		expect(waiting.textContent).toContain('Available for indexing');
		expect(waiting.className).toContain('text-muted-foreground');
		expect(row('wwi_returns_notice.pdf').className).not.toContain('text-muted-foreground');

		fireEvent.click(waiting);
		const details = screen.getByRole('region', { name: 'Details of wwi_recall_notice.pdf' });
		expect(details.textContent).toContain(
			'Available for indexing: the documents job reads it at its next run, or at once with Index now.',
		);
		expect(details.textContent).toContain(`In the entry ${NOTICES}, 51,200 bytes.`);
		expect(params().get('file')).toBeNull();
	});

	it('finds files by name, opening the folders that hold them', async () => {
		mockDocuments();
		at('/data?view=documents');

		await tree();
		fireEvent.change(
			screen.getByRole('textbox', { name: 'Search the indexed files by name' }),
			{
				target: { value: 'GUIDE' },
			},
		);
		expect(shown()).toEqual([
			'Resources, 1 indexed file',
			'wwi_documents, 1 indexed file',
			'orders, 1 indexed file',
			'wwi_order_guide.docx',
		]);
		fireEvent.change(
			screen.getByRole('textbox', { name: 'Search the indexed files by name' }),
			{
				target: { value: 'invoice' },
			},
		);
		expect(screen.queryByRole('tree')).toBeNull();
		expect(screen.getByText('No file name holds "invoice".')).toBeTruthy();
	});

	it('names the folder in view in a breadcrumb that goes back up', async () => {
		mockDocuments();
		vi.spyOn(documentsApi, 'items').mockResolvedValue({ data: [], count: 0 });
		at(`/data?view=documents&file=doc-guide`);

		await tree();
		const crumbs = screen.getByRole('navigation', { name: 'Folder in view' });
		expect(crumbs.textContent).toBe('ProjectResourceswwi_documentsorders');
		expect(within(crumbs).getByText('orders').getAttribute('aria-current')).toBe('location');
		expect(row('wwi_order_guide.docx').getAttribute('aria-selected')).toBe('true');

		fireEvent.click(within(crumbs).getByRole('button', { name: 'wwi_documents' }));
		expect(crumbs.textContent).toBe('ProjectResourceswwi_documents');
		expect(params().get('file')).toBeNull();
		const folder = row(/^wwi_documents/);
		expect(folder.getAttribute('aria-selected')).toBe('true');
		await waitFor(() => expect(document.activeElement).toBe(folder));
		expect(screen.getByRole('region', { name: `Details of ${DOCS}` }).textContent).toContain(
			'3 indexed files, 1 file available for indexing',
		);

		fireEvent.click(within(crumbs).getByRole('button', { name: 'Project' }));
		expect(crumbs.textContent).toBe('Project');
		expect(screen.getByText('Select a file to see its details.')).toBeTruthy();
	});

	it('moves with the arrow keys and opens a file with Enter', async () => {
		mockDocuments();
		vi.spyOn(documentsApi, 'items').mockResolvedValue({ data: [], count: 0 });
		at('/data?view=documents');

		await tree();
		const first = row(/^Resources/);
		expect(first.tabIndex).toBe(0);
		expect(row(/^wwi_documents/).tabIndex).toBe(-1);
		first.focus();
		const press = (key: string) =>
			fireEvent.keyDown(document.activeElement as Element, { key });
		const focused = () => document.activeElement?.getAttribute('aria-label');

		press('ArrowDown');
		await waitFor(() => expect(focused()).toMatch(/^wwi_documents/));
		press('ArrowRight');
		expect(row(/^wwi_documents/).getAttribute('aria-expanded')).toBe('true');
		press('ArrowRight');
		await waitFor(() => expect(focused()).toBe('orders, 1 indexed file'));
		press('ArrowLeft');
		await waitFor(() => expect(focused()).toMatch(/^wwi_documents/));
		press('ArrowLeft');
		expect(row(/^wwi_documents/).getAttribute('aria-expanded')).toBe('false');
		press('ArrowLeft');
		await waitFor(() => expect(focused()).toMatch(/^Resources/));
		press('End');
		await waitFor(() => expect(focused()).toBe('owner, 1 indexed file'));
		press('Home');
		await waitFor(() => expect(focused()).toMatch(/^Resources/));

		press('ArrowDown');
		await waitFor(() => expect(focused()).toMatch(/^wwi_documents/));
		press('Enter');
		press('ArrowDown');
		press('ArrowDown');
		press('ArrowDown');
		await waitFor(() => expect(focused()).toBe('wwi_glossary.pdf'));
		press('Enter');
		expect(params().get('file')).toBe('doc-glossary');
		expect(
			await screen.findByRole('region', { name: 'Details of wwi_glossary.pdf' }),
		).toBeTruthy();
	});
});

describe('the details beside the files', () => {
	it("show an owner's request at once", async () => {
		mockDocuments();
		vi.spyOn(documentsApi, 'items').mockResolvedValue({ data: [], count: 0 });
		const [notice] = DOCUMENTS.filter((document) => document.id === 'doc-notice');
		vi.spyOn(documentsApi, 'scan').mockResolvedValue({
			data: { ...notice, scan_requested: true, scan_requested_by: 'scientist' },
		});
		at('/data?view=documents&file=doc-notice', EDITOR);

		const details = await screen.findByRole('region', {
			name: 'Details of wwi_returns_notice.pdf',
		});
		fireEvent.click(
			within(details).getByRole('button', {
				name: 'Ask for a scan of wwi_returns_notice.pdf',
			}),
		);
		await waitFor(() =>
			expect(
				screen.getByRole('region', { name: 'Details of wwi_returns_notice.pdf' })
					.textContent,
			).toContain('Asked for by scientist'),
		);
	});

	it('close when the filter chosen hides their file, which the URL then leaves out', async () => {
		mockDocuments();
		vi.spyOn(documentsApi, 'items').mockResolvedValue({ data: [], count: 0 });
		at('/data?view=documents&kind=all&file=doc-glossary');

		await screen.findByRole('region', { name: 'Details of wwi_glossary.pdf' });
		fireEvent.click(screen.getByRole('button', { name: 'Glossary' }));
		await waitFor(() => expect(params().get('kind')).toBe('glossary'));
		expect(params().get('file')).toBe('doc-glossary');
		expect(screen.getByRole('region', { name: 'Details of wwi_glossary.pdf' })).toBeTruthy();

		fireEvent.click(screen.getByRole('button', { name: 'Guide' }));
		await waitFor(() => expect(params().get('kind')).toBe('guide'));
		expect(params().get('file')).toBeNull();
		expect(screen.queryByRole('region', { name: /^Details of / })).toBeNull();
		expect(screen.getByText('Select a file to see its details.')).toBeTruthy();
	});

	it('close on a file available for indexing that the filter chosen hides', async () => {
		mockDocuments();
		at('/data?view=documents&kind=all');

		await tree();
		fireEvent.click(row(/^wwi_notices/));
		fireEvent.click(row('wwi_recall_notice.pdf, available for indexing'));
		expect(
			screen.getByRole('region', { name: 'Details of wwi_recall_notice.pdf' }),
		).toBeTruthy();

		fireEvent.click(screen.getByRole('button', { name: 'Glossary' }));
		expect(screen.queryByRole('region', { name: /^Details of / })).toBeNull();
		fireEvent.click(screen.getByRole('button', { name: 'All' }));
		expect(screen.queryByRole('region', { name: /^Details of / })).toBeNull();
	});

	it('keep the folder of their file in view when they close, by the X or the filter', async () => {
		mockDocuments();
		vi.spyOn(documentsApi, 'items').mockResolvedValue({ data: [], count: 0 });
		at('/data?view=documents&kind=all&file=doc-guide');

		const details = await screen.findByRole('region', {
			name: 'Details of wwi_order_guide.docx',
		});
		const crumbs = screen.getByRole('navigation', { name: 'Folder in view' });
		const inOrders = () => {
			expect(crumbs.textContent).toBe('ProjectResourceswwi_documentsorders');
			expect(within(crumbs).getByText('orders').getAttribute('aria-current')).toBe(
				'location',
			);
		};
		inOrders();
		fireEvent.click(
			within(details).getByRole('button', {
				name: 'Close the details of wwi_order_guide.docx',
			}),
		);
		await waitFor(() => expect(params().get('file')).toBeNull());
		inOrders();

		fireEvent.click(row('wwi_order_guide.docx'));
		await screen.findByRole('region', { name: 'Details of wwi_order_guide.docx' });
		fireEvent.click(screen.getByRole('button', { name: 'Glossary' }));
		await waitFor(() => expect(params().get('file')).toBeNull());
		inOrders();

		fireEvent.click(within(crumbs).getByRole('button', { name: 'Project' }));
		expect(crumbs.textContent).toBe('Project');
	});

	it('link to their entry under the filter of the page, which the Entries tab marks', async () => {
		mockDocuments();
		vi.spyOn(documentsApi, 'items').mockResolvedValue({ data: [], count: 0 });
		const scrolled = vi.fn();
		Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', {
			value: scrolled,
			configurable: true,
		});
		at('/data?view=documents&kind=glossary&file=doc-glossary');

		const details = await screen.findByRole('region', { name: 'Details of wwi_glossary.pdf' });
		const entryLink = within(details).getByRole('link', { name: DOCS });
		expect(entryLink.getAttribute('href')).toBe(
			`/data?view=documents&tab=entries&kind=glossary&entry=${encodeURIComponent(DOCS)}`,
		);
		fireEvent.click(entryLink);
		await screen.findByRole('table', { name: 'Documents entries' });
		expect(params().get('kind')).toBe('glossary');
		expect(pressed('Glossary')).toBe('true');
		const marked = entryGroups().filter((group) => group.getAttribute('aria-current'));
		expect(marked).toHaveLength(1);
		expect(within(marked[0]).getByRole('heading', { name: DOCS })).toBeTruthy();
		await waitFor(() => expect(scrolled.mock.contexts).toEqual([marked[0]]));
		// The list scrolls under the views and the kind filter, which stay in sight,
		// and the column names stick below them.
		const bar = screen.getByRole('tablist', { name: 'Documents views' }).parentElement;
		expect(bar?.className).toMatch(/\bsticky top-0\b/);
		expect(bar?.className).toContain('h-12');
		expect(
			within(bar as HTMLElement).getByRole('group', { name: 'Show the documents read as' }),
		).toBeTruthy();
		const [columnNames] = within(
			screen.getByRole('table', { name: 'Documents entries' }),
		).getAllByRole('rowgroup');
		expect(columnNames.className).toMatch(/\bsticky top-12\b/);

		fireEvent.click(screen.getByRole('tab', { name: 'Files' }));
		expect(params().get('entry')).toBeNull();
		Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView');
	});

	it('open the file a link names, whatever the filter', async () => {
		mockDocuments();
		vi.spyOn(documentsApi, 'items').mockResolvedValue({ data: [], count: 0 });
		at('/data?view=documents&kind=other&file=doc-glossary');

		expect(
			await screen.findByRole('region', { name: 'Details of wwi_glossary.pdf' }),
		).toBeTruthy();
		expect(screen.queryByRole('treeitem', { name: 'wwi_glossary.pdf' })).toBeNull();
	});
});

describe('the kind filter of Data > Documents', () => {
	it('counts only the files of the kind chosen, a glossary and guide under both', async () => {
		mockDocuments();
		at('/data?view=documents');

		await tree();
		fireEvent.click(screen.getByRole('button', { name: 'Glossary' }));
		expect(shown()).toEqual([
			'Resources, 2 indexed files, 1 available for indexing',
			'wwi_documents, 2 indexed files, 1 available for indexing',
		]);
		fireEvent.click(screen.getByRole('button', { name: 'Guide' }));
		expect(shown()).toEqual([
			'Resources, 2 indexed files, 1 available for indexing',
			'wwi_documents, 2 indexed files, 1 available for indexing',
			'Users, 1 indexed file',
			'owner, 1 indexed file',
		]);
		fireEvent.click(screen.getByRole('button', { name: 'Other' }));
		expect(shown()).toEqual([
			'Resources, 1 indexed file, 1 available for indexing',
			'wwi_notices, 1 indexed file, 1 available for indexing',
		]);
	});

	it('keeps the filter in the URL and in the browser', async () => {
		mockDocuments();
		at('/data?view=documents');

		await tree();
		await waitFor(() => expect(params().get('kind')).toBe('all'));
		fireEvent.click(screen.getByRole('button', { name: 'Other' }));
		await waitFor(() => expect(params().get('kind')).toBe('other'));
		expect(localStorage.getItem(KIND_FILTER_KEY)).toBe('other');
		cleanup();

		at('/data?view=documents&tab=entries');
		await screen.findByRole('table', { name: 'Documents entries' });
		expect(pressed('Other')).toBe('true');
		await waitFor(() => expect(params().get('kind')).toBe('other'));
		cleanup();

		at('/data?view=documents&kind=glossary');
		await tree();
		expect(pressed('Glossary')).toBe('true');
		await waitFor(() => expect(localStorage.getItem(KIND_FILTER_KEY)).toBe('glossary'));
	});

	it('filters the entries and their files', async () => {
		mockDocuments();
		at('/data?view=documents&tab=entries&kind=glossary');

		await screen.findByRole('table', { name: 'Documents entries' });
		const cards = entryGroups();
		expect(cards).toHaveLength(1);
		expect(cards[0].textContent).toContain(DOCS);
		// The entry's header row, its files, then the files available for indexing.
		const files = within(cards[0])
			.getAllByRole('row')
			.slice(1, -1)
			.map((tableRow) => within(tableRow).getAllByRole('cell')[0].textContent);
		expect(files).toEqual([
			`wwi_glossary.pdf${DOCS}/wwi_glossary.pdf`,
			`wwi_handbook.md${DOCS}/wwi_handbook.md`,
		]);
		expect(
			within(cards[0]).getByRole('list', { name: `Available for indexing in ${DOCS}` })
				.textContent,
		).toContain('wwi_codes.xlsx');
		expect(screen.queryByText(/In no entry/)).toBeNull();

		fireEvent.click(screen.getByRole('button', { name: 'Other' }));
		const [notices] = entryGroups();
		expect(notices.textContent).toContain(NOTICES);
		expect(notices.textContent).toContain('wwi_returns_notice.pdf');
	});

	it("keeps the filter on the links of a statement's citations to its files", async () => {
		mockDocuments();
		vi.spyOn(documentsApi, 'items').mockResolvedValue({ data: [item({})], count: 1 });
		at('/data?view=documents&tab=items&kind=glossary');

		const list = await screen.findByRole('list', { name: 'Extracted items' });
		expect(
			within(list).getByRole('link', { name: 'wwi_handbook.md' }).getAttribute('href'),
		).toBe('/data?view=documents&tab=files&kind=glossary&file=doc-handbook');
	});

	it('filters what the documents state by the documents stating it', async () => {
		mockDocuments();
		vi.spyOn(documentsApi, 'items').mockResolvedValue({
			data: [
				item({ documents: ['doc-glossary'] }),
				item({
					kind: 'BusinessRule',
					id: 'rule-returns',
					name: 'A return is credited within 30 days.',
					text: null,
					synonyms: [],
					languages: {},
					documents: ['doc-notice'],
					citations: [],
				}),
			],
			count: 2,
		});
		at('/data?view=documents&tab=items&kind=glossary');

		const list = await screen.findByRole('list', { name: 'Extracted items' });
		expect(within(list).getAllByRole('listitem')).toHaveLength(1);
		expect(list.textContent).toContain('Backorder');
		const document = screen.getByRole('combobox', { name: 'Document' });
		expect(
			within(document)
				.getAllByRole('option')
				.map((option) => option.textContent),
		).toEqual(['Every document', 'wwi_glossary.pdf', 'wwi_handbook.md']);

		fireEvent.click(screen.getByRole('button', { name: 'All' }));
		await waitFor(() =>
			expect(
				within(screen.getByRole('list', { name: 'Extracted items' })).getAllByRole(
					'listitem',
				),
			).toHaveLength(2),
		);
		expect(screen.getByText('From wwi_returns_notice.pdf')).toBeTruthy();
	});
});

describe('the entries of Data > Documents', () => {
	it('say what the app made of an entry whose kinds say auto', async () => {
		const classified = (state: AppClassificationState, kinds: string[], reason?: string) => ({
			state,
			kinds,
			reason: reason ?? null,
		});
		mockDocuments([
			entry({
				kinds: ['glossary'],
				document_ids: ['doc-glossary', 'doc-guide', 'doc-handbook'],
				app_classification: classified(
					AppClassificationState.Classified,
					['glossary'],
					'2 of 3 of its files read as glossary',
				),
			}),
			entry({
				path: NOTICES,
				kinds: ['other'],
				document_ids: ['doc-notice'],
				app_classification: classified(
					AppClassificationState.Unclassified,
					['other'],
					'the fast model did not answer',
				),
			}),
			entry({
				path: 'Resources/wwi_onboarding',
				kinds: ['auto'],
				app_classification: classified(AppClassificationState.Waiting, []),
			}),
		]);
		at('/data?view=documents&tab=entries');

		await screen.findByRole('table', { name: 'Documents entries' });
		const [docs, notices, onboarding] = entryGroups().map(
			(group) => within(group).getAllByRole('row')[0].textContent,
		);
		expect(docs).toContain('Glossary');
		expect(docs).toContain(
			'Classified by the app as Glossary: 2 of 3 of its files read as glossary',
		);
		expect(notices).toContain(
			'The app could not classify it (the fast model did not answer): it is read as Other until its kinds are chosen.',
		);
		expect(onboarding).toContain('To be classified');
		expect(onboarding).toContain('The app classifies it at the next documents run');
		expect(onboarding).not.toContain('auto');
	});

	it('shows a member each entry, its indexed files and what waits to be indexed', async () => {
		mockDocuments();
		at('/data?view=documents&tab=entries');

		await screen.findByRole('table', { name: 'Documents entries' });
		const [card] = entryGroups();
		expect(card.textContent).toContain(DOCS);
		expect(card.textContent).toContain('Both');
		expect(card.textContent).toContain('4 files listed, with subdirectories · not *draft*');
		const rows = within(card).getAllByRole('row');
		expect(rows[1].textContent).toContain('wwi_glossary.pdf');
		expect(rows[1].textContent).toContain('(version 17)');
		expect(
			within(rows[1])
				.getByRole('link', { name: 'Open wwi_glossary.pdf in the file browser' })
				.getAttribute('href'),
		).toBe(`/p/119/settings/fb/path/${DOCS}?file=wwi_glossary.pdf`);
		expect(rows[2].textContent).toContain('Indexed; extraction pending');
		const waiting = within(card).getByRole('list', {
			name: `Available for indexing in ${DOCS}`,
		});
		expect(waiting.textContent).toContain('Newwwi_codes.xlsx');
		expect(waiting.textContent).toContain('Changedwwi_handbook.md');
		expect(screen.getByText(/In no entry/)).toBeTruthy();
		expect(screen.getByText('wwi_old_notice.pdf')).toBeTruthy();
		expect(screen.getByText(/at its next run, Dec 06 2026/)).toBeTruthy();
		expect(screen.queryByRole('button', { name: 'Add files for indexing' })).toBeNull();
		expect(screen.queryByRole('button', { name: 'Index now' })).toBeNull();
		expect(screen.queryByRole('button', { name: `Remove ${DOCS}` })).toBeNull();
	});

	it("lists every entry's files and the files in no entry in one table, so they line up", async () => {
		mockDocuments();
		at('/data?view=documents&tab=entries');

		await screen.findByRole('table', { name: 'Documents entries' });
		expect(screen.getAllByRole('table')).toHaveLength(1);
		expect(
			entryGroups().map((group) => within(group).getAllByRole('heading')[0].textContent),
		).toEqual([DOCS, NOTICES, 'In no entry']);
		const [, , none] = entryGroups();
		expect(within(none).getAllByRole('row')[1].textContent).toContain('wwi_old_notice.pdf');
	});

	it('agrees the count of files an entry lists with its number', async () => {
		mockDocuments(
			[
				entry({
					path: `${DOCS}/wwi_glossary.pdf`,
					files: 1,
					directory: false,
					document_ids: ['doc-glossary'],
				}),
			],
			DOCUMENTS,
		);
		at('/data?view=documents&tab=entries');

		const table = await screen.findByRole('table', { name: 'Documents entries' });
		expect(table.textContent).toContain('1 file listed');
		expect(table.textContent).not.toContain('1 files');
	});

	/** The line under each entry's path, in the order of the entries. */
	const entryLines = (entries: number) =>
		entryGroups()
			.slice(0, entries)
			.map((group) => within(group).getByText(/listed/, { selector: 'p' }).textContent);

	it('says how a directory entry is read, and nothing of it for a file entry', async () => {
		mockDocuments(
			[
				entry({
					path: `${DOCS}/wwi_glossary.pdf`,
					files: 1,
					directory: false,
					document_ids: ['doc-glossary'],
				}),
				entry({
					path: NOTICES,
					files: 2,
					recursive: false,
					document_ids: ['doc-notice'],
					available: [
						{
							path: `${NOTICES}/wwi_recall_notice.pdf`,
							size: 51_200,
							modified: null,
							change: FileChange.New,
						},
					],
				}),
				entry({ path: `${DOCS}/orders`, files: 1, document_ids: ['doc-guide'] }),
			],
			DOCUMENTS,
		);
		at('/data?view=documents&tab=entries');

		await screen.findByRole('table', { name: 'Documents entries' });
		expect(entryLines(3)).toEqual([
			'1 file listed',
			'2 files listed, this directory only',
			'1 file listed, with subdirectories',
		]);
	});

	it('counts the files a folder entry shows, and says how many in it show under other entries', async () => {
		mockDocuments(
			[
				entry({
					path: DOCS,
					kinds: ['guide'],
					document_ids: ['doc-guide'],
					available: [
						{
							path: `${DOCS}/wwi_codes.xlsx`,
							size: 8_621,
							modified: null,
							change: FileChange.New,
						},
					],
				}),
				entry({
					path: `${DOCS}/wwi_glossary.pdf`,
					kinds: ['glossary'],
					files: 1,
					directory: false,
					document_ids: ['doc-glossary'],
				}),
				entry({
					path: `${DOCS}/wwi_handbook.md`,
					files: 1,
					directory: false,
					document_ids: ['doc-handbook'],
					available: [
						{
							path: `${DOCS}/wwi_handbook.md`,
							size: 4_305,
							modified: null,
							change: FileChange.Changed,
						},
					],
				}),
			],
			DOCUMENTS,
		);
		at('/data?view=documents&tab=entries');

		await screen.findByRole('table', { name: 'Documents entries' });
		const [folder] = entryGroups();
		expect(within(folder).getAllByRole('row')).toHaveLength(3);
		expect(entryLines(3)).toEqual([
			'2 files listed, with subdirectories; 2 more in it show under other entries',
			'1 file listed',
			'1 file listed',
		]);

		fireEvent.click(screen.getByRole('button', { name: 'Guide' }));
		expect(entryLines(2)).toEqual([
			'2 files listed, with subdirectories; 2 more in it show under other entries',
			'1 file listed',
		]);
	});

	it("opens a file's details in the Files tab from its name", async () => {
		mockDocuments();
		vi.spyOn(documentsApi, 'items').mockResolvedValue({ data: [], count: 0 });
		at('/data?view=documents&tab=entries');

		await screen.findByRole('table', { name: 'Documents entries' });
		fireEvent.click(screen.getByRole('button', { name: 'wwi_order_guide.docx' }));
		expect(params().get('tab')).toBe('files');
		expect(params().get('file')).toBe('doc-guide');
		expect(
			await screen.findByRole('region', { name: 'Details of wwi_order_guide.docx' }),
		).toBeTruthy();
		expect(row('wwi_order_guide.docx').getAttribute('aria-selected')).toBe('true');
	});

	it('lets a Data owner index now, remove an entry and open the add dialog', async () => {
		mockDocuments();
		const run = vi.spyOn(documentsApi, 'run').mockResolvedValue({
			job: { ...JOB, started: true },
		});
		const remove = vi.spyOn(documentsApi, 'removeEntry').mockResolvedValue({ data: [] });
		vi.spyOn(documentsApi, 'projectFiles').mockResolvedValue({
			data: [],
			count: 0,
			has_more: false,
		});
		at('/data?view=documents&tab=entries', ADMIN);

		fireEvent.click(await screen.findByRole('button', { name: 'Index now' }));
		await waitFor(() => expect(run).toHaveBeenCalled());

		fireEvent.click(await screen.findByRole('button', { name: `Remove ${DOCS}` }));
		const dialog = await screen.findByRole('dialog');
		expect(dialog.textContent).toContain('unless another entry covers them');
		fireEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));
		await waitFor(() => expect(remove).toHaveBeenCalledWith(DOCS));

		fireEvent.click(screen.getByRole('button', { name: 'Add files for indexing' }));
		expect(await screen.findByRole('heading', { name: 'Add files for indexing' })).toBeTruthy();
	});

	it('gives a Data scientist no add or index', async () => {
		mockDocuments();
		at('/data?view=documents&tab=entries', EDITOR);
		await screen.findByRole('table', { name: 'Documents entries' });
		expect(screen.queryByRole('button', { name: 'Index now' })).toBeNull();
	});

	it('says when the waiting files are read', () => {
		expect(jobText({ ...JOB, exists: false })).toContain('no documents job yet');
		expect(jobText({ ...JOB, next_run: null, schedule: null })).toContain('not scheduled');
	});

	it('says whether the job started when a part of its setup failed', () => {
		const error = 'ingest runs on 0 45 23 ? * MON-FRI; schedule it by hand';
		expect(jobErrorTitle({ ...JOB, started: true, error })).toContain('started');
		expect(jobErrorTitle({ ...JOB, started: false, error })).toContain('did not start');
	});
});

describe('Data > Documents read again', () => {
	const RETURNS = 'Resources/wwi_returns';
	const added = [...ENTRIES, entry({ path: RETURNS, kinds: ['auto'], files: 1 })];
	const flush = () => act(() => vi.advanceTimersByTimeAsync(0));
	const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

	beforeEach(() => {
		vi.useFakeTimers();
		// React Query tells the component about a fetch on a zero-delay timeout,
		// which fake timers postpone past the time a test advanced to.
		notifyManager.setScheduler(queueMicrotask);
	});

	afterEach(() => {
		notifyManager.setScheduler((callback) => setTimeout(callback, 0));
		vi.useRealTimers();
	});

	it('every few seconds while a run is under way, and the files once it ends', async () => {
		const running = { ...JOB, running: true };
		const entries = vi
			.spyOn(documentsApi, 'entries')
			.mockResolvedValueOnce({ data: ENTRIES, job: running })
			.mockResolvedValueOnce({ data: ENTRIES, job: running })
			.mockResolvedValue({ data: added, job: JOB });
		const list = vi
			.spyOn(documentsApi, 'list')
			.mockResolvedValue({ data: DOCUMENTS, count: DOCUMENTS.length });
		at('/data?view=documents&tab=entries', READER);
		await flush();
		expect([entries.mock.calls.length, list.mock.calls.length]).toEqual([1, 1]);

		await wait(DOCUMENTS_RUN_POLL_MS);
		expect([entries.mock.calls.length, list.mock.calls.length]).toEqual([2, 1]);

		await wait(DOCUMENTS_RUN_POLL_MS);
		expect([entries.mock.calls.length, list.mock.calls.length]).toEqual([3, 2]);
		expect(screen.getByRole('heading', { name: RETURNS })).toBeTruthy();

		await wait(DOCUMENTS_RUN_POLL_MS * 3);
		expect([entries.mock.calls.length, list.mock.calls.length]).toEqual([3, 2]);
	});

	it('when the page is shown again, however recently they were read', async () => {
		const entries = vi
			.spyOn(documentsApi, 'entries')
			.mockResolvedValueOnce({ data: ENTRIES, job: JOB })
			.mockResolvedValue({ data: added, job: JOB });
		const list = vi
			.spyOn(documentsApi, 'list')
			.mockResolvedValue({ data: DOCUMENTS, count: DOCUMENTS.length });
		renderWithMe(<DocumentsDataView />, READER, '/data?view=documents&tab=entries', 60_000);
		await flush();
		expect(screen.queryByRole('heading', { name: RETURNS })).toBeNull();

		await wait(DOCUMENTS_RUN_POLL_MS * 3);
		expect([entries.mock.calls.length, list.mock.calls.length]).toEqual([1, 1]);

		act(() => {
			window.dispatchEvent(new Event('visibilitychange'));
		});
		await flush();
		expect([entries.mock.calls.length, list.mock.calls.length]).toEqual([2, 2]);
		expect(screen.getByRole('heading', { name: RETURNS })).toBeTruthy();
	});
});
