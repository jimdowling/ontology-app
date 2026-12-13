// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { documentsApi } from '@/api/documents';
import { notify } from '@/common/notifier';
import { Permission } from '@/enums/auth';
import { DocumentState, Extracted } from '@/enums/documents';
import { DOCUMENTS, JOB, mockDocuments } from '@/test/documentsData';
import { ADMIN, renderWithMe } from '@/test/renderWithMe';
import type { Me } from '@/types/auth';
import type { DocumentDeletion, RemovalCounts } from '@/types/documents';
import { DocumentsDataView } from './DocumentsDataView';

/** The system's owner, who alone holds the permission to delete files. */
const OWNER: Me = { ...ADMIN, permissions: [Permission.DocumentDelete] };

const counts = (extracted: Extracted[]): RemovalCounts => ({
	files: 2,
	passages: extracted.includes(Extracted.Passages) ? 19 : 0,
	removed: extracted.includes(Extracted.Statements) ? { Term: 2, BusinessRule: 1 } : {},
	statements: extracted.includes(Extracted.Statements) ? 3 : 0,
	certified: extracted.includes(Extracted.Statements) ? 1 : 0,
	shared: 0,
	kept: 0,
});

const answer = (
	ids: string[],
	extracted: Extracted[],
	dryRun: boolean,
	failed: string[] = [],
): DocumentDeletion => ({
	dry_run: dryRun,
	extracted,
	files: ids.map((id) => ({
		asked: id,
		id,
		path: DOCUMENTS.find((document) => document.id === id)?.path ?? null,
		deletes: !failed.includes(id),
		reason: failed.includes(id) ? "The app may not read another member's home" : null,
		kept: failed.includes(id)
			? null
			: Object.values(Extracted).filter((part) => !extracted.includes(part)),
		passages: dryRun && extracted.includes(Extracted.Passages) ? 7 : null,
	})),
	counts: dryRun ? { ...counts(extracted), files: ids.length - failed.length } : null,
});

