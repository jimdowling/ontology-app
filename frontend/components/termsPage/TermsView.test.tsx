// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { Route, Routes } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { commandsApi } from '@/api/commands';
import { documentsApi } from '@/api/documents';
import { entitiesApi } from '@/api/entities';
import { ownersApi } from '@/api/owners';
import { tagsApi } from '@/api/tags';
import { termsApi } from '@/api/terms';
import { CertificationStatus } from '@/enums/certification';
import { CommandState, CommandTab } from '@/enums/commands';
import { BulkAction, TermSource, TermsView as View } from '@/enums/terms';
import { ADMIN, EDITOR, READER, renderWithMe } from '@/test/renderWithMe';
import type { Me } from '@/types/auth';
import type { CommandHistoryEntry } from '@/types/commands';
import type { ColumnAttribute, Term, TermDetail } from '@/types/terms';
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

const thread = (...entries: CommandHistoryEntry[]) => ({
	data: entries,
	count: entries.length,
	total: entries.length,
});

beforeEach(() => {
	vi.spyOn(ownersApi, 'list').mockResolvedValue({ data: [], count: 0 });
	vi.spyOn(commandsApi, 'history').mockResolvedValue(thread());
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

describe('the commands of the Terms page', () => {
	const DEFINED = 'An order line that waits for stock.';
	const PROPOSED: CommandHistoryEntry = {
		id: 'e-define',
		tab: CommandTab.Terms,
		command: 'define Backorder as an order line that waits for stock',
		answer: '1 change, 1 object: Apply to make it.',
		operations: [
			{
				op: 'define_term',
				summary: `Define Backorder as '${DEFINED}'`,
				text: DEFINED,
				count: 1,
			},
		],
		count: 1,
		preview: 'preview-1',
		state: CommandState.Proposed,
		generation: null,
		done: [],
		skipped: [],
		reason: null,
		created_at: '2026-12-05T10:00:00+00:00',
		decided_at: null,
	};
	const APPLIED: CommandHistoryEntry = {
		...PROPOSED,
		preview: null,
		state: CommandState.Applied,
		generation: 7,
		done: [PROPOSED.operations[0].summary],
		decided_at: '2026-12-05T10:01:00+00:00',
	};
	const backorder = fromDocument('t-back', 'Backorder');
	const detail = (description: string | null): TermDetail => ({
		...backorder,
		description,
		table_count: 0,
		tables: [],
		related_terms: [],
		tags: [],
	});

	/** A proposed command, which Apply writes and the history then shows applied. */
	const proposed = () => {
		const read = vi.spyOn(commandsApi, 'history').mockResolvedValue(thread(PROPOSED));
		const apply = vi.spyOn(commandsApi, 'apply').mockImplementation(async () => {
			read.mockResolvedValue(thread(APPLIED));
			return { data: { done: APPLIED.done, skipped: [] } };
		});
		return apply;
	};

	const applyIt = async () => {
		const preview = await screen.findByRole('region', { name: 'Preview' });
		fireEvent.click(within(preview).getByRole('button', { name: 'Apply' }));
	};

	/** What the page of a Term reads beside the Term itself. */
	const aroundTheTerm = (attributes: ColumnAttribute[] = []) => {
		vi.spyOn(termsApi, 'list').mockResolvedValue(page([backorder], 1, 0));
		vi.spyOn(termsApi, 'getColumnAttributes').mockResolvedValue({
			data: attributes,
			count: attributes.length,
			total: attributes.length,
		});
		vi.spyOn(termsApi, 'getMetrics').mockResolvedValue({
			data: { metrics: [], dimensions: [] },
		});
		vi.spyOn(tagsApi, 'getAll').mockResolvedValue({ data: [], count: 0, total: 0 });
		vi.spyOn(entitiesApi, 'columns').mockResolvedValue({ data: [], count: 0 });
		vi.spyOn(entitiesApi, 'list').mockResolvedValue({ data: [], count: 0, total: 0 });
		return vi.spyOn(documentsApi, 'items').mockResolvedValue({ data: [], count: 0 });
	};

	it.each([
		['a Data owner', ADMIN],
		['a member who may edit the catalog', EDITOR],
	])('are beside the list for %s', async (_who, me) => {
		vi.spyOn(termsApi, 'list').mockResolvedValue(page([backorder], 1, 0));
		renderTerms('/terms', me);

		expect(await screen.findByRole('complementary', { name: 'Commands' })).toBeTruthy();
		expect(await screen.findByText('Applies to Terms')).toBeTruthy();
		expect(commandsApi.history).toHaveBeenCalledWith(CommandTab.Terms, { limit: 50 });
		expect(screen.getByRole('list', { name: 'Terms' })).toBeTruthy();
	});

	it('are not there for a member who may not edit the catalog', async () => {
		vi.spyOn(termsApi, 'list').mockResolvedValue(page([backorder], 1, 0));
		renderTerms('/terms', READER);

		expect(await screen.findByRole('list', { name: 'Terms' })).toBeTruthy();
		expect(screen.queryByRole('complementary', { name: 'Commands' })).toBeNull();
		expect(screen.queryByRole('button', { name: 'Show commands' })).toBeNull();
		expect(commandsApi.history).not.toHaveBeenCalled();
	});

	it('read the list again once one is applied', async () => {
		const list = vi.spyOn(termsApi, 'list').mockResolvedValue(page([backorder], 1, 0));
		const apply = proposed();
		renderTerms();
		expect(await screen.findByRole('list', { name: 'Terms' })).toBeTruthy();
		const calls = list.mock.calls.length;

		await applyIt();

		await waitFor(() => expect(list.mock.calls.length).toBeGreaterThan(calls));
		expect(apply).toHaveBeenCalledWith(CommandTab.Terms, 'preview-1');
		expect(await screen.findByText('Applied in generation 7')).toBeTruthy();
		expect(await screen.findByRole('list', { name: 'Terms' })).toBeTruthy();
	});

	it('leave the list as it is when the apply fails', async () => {
		const list = vi.spyOn(termsApi, 'list').mockResolvedValue(page([backorder], 1, 0));
		vi.spyOn(commandsApi, 'history').mockResolvedValue(thread(PROPOSED));
		vi.spyOn(commandsApi, 'apply').mockResolvedValue({
			error: true,
			status: 423,
			message: 'The ontology is being updated by a job; try again in 30 s.',
		} as Awaited<ReturnType<typeof commandsApi.apply>>);
		renderTerms();
		expect(await screen.findByRole('list', { name: 'Terms' })).toBeTruthy();
		const calls = list.mock.calls.length;

		await applyIt();

		expect(await screen.findByRole('alert')).toBeTruthy();
		expect(list.mock.calls.length).toBe(calls);
	});

	it('are beside an open Term, which shows what one changed', async () => {
		const items = aroundTheTerm();
		const get = vi.spyOn(termsApi, 'get').mockResolvedValue({ data: detail(null) });
		const apply = proposed();
		const errors = vi.spyOn(console, 'error');
		renderTerms('/terms?focus=t-back');

		expect(await screen.findByRole('heading', { name: 'Backorder' })).toBeTruthy();
		expect(await screen.findByText('Applies to Terms')).toBeTruthy();
		expect(screen.queryByText(DEFINED, { selector: 'main *' })).toBeNull();
		const reads = get.mock.calls.length;
		const statements = items.mock.calls.length;

		get.mockResolvedValue({ data: detail(DEFINED) });
		await applyIt();

		expect(await screen.findByText(DEFINED, { selector: 'main *' })).toBeTruthy();
		expect(apply).toHaveBeenCalledWith(CommandTab.Terms, 'preview-1');
		expect(get.mock.calls.length).toBeGreaterThan(reads);
		expect(items.mock.calls.length).toBeGreaterThan(statements);
		expect(items).toHaveBeenLastCalledWith({ node_id: 't-back' });
		// The page's parts are siblings that read again together: none may share a key.
		expect(errors.mock.calls.flat().join(' ')).not.toContain('same key');
	});

	it('are not on the page of a column attribute', async () => {
		const attribute: ColumnAttribute = {
			id: 'a-quantity',
			name: 'Backordered quantity',
			description: null,
			term_name: 'Backorder',
			source_column: 'quantity',
			datatype: 'int',
			table_id: 'tb-lines',
			sample_values: null,
			tags: [],
			primary_column: null,
			referenced_columns: [],
			certified: false,
		};
		aroundTheTerm([attribute]);
		vi.spyOn(termsApi, 'get').mockResolvedValue({ data: detail(null) });
		renderTerms('/terms?focus=t-back&colAttr=a-quantity');

		expect(await screen.findByRole('heading', { name: 'Backordered quantity' })).toBeTruthy();
		expect(screen.queryByRole('complementary', { name: 'Commands' })).toBeNull();
		expect(screen.queryByRole('button', { name: 'Show commands' })).toBeNull();
		expect(commandsApi.history).not.toHaveBeenCalled();
	});
});
