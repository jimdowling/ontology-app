// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { documentsApi } from '@/api/documents';
import { ADMIN, renderWithMe } from '@/test/renderWithMe';
import type { FileClass, FileCount, FileSelection, ProjectFile } from '@/types/documents';
import { AddDocumentsDialog } from './AddDocumentsDialog';

const ROOT = 'Resources/wwi_documents';

const entry = (path: string, dir: boolean): ProjectFile => ({
	path,
	name: path.split('/').pop() ?? path,
	dir,
	size: dir ? 0 : 8_258,
	modified: null,
});

const LISTINGS: Record<string, ProjectFile[]> = {
	'': [entry('Resources', true), entry('Users', true)],
	Resources: [entry(ROOT, true)],
	[ROOT]: [
		entry(`${ROOT}/wwi_glossary.pdf`, false),
		entry(`${ROOT}/wwi_order_guide.docx`, false),
		entry(`${ROOT}/notices`, true),
	],
};

const counted = (selection: FileSelection, readable: number, passages: number): FileCount => ({
	path: selection.path,
	files: readable + 1,
	matched: readable,
	readable,
	bytes: readable * 10_000,
	passages_estimate: passages,
	by_extension: { pdf: readable },
	matched_sample: ['wwi_returns_notice.pdf', 'wwi_closing_notice.pdf'],
	left_out_sample: ['logo.png'],
	truncated: false,
});

const mocked = ({ notices = [3, 7] as [number, number] } = {}) => {
	vi.spyOn(documentsApi, 'projectFiles').mockImplementation(async (path) => ({
		data: LISTINGS[path] ?? [],
		count: (LISTINGS[path] ?? []).length,
		has_more: false,
	}));
	const count = vi.spyOn(documentsApi, 'countFiles').mockImplementation(async (selection) => ({
		data: selection.path.endsWith('notices')
			? counted(selection, ...notices)
			: counted(selection, 1, 1),
	}));
	const classify = vi.spyOn(documentsApi, 'classify').mockResolvedValue({ data: [] });
	return { count, classify };
};

const ANSWERS: FileClass[] = [
	{
		path: `${ROOT}/wwi_glossary.pdf`,
		kinds: ['glossary'],
		reason: 'Terms and codes',
		read: true,
	},
	{ path: `${ROOT}/wwi_order_guide.docx`, kinds: ['guide'], reason: 'Steps', read: true },
	{
		path: `${ROOT}/notices/wwi_returns_notice.pdf`,
		kinds: ['other'],
		reason: 'A notice',
		read: true,
	},
	{
		path: `${ROOT}/notices/wwi_closing_notice.pdf`,
		kinds: ['other'],
		reason: 'A notice',
		read: false,
	},
];

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
});

const choose = async (...names: string[]) => {
	await openWwiDocuments();
	for (const name of names)
		fireEvent.click(await screen.findByRole('checkbox', { name: `Choose ${ROOT}/${name}` }));
};

const openWwiDocuments = async () => {
	fireEvent.click(await screen.findByRole('button', { name: 'Open Resources' }));
	fireEvent.click(await screen.findByRole('button', { name: 'Open wwi_documents' }));
};

const kind = (path: string) => (within(row(path)).getByRole('combobox') as HTMLSelectElement).value;

const row = (path: string) => {
	const list = screen.getByRole('list', { name: 'Chosen files' });
	const found = within(list)
		.getAllByRole('listitem')
		.find((li) => li.textContent?.includes(path));
	if (found == null) throw new Error(`no row for ${path}`);
	return found;
};

