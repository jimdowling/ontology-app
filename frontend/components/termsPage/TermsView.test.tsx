// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { Route, Routes } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ownersApi } from '@/api/owners';
import { termsApi } from '@/api/terms';
import { CertificationStatus } from '@/enums/certification';
import { BulkAction, TermSource, TermsView as View } from '@/enums/terms';
import { ADMIN, READER, renderWithMe } from '@/test/renderWithMe';
import type { Me } from '@/types/auth';
import type { Term } from '@/types/terms';
import { TermsView } from './TermsView';

const term = (id: string, name: string, glossary: boolean): Term => ({
	id,
	name,
	description: null,
	synonyms: [],
	name_certified: false,
	description_certified: false,
	certification: CertificationStatus.Pending,
	glossary,
});

const page = (terms: Term[], glossary: number, data: number) => ({
	terms,
	total: terms.length,
	column_attribute_counts: [],
	metric_counts: [],
	related_counts: [],
	view_totals: { [View.Glossary]: glossary, [View.Data]: data },
});

beforeEach(() => {
	vi.spyOn(ownersApi, 'list').mockResolvedValue({ data: [], count: 0 });
	vi.stubGlobal(
		'IntersectionObserver',
		class {
			observe() {}
			unobserve() {}
			disconnect() {}
		},
	);
});

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
});

const renderTerms = (path = '/terms', me: Me = ADMIN) =>
	renderWithMe(
		<Routes>
			<Route path="/terms" element={<TermsView />} />
		</Routes>,
		me,
		path,
	);

describe('the Terms page', () => {
	it('shows the glossary by default and the Terms from data on their tab', async () => {
		const list = vi
			.spyOn(termsApi, 'list')
			.mockImplementation(async (params) =>
				params?.view === View.Data
					? page([term('t-order', 'Sales Order', false)], 1, 1)
					: page([term('t-wave', 'Pick wave', true)], 1, 1),
			);
		renderTerms();

		expect(await screen.findByText('Pick wave')).toBeTruthy();
		expect(list.mock.calls[0][0]?.view).toBe(View.Glossary);
		const glossaryTab = screen.getByRole('tab', { name: /Glossary/ });
		expect(glossaryTab.getAttribute('aria-selected')).toBe('true');
		expect(glossaryTab.textContent).toContain('1');
		expect(screen.queryByText('Sales Order')).toBeNull();

		fireEvent.click(screen.getByRole('tab', { name: /Terms from data/ }));

		expect(await screen.findByText('Sales Order')).toBeTruthy();
		expect(list.mock.calls.at(-1)?.[0]?.view).toBe(View.Data);
		expect(
			screen.getByRole('tab', { name: /Terms from data/ }).getAttribute('aria-selected'),
		).toBe('true');
	});

	it('says when there is no glossary yet and points to the Terms from data', async () => {
		vi.spyOn(termsApi, 'list').mockImplementation(async (params) =>
			params?.view === View.Data
				? page([term('t-order', 'Sales Order', false)], 0, 1)
				: page([], 0, 1),
		);
		renderTerms();

		expect(await screen.findByText('No Glossary Yet')).toBeTruthy();
		fireEvent.click(screen.getByRole('button', { name: /Terms from data/ }));

		await waitFor(() => expect(screen.getByText('Sales Order')).toBeTruthy());
	});

	it('opens on the Terms from data when the address asks for them', async () => {
		const list = vi.spyOn(termsApi, 'list').mockResolvedValue(page([], 0, 0));
		renderTerms('/terms?view=data');

		await waitFor(() => expect(list).toHaveBeenCalled());
		expect(list.mock.calls[0][0]?.view).toBe(View.Data);
	});
});

const fromDocument = (id: string, name: string): Term => ({
	...term(id, name, true),
	synonyms: ['restorder'],
	source: TermSource.Document,
	state: 'extracted',
});
const fromData = (id: string, name: string): Term => ({
	...term(id, name, false),
	source: TermSource.Semantic,
	state: null,
});

