// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { documentsApi } from '@/api/documents';
import { notify } from '@/common/notifier';
import { DocumentState } from '@/enums/documents';
import { IndexedFilesSection } from '@/components/explorationPage/IndexedFilesSection';
import { DOCUMENTS, JOB, mockDocuments } from '@/test/documentsData';
import { ADMIN, READER, renderWithMe } from '@/test/renderWithMe';
import type { DocumentRemoval, DocumentsJob, RemovalCounts } from '@/types/documents';
import { DocumentsDataView } from './DocumentsDataView';

const COUNTS: RemovalCounts = {
	files: 2,
	passages: 19,
	removed: { Term: 2, BusinessRule: 1, ABOUT: 2 },
	statements: 5,
	certified: 1,
	shared: 3,
	kept: 0,
};

const removal = (ids: string[], dryRun: boolean, failed: string[] = []) => ({
	data: answer(ids, dryRun, failed),
	job: dryRun ? null : { ...JOB, started: true },
});

const answer = (ids: string[], dryRun: boolean, failed: string[]): DocumentRemoval => ({
	dry_run: dryRun,
	files: ids.map((id) => ({
		asked: id,
		id,
		path: DOCUMENTS.find((document) => document.id === id)?.path ?? null,
		leaves: !failed.includes(id),
		reason: failed.includes(id)
			? 'The entry Resources/wwi_documents cannot leave it out: A pattern is longer than 1000 characters.'
			: null,
		passages: dryRun ? 7 : null,
	})),
	counts: dryRun ? COUNTS : null,
});

const entriesTab = async () => {
	await screen.findByRole('table', { name: 'Documents entries' });
};

const select = (name: string) =>
	fireEvent.click(screen.getByRole('checkbox', { name: `Select ${name}` }));

beforeEach(() => localStorage.clear());

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
});