describe('the Add files for indexing dialog', () => {
	it('classifies what is chosen on its own, reruns on Classify, and adds them', async () => {
		const { classify } = mocked();
		classify.mockResolvedValue({ data: ANSWERS });
		const add = vi.spyOn(documentsApi, 'addEntries').mockResolvedValue({
			data: [],
			job: {
				name: 'sales-ontology-documents',
				exists: true,
				created: true,
				started: true,
				running: true,
				schedule: '0 30 2 * * ?',
				next_run: null,
				error: null,
			},
		});
		const added = vi.fn();
		renderWithMe(<AddDocumentsDialog open onClose={vi.fn()} onAdded={added} />, ADMIN);

		await choose('wwi_glossary.pdf', 'wwi_order_guide.docx', 'notices');
		expect(screen.getByText(/Every file chosen here is indexed for search/)).toBeTruthy();
		await waitFor(() =>
			expect(
				screen.getByText('5 files, about 9 passages, will be indexed for search.'),
			).toBeTruthy(),
		);
		await waitFor(() =>
			expect(row('wwi_glossary.pdf').textContent).toContain('Terms and codes'),
		);
		expect(classify).toHaveBeenCalledTimes(1);
		expect(classify).toHaveBeenCalledWith(
			ANSWERS.map((answer) => answer.path),
			true,
		);
		expect(kind('wwi_glossary.pdf')).toBe('glossary');
		expect(kind('wwi_order_guide.docx')).toBe('guide');
		expect(kind(`${ROOT}/notices`)).toBe('other');
		expect(row(`${ROOT}/notices`).textContent).toContain('2 of 2 of its files read as Other');
		// What the model was given, and the count route's estimate, said as they are.
		expect(row('wwi_glossary.pdf').textContent).toContain(
			'Classified by the beginning of its text',
		);
		expect(row('wwi_glossary.pdf').textContent).toContain(
			'The documents job can read it: about 1 passage, estimated from its size',
		);
		expect(row(`${ROOT}/notices`).textContent).toContain(
			'Classified by the text of 1 and the names of 1 of 2 files in it',
		);
		expect(row(`${ROOT}/notices`).textContent).toContain(
			'The documents job can read 3 of its 4 files: about 7 passages, estimated from their sizes',
		);
		expect(row(`${ROOT}/notices`).textContent).not.toContain('file read');
		const add_button = screen.getByRole('button', { name: 'Add and read now' });

		fireEvent.change(within(row('wwi_order_guide.docx')).getByRole('combobox'), {
			target: { value: 'both' },
		});
		fireEvent.click(screen.getByRole('checkbox', { name: 'Read the beginning of each file' }));
		expect(row('wwi_order_guide.docx').textContent).not.toContain('Classified by');
		classify.mockResolvedValue({
			data: ANSWERS.map((answer) => ({ ...answer, reason: 'By its name', read: false })),
		});
		fireEvent.click(screen.getByRole('button', { name: 'Classify' }));
		await waitFor(() => expect(row('wwi_glossary.pdf').textContent).toContain('By its name'));
		expect(row('wwi_glossary.pdf').textContent).toContain('Classified by its name only');
		expect(row(`${ROOT}/notices`).textContent).toContain(
			'Classified by the names of 2 files in it',
		);
		expect(classify).toHaveBeenLastCalledWith(
			[
				`${ROOT}/wwi_glossary.pdf`,
				`${ROOT}/notices/wwi_returns_notice.pdf`,
				`${ROOT}/notices/wwi_closing_notice.pdf`,
			],
			false,
		);
		expect(kind('wwi_order_guide.docx')).toBe('both');

		// Another selection of the directory's files is asked about again.
		fireEvent.click(
			within(row(`${ROOT}/notices`)).getByRole('checkbox', {
				name: 'Include subdirectories',
			}),
		);
		expect(kind(`${ROOT}/notices`)).toBe('');
		await waitFor(() => expect(classify).toHaveBeenCalledTimes(3));
		expect(classify).toHaveBeenLastCalledWith(
			[`${ROOT}/notices/wwi_returns_notice.pdf`, `${ROOT}/notices/wwi_closing_notice.pdf`],
			false,
		);
		await waitFor(() => expect((add_button as HTMLButtonElement).disabled).toBe(false));
		fireEvent.click(add_button);
		await waitFor(() => expect(added).toHaveBeenCalled());
		expect(classify).toHaveBeenCalledTimes(3);
		expect(add).toHaveBeenCalledWith(
			[
				{
					path: `${ROOT}/wwi_glossary.pdf`,
					kinds: ['glossary'],
					recursive: true,
					include: [],
					exclude: [],
				},
				{
					path: `${ROOT}/wwi_order_guide.docx`,
					kinds: ['glossary', 'guide'],
					recursive: true,
					include: [],
					exclude: [],
				},
				{
					path: `${ROOT}/notices`,
					kinds: ['other'],
					recursive: false,
					include: [],
					exclude: [],
				},
			],
			true,
		);
	});

	it('keeps the kind a member chose before the answer and drops a removed item', async () => {
		const { classify } = mocked();
		let answer: (value: { data: FileClass[] }) => void = () => undefined;
		classify.mockReturnValue(new Promise((resolve) => (answer = resolve)));
		renderWithMe(<AddDocumentsDialog open onClose={vi.fn()} />, ADMIN);

		await choose('wwi_glossary.pdf', 'wwi_order_guide.docx');
		await waitFor(() => expect(classify).toHaveBeenCalledTimes(1));
		fireEvent.change(within(row('wwi_order_guide.docx')).getByRole('combobox'), {
			target: { value: 'both' },
		});
		fireEvent.click(screen.getByRole('button', { name: `Remove ${ROOT}/wwi_glossary.pdf` }));
		await act(async () => answer({ data: ANSWERS }));

		expect(kind('wwi_order_guide.docx')).toBe('both');
		expect(row('wwi_order_guide.docx').textContent).not.toContain('Steps');
		expect(
			within(screen.getByRole('list', { name: 'Chosen files' })).getAllByRole('listitem'),
		).toHaveLength(1);

		classify.mockResolvedValue({ data: ANSWERS });
		fireEvent.click(
			await screen.findByRole('checkbox', { name: `Choose ${ROOT}/wwi_glossary.pdf` }),
		);
		await waitFor(() => expect(kind('wwi_glossary.pdf')).toBe('glossary'));
		expect(classify).toHaveBeenCalledTimes(2);
		expect(classify).toHaveBeenLastCalledWith([`${ROOT}/wwi_glossary.pdf`], true);
	});

	it('sends names only when Read the beginning of each file is cleared first', async () => {
		const { classify } = mocked();
		renderWithMe(<AddDocumentsDialog open onClose={vi.fn()} />, ADMIN);
		await openWwiDocuments();
		fireEvent.click(screen.getByRole('checkbox', { name: 'Read the beginning of each file' }));
		fireEvent.click(
			await screen.findByRole('checkbox', { name: `Choose ${ROOT}/wwi_glossary.pdf` }),
		);
		await waitFor(() =>
			expect(classify).toHaveBeenCalledWith([`${ROOT}/wwi_glossary.pdf`], false),
		);

		fireEvent.click(
			screen.getByRole('checkbox', { name: `Choose ${ROOT}/wwi_order_guide.docx` }),
		);
		await waitFor(() => expect(classify).toHaveBeenCalledTimes(2));
		expect(classify).toHaveBeenLastCalledWith([`${ROOT}/wwi_order_guide.docx`], false);
	});

	const NOTICE_SAMPLE = [
		`${ROOT}/notices/wwi_returns_notice.pdf`,
		`${ROOT}/notices/wwi_closing_notice.pdf`,
	];

	/** The count of the notices directory, answered when the test says. */
	const countLater = (count: ReturnType<typeof mocked>['count']) => {
		let answer: () => void = () => undefined;
		count.mockImplementation(
			(selection) =>
				new Promise((resolve) => {
					answer = () => resolve({ data: counted(selection, 3, 7) });
				}),
		);
		return () => answer();
	};

	it('sends names only when the member clears reading the text while a directory is counted', async () => {
		const { count, classify } = mocked();
		const answerCount = countLater(count);
		renderWithMe(<AddDocumentsDialog open onClose={vi.fn()} />, ADMIN);

		await choose('notices');
		await waitFor(() => expect(count).toHaveBeenCalled());
		fireEvent.click(screen.getByRole('checkbox', { name: 'Read the beginning of each file' }));
		await act(async () => answerCount());

		await waitFor(() => expect(classify).toHaveBeenCalledWith(NOTICE_SAMPLE, false));
		expect(classify).toHaveBeenCalledTimes(1);
	});

	it('sends nothing for a directory removed while it is counted', async () => {
		const { count, classify } = mocked();
		const answerCount = countLater(count);
		renderWithMe(<AddDocumentsDialog open onClose={vi.fn()} />, ADMIN);

		await choose('notices');
		await waitFor(() => expect(count).toHaveBeenCalled());
		fireEvent.click(screen.getByRole('button', { name: `Remove ${ROOT}/notices` }));
		await act(async () => answerCount());

		expect(classify).not.toHaveBeenCalled();
	});

	it('sends nothing once the dialog is closed while a directory is counted', async () => {
		const { count, classify } = mocked();
		const answerCount = countLater(count);
		const closed = vi.fn();
		renderWithMe(<AddDocumentsDialog open onClose={closed} />, ADMIN);

		await choose('notices');
		await waitFor(() => expect(count).toHaveBeenCalled());
		fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
		expect(closed).toHaveBeenCalled();
		await act(async () => answerCount());

		expect(classify).not.toHaveBeenCalled();
	});

	it('drops an answer for the files a directory selected before, and asks for the new ones', async () => {
		const { classify } = mocked();
		let answerFirst: (value: { data: FileClass[] }) => void = () => undefined;
		classify
			.mockReturnValueOnce(new Promise((resolve) => (answerFirst = resolve)))
			.mockResolvedValueOnce({
				data: NOTICE_SAMPLE.map((path) => ({
					path,
					kinds: ['guide'],
					reason: 'Steps',
					read: true,
				})),
			});
		renderWithMe(<AddDocumentsDialog open onClose={vi.fn()} />, ADMIN);

		await choose('notices');
		await waitFor(() => expect(classify).toHaveBeenCalledTimes(1));
		fireEvent.click(
			within(row(`${ROOT}/notices`)).getByRole('checkbox', {
				name: 'Include subdirectories',
			}),
		);
		await waitFor(() => expect(classify).toHaveBeenCalledTimes(2));
		await waitFor(() => expect(kind(`${ROOT}/notices`)).toBe('guide'));
		await act(async () => answerFirst({ data: ANSWERS }));

		expect(kind(`${ROOT}/notices`)).toBe('guide');
		expect(row(`${ROOT}/notices`).textContent).toContain('2 of 2 of its files read as Guide');
	});

	it('keeps the kind the member chose when a directory selects other files', async () => {
		const { classify } = mocked();
		classify.mockResolvedValue({ data: ANSWERS });
		renderWithMe(<AddDocumentsDialog open onClose={vi.fn()} />, ADMIN);

		await choose('notices');
		await waitFor(() => expect(kind(`${ROOT}/notices`)).toBe('other'));
		fireEvent.change(within(row(`${ROOT}/notices`)).getByRole('combobox'), {
			target: { value: 'glossary' },
		});
		fireEvent.click(
			within(row(`${ROOT}/notices`)).getByRole('checkbox', {
				name: 'Include subdirectories',
			}),
		);
		await act(async () => new Promise((resolve) => setTimeout(resolve, 500)));

		expect(kind(`${ROOT}/notices`)).toBe('glossary');
		expect(classify).toHaveBeenCalledTimes(1);
	});

	it('turns words into patterns a directory then reads, and warns of a large one', async () => {
		const { count } = mocked({ notices: [340, 6_100] });
		const patterns = vi.spyOn(documentsApi, 'patterns').mockResolvedValue({
			data: {
				include: ['*.pdf'],
				exclude: ['*draft*'],
				explanation: 'PDF files, without drafts',
				count: counted(
					{ path: `${ROOT}/notices`, recursive: true, include: [], exclude: [] },
					2,
					2,
				),
			},
		});
		renderWithMe(<AddDocumentsDialog open onClose={vi.fn()} />, ADMIN);
		await choose('notices');

		const warning = await screen.findByRole('status');
		expect(warning.textContent).toContain('These 340 files make about 6,100 passages');
		expect(warning.textContent).not.toContain('OpenSearch');

		const notices = row(`${ROOT}/notices`);
		fireEvent.change(within(notices).getByRole('textbox', { name: 'Which files of notices' }), {
			target: { value: 'only the PDFs, not drafts' },
		});
		fireEvent.click(within(notices).getByRole('button', { name: 'Turn into patterns' }));
		const proposal = await within(notices).findByLabelText('Patterns for notices');
		expect(patterns).toHaveBeenCalledWith(`${ROOT}/notices`, true, 'only the PDFs, not drafts');
		expect(proposal.textContent).toContain('2 of 3 files match');
		fireEvent.click(within(proposal).getByRole('button', { name: 'Use these' }));
		await waitFor(() =>
			expect(count).toHaveBeenLastCalledWith({
				path: `${ROOT}/notices`,
				recursive: true,
				include: ['*.pdf'],
				exclude: ['*draft*'],
			}),
		);
		expect(notices.textContent).toContain('*draft*');
	});

	it('agrees each count of files and passages with its number', async () => {
		mocked({ notices: [0, 1] });
		vi.spyOn(documentsApi, 'patterns').mockResolvedValue({
			data: {
				include: ['*.pdf'],
				exclude: [],
				explanation: 'PDF files',
				count: counted(
					{ path: `${ROOT}/notices`, recursive: true, include: [], exclude: [] },
					0,
					0,
				),
			},
		});
		renderWithMe(<AddDocumentsDialog open onClose={vi.fn()} />, ADMIN);
		await choose('notices');

		const notices = row(`${ROOT}/notices`);
		await waitFor(() =>
			expect(notices.textContent).toContain(
				'The documents job can read 0 of its 1 file: about 1 passage, estimated from their sizes',
			),
		);
		fireEvent.change(within(notices).getByRole('textbox', { name: 'Which files of notices' }), {
			target: { value: 'only the PDFs' },
		});
		fireEvent.click(within(notices).getByRole('button', { name: 'Turn into patterns' }));
		const proposal = await within(notices).findByLabelText('Patterns for notices');
		expect(proposal.textContent).toContain('0 of 1 file match');
	});
});
