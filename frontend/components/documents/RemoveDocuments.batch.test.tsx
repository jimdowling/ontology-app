// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { documentsApi } from '@/api/documents';
import { DOCUMENTS, JOB, mockDocuments } from '@/test/documentsData';
import { ADMIN, renderWithMe } from '@/test/renderWithMe';
import type { DocumentRemoval, RemovalCounts } from '@/types/documents';
import { DocumentsDataView } from './DocumentsDataView';

// One file a request, so that two chosen files are more than one request takes.
vi.mock('@/api/documents', async (original) => ({
	...(await original<typeof import('@/api/documents')>()),
	DOCUMENT_REMOVE_LIMIT: 1,
}));

const COUNTS: RemovalCounts = {
	files: 1,
	passages: 7,
	removed: { Term: 1 },
	statements: 1,
	certified: 0,
	shared: 1,
	kept: 0,
};

const answer = (ids: string[], dryRun: boolean): DocumentRemoval => ({
	dry_run: dryRun,
	files: ids.map((id) => ({
		asked: id,
		id,
		path: DOCUMENTS.find((document) => document.id === id)?.path ?? null,
		leaves: true,
		reason: null,
		passages: dryRun ? 7 : null,
	})),
	counts: dryRun ? COUNTS : null,
});

const select = (name: string) =>
	fireEvent.click(screen.getByRole('checkbox', { name: `Select ${name}` }));

const chooseTwo = async () => {
	renderWithMe(<DocumentsDataView />, ADMIN, '/data?view=documents&tab=entries');
	await screen.findByRole('table', { name: 'Documents entries' });
	select('wwi_glossary.pdf');
	select('wwi_handbook.md');
	fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
	return screen.findByRole('dialog');
};

beforeEach(() => localStorage.clear());

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
});

describe('removing more files than one request takes', () => {
	it('counts and removes the first files alone, and keeps the others chosen', async () => {
		mockDocuments();
		const remove = vi.spyOn(documentsApi, 'remove').mockImplementation(async (ids, dryRun) => ({
			data: answer(ids, dryRun),
			job: dryRun ? null : { ...JOB, started: true },
		}));

		const dialog = await chooseTwo();

		await within(dialog).findByText(/1 file leaves the index and the ontology/);
		expect(dialog.textContent).toContain('Remove 1 file?');
		expect(dialog.textContent).toContain(
			'Only the first file of the 2 chosen is removed now; the others stay chosen for the next removal.',
		);
		// The shared statement is counted once, by the one dry run of what is removed.
		expect(dialog.textContent).toContain(
			'1 statement other documents state too stays with a source fewer.',
		);
		expect(remove).toHaveBeenCalledTimes(1);
		expect(remove).toHaveBeenCalledWith(['doc-glossary'], true);

		fireEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));

		await waitFor(() => expect(remove).toHaveBeenLastCalledWith(['doc-glossary'], false));
		expect(remove).toHaveBeenCalledTimes(2);
		await waitFor(() => expect(screen.getByText('1 selected')).toBeTruthy());
		expect(
			(screen.getByRole('checkbox', { name: 'Select wwi_handbook.md' }) as HTMLInputElement)
				.checked,
		).toBe(true);
	});

	it('never removes a file whose dry run did not answer', async () => {
		mockDocuments();
		const remove = vi.spyOn(documentsApi, 'remove').mockImplementation(async (ids, dryRun) =>
			ids.includes('doc-handbook')
				? ({
						message: 'The ontology is being updated.',
						error: true,
						status: 423,
					} as never)
				: { data: answer(ids, dryRun), job: { ...JOB, started: true } },
		);

		const dialog = await chooseTwo();
		await within(dialog).findByText(/1 file leaves the index and the ontology/);
		fireEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));

		await waitFor(() => expect(screen.getByText('1 selected')).toBeTruthy());
		expect(remove.mock.calls).toEqual([
			[['doc-glossary'], true],
			[['doc-glossary'], false],
		]);
		expect(screen.queryByRole('list', { name: 'Not removed' })).toBeNull();
	});
});