describe('removing documents from Data > Documents', () => {
	it('counts what leaves with a dry run, then removes the files chosen', async () => {
		mockDocuments();
		const remove = vi
			.spyOn(documentsApi, 'remove')
			.mockImplementation(async (ids, dryRun) => removal(ids, dryRun));
		renderWithMe(<DocumentsDataView />, ADMIN, '/data?view=documents&tab=entries');
		await entriesTab();

		select('wwi_glossary.pdf');
		select('wwi_handbook.md');
		expect(screen.getByText('2 selected')).toBeTruthy();
		fireEvent.click(screen.getByRole('button', { name: 'Remove' }));

		const dialog = await screen.findByRole('dialog');
		await within(dialog).findByText(/2 files leave the index and the ontology/);
		expect(remove).toHaveBeenLastCalledWith(['doc-glossary', 'doc-handbook'], true);
		expect(dialog.textContent).toContain(
			'Leaving: 19 passages and 5 statements (About 2, Business rule 1, Term 2).',
		);
		expect(dialog.textContent).toContain(
			'Staying: 1 certified statement, which loses its source and keeps its certification.',
		);
		expect(dialog.textContent).toContain(
			'3 statements other documents state too stay with a source fewer.',
		);

		vi.spyOn(documentsApi, 'list').mockResolvedValue({
			data: DOCUMENTS.map((document) =>
				['doc-glossary', 'doc-handbook'].includes(document.id)
					? { ...document, state: DocumentState.Removing }
					: document,
			),
			count: DOCUMENTS.length,
		});
		fireEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));

		await waitFor(() =>
			expect(remove).toHaveBeenLastCalledWith(['doc-glossary', 'doc-handbook'], false),
		);
		await waitFor(() => expect(screen.queryByText('2 selected')).toBeNull());
		await waitFor(() => expect(screen.getAllByText('Leaves at the next run')).toHaveLength(3));
		const glossary = screen.getByRole('checkbox', {
			name: 'Select wwi_glossary.pdf',
		}) as HTMLInputElement;
		expect(glossary.disabled).toBe(true);
	});

	it('says one file leaves, in the singular', async () => {
		mockDocuments();
		vi.spyOn(documentsApi, 'remove').mockImplementation(async (ids, dryRun) => ({
			data: { ...answer(ids, dryRun, []), counts: dryRun ? { ...COUNTS, files: 1 } : null },
			job: null,
		}));
		renderWithMe(<DocumentsDataView />, ADMIN, '/data?view=documents&tab=entries');
		await entriesTab();

		select('wwi_glossary.pdf');
		fireEvent.click(screen.getByRole('button', { name: 'Remove' }));

		const dialog = await screen.findByRole('dialog');
		await within(dialog).findByText(
			"1 file leaves the index and the ontology. The file stays in the project's file system.",
		);
		expect(dialog.textContent).toContain('Remove 1 file?');
	});

	it('keeps a file it could not remove chosen, with the reason', async () => {
		mockDocuments();
		vi.spyOn(documentsApi, 'remove').mockImplementation(async (ids, dryRun) =>
			removal(ids, dryRun, ['doc-handbook']),
		);
		renderWithMe(<DocumentsDataView />, ADMIN, '/data?view=documents&tab=entries');
		await entriesTab();

		select('wwi_glossary.pdf');
		select('wwi_handbook.md');
		fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
		const dialog = await screen.findByRole('dialog');
		await within(dialog).findByText(/2 files leave/);
		fireEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));

		const reasons = await screen.findByRole('list', { name: 'Not removed' });
		expect(reasons.textContent).toContain('wwi_handbook.md: The entry Resources/wwi_documents');
		expect(screen.getByText('1 selected')).toBeTruthy();
		expect(
			(screen.getByRole('checkbox', { name: 'Select wwi_handbook.md' }) as HTMLInputElement)
				.checked,
		).toBe(true);
		expect(
			(screen.getByRole('checkbox', { name: 'Select wwi_glossary.pdf' }) as HTMLInputElement)
				.checked,
		).toBe(false);
	});

	it('confirms only the files the dry run said leave, and keeps the refused one chosen', async () => {
		mockDocuments();
		const remove = vi.spyOn(documentsApi, 'remove').mockImplementation(async (ids, dryRun) => ({
			data: {
				...answer(ids, dryRun, ['doc-handbook']),
				counts: dryRun ? { ...COUNTS, files: 1 } : null,
			},
			job: dryRun ? null : { ...JOB, started: true },
		}));
		renderWithMe(<DocumentsDataView />, ADMIN, '/data?view=documents&tab=entries');
		await entriesTab();

		select('wwi_glossary.pdf');
		select('wwi_handbook.md');
		fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
		const dialog = await screen.findByRole('dialog');
		await within(dialog).findByText(/1 file leaves the index and the ontology/);
		expect(dialog.textContent).toContain('Remove 1 file?');
		expect(dialog.textContent).toContain(
			'1 file chosen cannot be removed and stays chosen; the reason is under the list.',
		);
		const reasons = screen.getByRole('list', { name: 'Not removed' });
		expect(reasons.textContent).toContain('wwi_handbook.md: The entry Resources/wwi_documents');

		fireEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));

		await waitFor(() => expect(remove).toHaveBeenLastCalledWith(['doc-glossary'], false));
		await waitFor(() => expect(screen.getByText('1 selected')).toBeTruthy());
		expect(
			(screen.getByRole('checkbox', { name: 'Select wwi_handbook.md' }) as HTMLInputElement)
				.checked,
		).toBe(true);
		expect(screen.getByRole('list', { name: 'Not removed' }).textContent).toContain(
			'wwi_handbook.md: The entry Resources/wwi_documents',
		);
	});

	it('says why the dry run could not count, and removes nothing', async () => {
		mockDocuments();
		const remove = vi.spyOn(documentsApi, 'remove').mockResolvedValue({
			message: 'The ontology is being updated by a job; try again in 4 s.',
			error: true,
			status: 423,
		} as never);
		renderWithMe(<DocumentsDataView />, ADMIN, '/data?view=documents&tab=entries');
		await entriesTab();

		select('wwi_glossary.pdf');
		fireEvent.click(screen.getByRole('button', { name: 'Remove' }));

		const dialog = await screen.findByRole('dialog');
		expect((await within(dialog).findByRole('alert')).textContent).toContain(
			'try again in 4 s',
		);
		expect(within(dialog).getByRole('button', { name: 'Count again' })).toBeTruthy();
		expect(remove).toHaveBeenCalledTimes(1);
		expect(remove).toHaveBeenCalledWith(['doc-glossary'], true);
	});

	it.each([
		[
			'why the documents job did not start',
			{ error: 'RuntimeError: the cluster has no room for the execution' },
			'error',
			'The documents job did not start: RuntimeError: the cluster has no room for the execution',
		],
		[
			'that the run under way reads the removal',
			{ running: true },
			'success',
			'A documents run is under way: it reads the removal when it is done and takes them out.',
		],
		[
			'that the documents job started',
			{ started: true, running: true },
			'success',
			'The documents job started and takes them out.',
		],
	] as const)('says %s once the files are removed', async (_, job, variant, message) => {
		mockDocuments();
		vi.spyOn(documentsApi, 'remove').mockImplementation(async (ids, dryRun) => ({
			data: answer(ids, dryRun, []),
			job: dryRun ? null : ({ ...JOB, ...job } as DocumentsJob),
		}));
		const error = vi.spyOn(notify, 'error');
		const success = vi.spyOn(notify, 'success');
		renderWithMe(<DocumentsDataView />, ADMIN, '/data?view=documents&tab=entries');
		await entriesTab();

		select('wwi_glossary.pdf');
		fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
		const dialog = await screen.findByRole('dialog');
		fireEvent.click(await within(dialog).findByRole('button', { name: 'Remove' }));

		const shown = variant === 'error' ? error : success;
		await waitFor(() => expect(shown).toHaveBeenCalledWith('1 file leaving', message));
		expect(variant === 'error' ? success : error).not.toHaveBeenCalled();
	});

	it('offers a checkbox per indexed file of the Files tab, none to one leaving', async () => {
		mockDocuments();
		renderWithMe(<DocumentsDataView />, ADMIN, '/data?view=documents');
		await screen.findByRole('tree', { name: 'Indexed files' });

		fireEvent.click(screen.getByRole('treeitem', { name: /^wwi_documents/ }));
		select('wwi_glossary.pdf');

		expect(screen.getByText('1 selected')).toBeTruthy();
		expect(screen.queryByRole('checkbox', { name: /wwi_codes/ })).toBeNull();
		fireEvent.click(screen.getByRole('treeitem', { name: /^owner/ }));
		fireEvent.click(screen.getByRole('treeitem', { name: /^old/ }));
		const leaving = screen.getByRole('checkbox', {
			name: 'Select wwi_old_notice.pdf',
		}) as HTMLInputElement;
		expect(leaving.disabled).toBe(true);
	});

	it('gives a reader no checkbox and no bar', async () => {
		mockDocuments();
		renderWithMe(<DocumentsDataView />, READER, '/data?view=documents&tab=entries');
		await entriesTab();

		expect(screen.queryAllByRole('checkbox')).toEqual([]);
		expect(screen.queryByRole('button', { name: 'Remove' })).toBeNull();
	});
});

describe("removing documents from Exploration's indexed files", () => {
	it('offers the checkboxes and the bar to a Data owner only', async () => {
		mockDocuments();
		const { unmount } = renderWithMe(<IndexedFilesSection />, ADMIN);
		await screen.findByRole('table', { name: 'Indexed files by entry' });

		select('wwi_glossary.pdf');
		expect(screen.getByText('1 selected')).toBeTruthy();
		unmount();

		renderWithMe(<IndexedFilesSection />, READER);
		await screen.findByRole('table', { name: 'Indexed files by entry' });
		expect(screen.queryAllByRole('checkbox')).toEqual([]);
	});
});