const deletion = (
	ids: string[],
	extracted: Extracted[],
	dryRun: boolean,
	failed: string[] = [],
) => ({
	data: answer(ids, extracted, dryRun, failed),
	job: dryRun ? null : { ...JOB, started: true },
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

describe("deleting documents' files from Data > Documents", () => {
	it('offers Delete files to the owner of the system only', async () => {
		mockDocuments();
		renderWithMe(<DocumentsDataView />, ADMIN, '/data?view=documents&tab=entries');
		await entriesTab();

		select('wwi_glossary.pdf');

		expect(screen.getByRole('button', { name: 'Remove' })).toBeTruthy();
		expect(screen.queryByRole('button', { name: 'Delete files' })).toBeNull();
	});

	it('deletes the files alone unless what was extracted is ticked, counting at each tick', async () => {
		mockDocuments();
		const deleteFiles = vi
			.spyOn(documentsApi, 'deleteFiles')
			.mockImplementation(async (ids, extracted, dryRun) => deletion(ids, extracted, dryRun));
		const success = vi.spyOn(notify, 'success');
		renderWithMe(<DocumentsDataView />, OWNER, '/data?view=documents&tab=entries');
		await entriesTab();

		select('wwi_glossary.pdf');
		select('wwi_handbook.md');
		fireEvent.click(screen.getByRole('button', { name: 'Delete files' }));

		const dialog = await screen.findByRole('dialog');
		await within(dialog).findByText(
			"2 files are deleted from the project's file system. This cannot be undone.",
		);
		expect(deleteFiles).toHaveBeenLastCalledWith(['doc-glossary', 'doc-handbook'], [], true);
		expect(dialog.textContent).toContain('Delete 2 files?');
		expect(dialog.textContent).toContain(
			'What you leave unticked stays in the system, cited without a file to open.',
		);
		expect(dialog.textContent).not.toContain('leave the search index');

		fireEvent.click(
			within(dialog).getByRole('checkbox', { name: 'Their passages in the search index' }),
		);
		await within(dialog).findByText('19 passages leave the search index.');
		expect(deleteFiles).toHaveBeenLastCalledWith(
			['doc-glossary', 'doc-handbook'],
			[Extracted.Passages],
			true,
		);

		fireEvent.click(
			within(dialog).getByRole('checkbox', { name: 'What they state in the ontology' }),
		);
		await within(dialog).findByText(
			'Leaving the ontology: 3 statements (Business rule 1, Term 2).',
		);
		expect(dialog.textContent).toContain(
			'Staying: 1 certified statement, which loses its source and keeps its certification.',
		);
		expect(dialog.textContent).not.toContain('What you leave unticked');

		fireEvent.click(within(dialog).getByRole('button', { name: 'Delete files' }));

		await waitFor(() =>
			expect(deleteFiles).toHaveBeenLastCalledWith(
				['doc-glossary', 'doc-handbook'],
				[Extracted.Passages, Extracted.Statements],
				false,
			),
		);
		await waitFor(() => expect(screen.queryByText('2 selected')).toBeNull());
		expect(success).toHaveBeenCalledWith(
			'2 files to be deleted',
			'The documents job started and deletes them.',
		);
	});

	it('keeps a file it may not delete chosen, with the reason, and deletes the others', async () => {
		mockDocuments();
		const deleteFiles = vi
			.spyOn(documentsApi, 'deleteFiles')
			.mockImplementation(async (ids, extracted, dryRun) =>
				deletion(ids, extracted, dryRun, ['doc-handbook']),
			);
		const error = vi.spyOn(notify, 'error');
		renderWithMe(<DocumentsDataView />, OWNER, '/data?view=documents&tab=entries');
		await entriesTab();

		select('wwi_glossary.pdf');
		select('wwi_handbook.md');
		fireEvent.click(screen.getByRole('button', { name: 'Delete files' }));
		const dialog = await screen.findByRole('dialog');
		await within(dialog).findByText(/1 file is deleted from the project's file system/);
		expect(dialog.textContent).toContain('Delete 1 file?');
		expect(dialog.textContent).toContain(
			'1 file chosen cannot be deleted and stays chosen; the reason is under the list.',
		);

		fireEvent.click(within(dialog).getByRole('button', { name: 'Delete files' }));

		await waitFor(() =>
			expect(deleteFiles).toHaveBeenLastCalledWith(['doc-glossary'], [], false),
		);
		await waitFor(() => expect(screen.getByText('1 selected')).toBeTruthy());
		expect(screen.getByRole('list', { name: 'Not removed' }).textContent).toContain(
			"wwi_handbook.md: The app may not read another member's home",
		);
		expect(error).toHaveBeenCalledWith(
			'1 file to be deleted',
			'1 file not deleted: the reason is under the list. The documents job started and deletes them.',
		);
	});

	it('says why the dry run could not count, and deletes nothing', async () => {
		mockDocuments();
		const deleteFiles = vi.spyOn(documentsApi, 'deleteFiles').mockResolvedValue({
			message: 'The ontology is being updated by a job; try again in 4 s.',
			error: true,
			status: 423,
		} as never);
		renderWithMe(<DocumentsDataView />, OWNER, '/data?view=documents&tab=entries');
		await entriesTab();

		select('wwi_glossary.pdf');
		fireEvent.click(screen.getByRole('button', { name: 'Delete files' }));

		const dialog = await screen.findByRole('dialog');
		expect((await within(dialog).findByRole('alert')).textContent).toContain(
			'try again in 4 s',
		);
		expect(within(dialog).getByRole('button', { name: 'Count again' })).toBeTruthy();
		expect(deleteFiles).toHaveBeenCalledTimes(1);
	});

	it('shows a deleted file with what stays of it, which the owner alone may choose', async () => {
		const documents = DOCUMENTS.map((document) =>
			document.id === 'doc-glossary'
				? {
						...document,
						state: DocumentState.Deleted,
						link: null,
						delete_requested_by: 'owner',
						delete_requested_at: '2026-12-12T10:00:00Z',
						file_deleted_at: '2026-12-12T10:05:00Z',
						kept: [Extracted.Statements],
					}
				: document.id === 'doc-handbook'
					? { ...document, state: DocumentState.Deleting, delete_requested_by: 'owner' }
					: document,
		);
		mockDocuments(undefined, documents);
		const remove = vi.spyOn(documentsApi, 'remove');
		const first = renderWithMe(
			<DocumentsDataView />,
			ADMIN,
			'/data?view=documents&tab=entries',
		);
		await entriesTab();
		expect(screen.getByText('File deleted')).toBeTruthy();
		expect(screen.getByText('File deleted at the next run')).toBeTruthy();
		const disabled = (name: string) =>
			(screen.getByRole('checkbox', { name: `Select ${name}` }) as HTMLInputElement).disabled;
		expect([disabled('wwi_glossary.pdf'), disabled('wwi_handbook.md')]).toEqual([true, true]);
		first.unmount();

		renderWithMe(<DocumentsDataView />, OWNER, '/data?view=documents&tab=entries');
		await entriesTab();
		expect([disabled('wwi_glossary.pdf'), disabled('wwi_handbook.md')]).toEqual([false, true]);

		// Remove does not take a deleted file: Delete files takes what stays of it.
		select('wwi_glossary.pdf');
		expect(screen.getByText('1 selected')).toBeTruthy();
		expect((screen.getByRole('button', { name: 'Remove' }) as HTMLButtonElement).disabled).toBe(
			true,
		);
		expect(
			(screen.getByRole('button', { name: 'Delete files' }) as HTMLButtonElement).disabled,
		).toBe(false);
		expect(remove).not.toHaveBeenCalled();
	});
});