describe('the compact Terms', () => {
	const desk = [fromDocument('t-back', 'Backorder'), fromData('t-order', 'Sales Order')];

	const openCompact = async () => {
		expect(await screen.findByText('Backorder')).toBeTruthy();
		return screen.getByRole('list', { name: 'Terms' });
	};

	it('lists the Terms compact by default and as cards behind the Detailed switch', async () => {
		vi.spyOn(termsApi, 'list').mockResolvedValue({
			...page(desk, 1, 1),
			column_attribute_counts: [{ term_id: 't-back', count: 2 }],
			metric_counts: [{ term_id: 't-back', count: 1 }],
		});
		renderTerms();

		await openCompact();
		const detailed = screen.getByRole('switch', { name: 'Detailed' });
		expect(detailed.getAttribute('aria-checked')).toBe('false');
		expect(screen.queryByText('Column Attributes')).toBeNull();

		fireEvent.click(detailed);

		expect(screen.queryByRole('list', { name: 'Terms' })).toBeNull();
		expect(screen.getAllByText('Column Attributes').length).toBeGreaterThan(0);
		expect(screen.getByRole('switch', { name: 'Detailed' }).getAttribute('aria-checked')).toBe(
			'true',
		);
		// Each count is named once, with its number.
		const card = screen.getByRole('heading', { name: 'Backorder' }).closest('li');
		expect(card).not.toBeNull();
		const counted = within(card as HTMLElement);
		expect(counted.getAllByRole('term').map((name) => name.textContent)).toEqual([
			'Column Attributes',
			'Metrics',
			'Related Terms',
		]);
		expect(counted.getAllByRole('definition').map((count) => count.textContent)).toEqual([
			'2',
			'1',
			'0',
		]);
		expect(counted.getAllByText('Column Attributes')).toHaveLength(1);
	});

	it('says that the document of a Term from a document is gone', async () => {
		const kept = { ...fromDocument('t-dock', 'Dock-to-stock time'), source_lost: true };
		vi.spyOn(termsApi, 'list').mockResolvedValue(page([...desk, kept], 1, 1));
		renderTerms();

		const rows = await openCompact();
		const row = within(rows).getByText('Dock-to-stock time').closest('li') as HTMLElement;
		expect(row.textContent).toContain('Its document is gone');
		expect(row.textContent).not.toContain('From a document');
		const backorder = within(rows).getByText('Backorder').closest('li') as HTMLElement;
		expect(backorder.textContent).toContain('From a document');
	});

	it('certifies every Term selected in one request and reads the list again', async () => {
		const list = vi.spyOn(termsApi, 'list').mockResolvedValue(page(desk, 1, 1));
		const bulk = vi
			.spyOn(termsApi, 'bulk')
			.mockResolvedValue({ data: { done: ['t-back', 't-order'], skipped: [] } });
		renderTerms();

		const rows = await openCompact();
		expect(rows.textContent).toContain('restorder');
		expect(rows.textContent).toContain('From a document');
		expect(rows.textContent).toContain('From data');
		fireEvent.click(screen.getByRole('checkbox', { name: 'Select every Term loaded' }));
		expect(screen.getByText('2 selected')).toBeTruthy();
		const calls = list.mock.calls.length;
		fireEvent.click(screen.getByRole('button', { name: 'Certify' }));

		await waitFor(() =>
			expect(bulk).toHaveBeenCalledWith(BulkAction.Certify, ['t-back', 't-order']),
		);
		await waitFor(() => expect(list.mock.calls.length).toBeGreaterThan(calls));
	});

	it('asks before removing, saying which Terms are kept', async () => {
		vi.spyOn(termsApi, 'list').mockResolvedValue(page(desk, 1, 1));
		const bulk = vi.spyOn(termsApi, 'bulk').mockResolvedValue({
			data: {
				done: ['t-back'],
				skipped: [
					{ id: 't-order', reason: 'It stands for a table; compile makes it again.' },
				],
			},
		});
		renderTerms();

		await openCompact();
		fireEvent.click(screen.getByRole('checkbox', { name: 'Select Backorder' }));
		fireEvent.click(screen.getByRole('checkbox', { name: 'Select Sales Order' }));
		fireEvent.click(screen.getByRole('button', { name: 'Remove' }));

		const dialog = await screen.findByRole('dialog');
		expect(dialog.textContent).toContain('1 Term from documents will be rejected');
		expect(dialog.textContent).toContain('1 Term from data will be kept');
		expect(bulk).not.toHaveBeenCalled();
		fireEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));

		await waitFor(() =>
			expect(bulk).toHaveBeenCalledWith(BulkAction.Remove, ['t-back', 't-order']),
		);
	});

	it('keeps the Terms a bulk action left alone selected, with the reason, after the list is read again', async () => {
		const list = vi.spyOn(termsApi, 'list').mockResolvedValue(page(desk, 1, 1));
		vi.spyOn(termsApi, 'bulk').mockResolvedValue({
			data: {
				done: ['t-back'],
				skipped: [
					{ id: 't-order', reason: 'It stands for a table; compile makes it again.' },
				],
			},
		});
		renderTerms();

		await openCompact();
		fireEvent.click(screen.getByRole('checkbox', { name: 'Select every Term loaded' }));
		const calls = list.mock.calls.length;
		fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
		fireEvent.click(
			within(await screen.findByRole('dialog')).getByRole('button', { name: 'Remove' }),
		);

		await waitFor(() => expect(list.mock.calls.length).toBeGreaterThan(calls));
		await openCompact();
		const checked = (name: string) =>
			(screen.getByRole('checkbox', { name: `Select ${name}` }) as HTMLInputElement).checked;
		await waitFor(() => expect(checked('Sales Order')).toBe(true));
		expect(checked('Backorder')).toBe(false);
		expect(screen.getByText('1 selected')).toBeTruthy();
		expect(screen.getByText('It stands for a table; compile makes it again.')).toBeTruthy();
	});

	it('keeps every Term selected, with why, when the request fails', async () => {
		const list = vi.spyOn(termsApi, 'list').mockResolvedValue(page(desk, 1, 1));
		vi.spyOn(termsApi, 'bulk').mockResolvedValue({
			error: true,
			message: 'The ontology is being updated by a job; try again shortly.',
		} as Awaited<ReturnType<typeof termsApi.bulk>>);
		renderTerms();

		await openCompact();
		fireEvent.click(screen.getByRole('checkbox', { name: 'Select every Term loaded' }));
		const calls = list.mock.calls.length;
		fireEvent.click(screen.getByRole('button', { name: 'Certify' }));

		await waitFor(() =>
			expect(
				screen.getAllByText('The ontology is being updated by a job; try again shortly.'),
			).toHaveLength(2),
		);
		expect(screen.getByText('2 selected')).toBeTruthy();
		expect(list.mock.calls.length).toBe(calls);
	});

	it('gives a reader rows without checkboxes', async () => {
		vi.spyOn(termsApi, 'list').mockResolvedValue(page(desk, 1, 1));
		renderTerms('/terms', READER);

		await openCompact();
		expect(screen.queryByRole('checkbox')).toBeNull();
		expect(screen.queryByRole('button', { name: 'Certify' })).toBeNull();
	});

	it('asks for the Terms not certified', async () => {
		const list = vi.spyOn(termsApi, 'list').mockResolvedValue(page(desk, 1, 1));
		renderTerms();

		expect(await screen.findByText('Backorder')).toBeTruthy();
		expect(list.mock.calls[0][0]?.certified).toBeUndefined();
		fireEvent.click(screen.getByRole('switch', { name: 'Not certified' }));

		await waitFor(() => expect(list.mock.calls.at(-1)?.[0]?.certified).toBe(false));
	});

	it('keeps the totals of the Terms not certified when a list of all of them answers late', async () => {
		let late: (answer: ReturnType<typeof page>) => void = () => {};
		const list = vi.spyOn(termsApi, 'list').mockImplementation(async (params) => {
			if (params?.certified === false) return page(desk, 2, 1);
			if (list.mock.calls.length === 1) return page(desk, 7, 4);
			return new Promise((resolve) => {
				late = resolve;
			});
		});
		renderTerms();
		const glossaryTab = () => screen.getByRole('tab', { name: /Glossary/ });

		expect(await screen.findByText('Backorder')).toBeTruthy();
		expect(glossaryTab().textContent).toContain('7');
		const notCertified = screen.getByRole('switch', { name: 'Not certified' });
		fireEvent.click(notCertified);
		await waitFor(() => expect(glossaryTab().textContent).toContain('2'));
		fireEvent.click(notCertified);
		await waitFor(() => expect(list).toHaveBeenCalledTimes(3));
		fireEvent.click(notCertified);
		await waitFor(() => expect(list).toHaveBeenCalledTimes(4));
		await waitFor(() => expect(screen.getByText('Backorder')).toBeTruthy());

		late(page(desk, 7, 4));
		await new Promise((settle) => setTimeout(settle, 0));
		expect(glossaryTab().textContent).toContain('2');
		expect(glossaryTab().textContent).not.toContain('7');
	});
});
