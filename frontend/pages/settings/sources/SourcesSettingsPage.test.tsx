// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { sourcesApi } from '@/api/sources';
import { ADMIN, READER, renderWithMe } from '@/test/renderWithMe';
import type { AvailableTables, IngestJob, Source, SourcesWritten } from '@/types/sources';
import { SourcesSettingsPage } from './SourcesSettingsPage';

const source = (schema: string, overrides: Partial<Source> = {}): Source => {
	const entry = { data_source: schema, tables: 'all' as const, database: null };
	return {
		schema,
		database_name: 'shop_featurestore',
		tables: 2,
		source: entry,
		configured: entry,
		state: 'ingested',
		...overrides,
	};
};

const SALES_ENTRY = {
	data_source: 'sales_mysql',
	tables: 'all' as const,
	database: 'sales',
	exclude: ['tmp_*'],
};
const CRM_ENTRY = { data_source: 'crm_pg', tables: ['accounts', 'contacts'], database: null };

const SALES = source('sales_mysql', { tables: 12, source: SALES_ENTRY, configured: SALES_ENTRY });
const CRM = source('crm_pg', { source: CRM_ENTRY, configured: CRM_ENTRY });

const STARTED: IngestJob = { started: true, running: true, error: null };
const written = (ingest: IngestJob = STARTED): SourcesWritten => ({ sources: [], ingest });

const CRM_TABLES: AvailableTables = {
	data_source: 'crm_pg',
	databases: ['crm'],
	database: 'crm',
	tables: [
		{ name: 'accounts', schema: 'public', selected: true },
		{ name: 'contacts', schema: 'public', selected: true },
		{ name: 'leads', schema: 'public', selected: false },
	],
	unlisted: [],
};

const refused = <T,>(message: string) =>
	Object.assign({}, { error: true, message }) as unknown as T & { error: boolean };

const renderPage = async (sources: Source[], me = ADMIN) => {
	const list = vi.spyOn(sourcesApi, 'list').mockResolvedValue(sources);
	renderWithMe(<SourcesSettingsPage />, me);
	await screen.findByText(sources[0].schema);
	return list;
};

const dialog = () => within(screen.getByRole('dialog'));

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
});

describe('SourcesSettingsPage', () => {
	it('lists each source with the entry that selects it and what waits for the ingest', async () => {
		const chosen = { ...CRM_ENTRY, tables: ['contacts'] };
		const added = { data_source: 'hr_oracle', tables: 'all' as const, database: 'hr' };
		await renderPage([
			SALES,
			source('crm_pg', { source: CRM_ENTRY, configured: chosen, state: 'changed' }),
			source('old_pg', { configured: null, state: 'removed' }),
			source('feature_groups', {
				tables: 3,
				source: { feature_groups: 'all', exclude: ['scratch'], implied_by: 'sales_mysql' },
				configured: null,
			}),
			source('hr_oracle', {
				database_name: null,
				tables: 0,
				source: added,
				configured: added,
				state: 'added',
			}),
		]);

		expect(
			screen.getByText('Data source sales_mysql, database sales: all tables, except tmp_*'),
		).toBeTruthy();
		expect(screen.getByText('Data source crm_pg: tables contacts')).toBeTruthy();
		expect(
			screen.getByText('All feature groups, except scratch (implied by sales_mysql)'),
		).toBeTruthy();
		expect(screen.getAllByText('Ingested')).toHaveLength(2);
		expect(screen.getByText('Change waits for ingest')).toBeTruthy();
		expect(screen.getByText('Leaves at the next ingest')).toBeTruthy();
		expect(screen.getByText('Waits for ingest')).toBeTruthy();
		expect(screen.getByText(/^3 changes wait for the ingest job\./)).toBeTruthy();
		expect(screen.getByRole('button', { name: 'Run ingest' })).toBeTruthy();
		// A source ontology.yaml names no longer, and the feature groups another
		// entry stands for, are neither changed nor removed on their own.
		expect(screen.queryByRole('button', { name: 'Remove old_pg' })).toBeNull();
		expect(
			screen.queryByRole('button', { name: 'Change the tables of feature_groups' }),
		).toBeNull();
		expect(screen.getByRole('button', { name: 'Remove hr_oracle' })).toBeTruthy();
	});

	it('offers a member who may not manage the sources no way to change them', async () => {
		await renderPage([SALES, CRM], READER);

		expect(screen.queryByRole('button')).toBeNull();
		expect(screen.getByText('ontology.yaml')).toBeTruthy();
	});

	it('adds the chosen tables of a database of a data source', async () => {
		const list = await renderPage([SALES]);
		const tables = vi
			.spyOn(sourcesApi, 'tables')
			.mockResolvedValueOnce({
				data_source: 'crm_pg',
				databases: ['crm', 'audit'],
				database: null,
				tables: [],
				unlisted: [],
			})
			.mockResolvedValueOnce({
				...CRM_TABLES,
				databases: ['crm', 'audit'],
				tables: CRM_TABLES.tables.map((table) => ({ ...table, selected: false })),
			});
		const add = vi.spyOn(sourcesApi, 'add').mockResolvedValue(written());

		fireEvent.click(screen.getByRole('button', { name: 'Add source' }));
		const submit = dialog().getByRole('button', { name: 'Add source' });
		expect(submit).toHaveProperty('disabled', true);
		fireEvent.change(dialog().getByLabelText('Data source'), {
			target: { value: ' crm_pg ' },
		});
		fireEvent.click(dialog().getByRole('button', { name: 'List tables' }));
		fireEvent.change(await dialog().findByLabelText('Database'), {
			target: { value: 'crm' },
		});
		fireEvent.click(await dialog().findByLabelText('Only the tables chosen'));
		expect(submit).toHaveProperty('disabled', true);
		fireEvent.click(dialog().getByLabelText('contacts'));
		fireEvent.click(dialog().getByLabelText('leads'));
		expect(dialog().getByText('2 of 3 chosen')).toBeTruthy();
		fireEvent.click(submit);

		expect(
			await screen.findByText(
				'Source crm_pg was added. The ingest job was started. The list updates when it has finished.',
			),
		).toBeTruthy();
		expect(tables.mock.calls).toEqual([
			['crm_pg', undefined],
			['crm_pg', 'crm'],
		]);
		expect(add).toHaveBeenCalledWith({
			data_source: 'crm_pg',
			database: 'crm',
			tables: ['contacts', 'leads'],
		});
		expect(screen.queryByRole('dialog')).toBeNull();
		await waitFor(() => expect(list).toHaveBeenCalledTimes(2));
	});

	it('says why a data source cannot be listed, and adds nothing', async () => {
		await renderPage([SALES]);
		vi.spyOn(sourcesApi, 'tables').mockResolvedValue(
			refused('Hopsworks lists no data source hr_oracle: 404'),
		);
		const add = vi.spyOn(sourcesApi, 'add');

		fireEvent.click(screen.getByRole('button', { name: 'Add source' }));
		fireEvent.change(dialog().getByLabelText('Data source'), {
			target: { value: 'hr_oracle' },
		});
		fireEvent.click(dialog().getByRole('button', { name: 'List tables' }));

		expect((await dialog().findByRole('alert')).textContent).toBe(
			'Hopsworks lists no data source hr_oracle: 404',
		);
		const submit = dialog().getByRole('button', { name: 'Add source' });
		expect(submit).toHaveProperty('disabled', true);
		fireEvent.click(submit);
		expect(add).not.toHaveBeenCalled();
	});

	it('adds every feature group, and only once', async () => {
		await renderPage([SALES]);
		vi.spyOn(sourcesApi, 'featureGroups').mockResolvedValue({
			feature_groups: [{ name: 'web_events', version: 2, kind: 'cached', selected: false }],
		});
		const add = vi
			.spyOn(sourcesApi, 'add')
			.mockResolvedValue(
				written({ started: false, running: false, error: 'the project has no ingest job' }),
			);

		fireEvent.click(screen.getByRole('button', { name: 'Add source' }));
		fireEvent.click(dialog().getByLabelText('Feature groups of the feature store'));
		await dialog().findByLabelText('All feature groups, and those created later');
		fireEvent.change(dialog().getByRole('textbox', { name: 'Except' }), {
			target: { value: 'scratch_*' },
		});
		fireEvent.click(dialog().getByRole('button', { name: 'Add source' }));

		expect(
			await screen.findByText(
				'Source feature_groups was added. The ingest job could not be started: the project has no ingest job',
			),
		).toBeTruthy();
		expect(add).toHaveBeenCalledWith({ feature_groups: 'all', exclude: ['scratch_*'] });
	});

	it('does not offer the feature groups as a second source', async () => {
		const picked = { feature_groups: [{ name: 'web_events', version: 2 }] };
		await renderPage([SALES, source('feature_groups', { source: picked, configured: picked })]);

		fireEvent.click(screen.getByRole('button', { name: 'Add source' }));

		expect(dialog().getByLabelText(/^Feature groups of the feature store/)).toHaveProperty(
			'disabled',
			true,
		);
	});

	it('asks before tables leave a source, saying what the ingest deletes and keeps', async () => {
		await renderPage([SALES, CRM]);
		vi.spyOn(sourcesApi, 'tables').mockResolvedValue({ ...CRM_TABLES, unlisted: ['old'] });
		const change = vi
			.spyOn(sourcesApi, 'change')
			.mockResolvedValue(written({ started: false, running: true, error: null }));

		fireEvent.click(screen.getByRole('button', { name: 'Change the tables of crm_pg' }));
		expect(await dialog().findByLabelText('accounts')).toHaveProperty('checked', true);
		expect(dialog().getByLabelText('leads')).toHaveProperty('checked', false);
		expect(dialog().getByText(/^1 table of the selection is not offered/)).toBeTruthy();
		fireEvent.click(dialog().getByLabelText('accounts'));
		fireEvent.click(dialog().getByRole('button', { name: 'Save' }));

		const confirm = dialog();
		expect(
			confirm.getByText('2 tables leave the selection of crm_pg: accounts, old.'),
		).toBeTruthy();
		expect(confirm.getByText(/each of them that the catalog holds is deleted/)).toBeTruthy();
		expect(
			confirm.getByText(/^The Terms compiled for them are not deleted: they stay/),
		).toBeTruthy();
		expect(confirm.getByText(/^Nothing is deleted in Hopsworks/)).toBeTruthy();
		expect(change).not.toHaveBeenCalled();
		fireEvent.click(confirm.getByRole('button', { name: 'Remove tables' }));

		expect(
			await screen.findByText(
				/^The tables of crm_pg were changed\. An ingest run is queued or under way that read the sources before this change\./,
			),
		).toBeTruthy();
		expect(change).toHaveBeenCalledWith({ data_source: 'crm_pg', tables: ['contacts'] });
	});

	it('adds tables to a source without asking', async () => {
		await renderPage([SALES, CRM]);
		vi.spyOn(sourcesApi, 'tables').mockResolvedValue(CRM_TABLES);
		const change = vi.spyOn(sourcesApi, 'change').mockResolvedValue(written());

		fireEvent.click(screen.getByRole('button', { name: 'Change the tables of crm_pg' }));
		fireEvent.click(await dialog().findByLabelText('leads'));
		fireEvent.click(dialog().getByRole('button', { name: 'Save' }));

		expect(await screen.findByText(/^The tables of crm_pg were changed\./)).toBeTruthy();
		expect(change).toHaveBeenCalledWith({
			data_source: 'crm_pg',
			tables: ['accounts', 'contacts', 'leads'],
		});
	});

	it('asks before a pattern takes tables out of every table of a source', async () => {
		await renderPage([SALES, CRM]);
		vi.spyOn(sourcesApi, 'tables').mockResolvedValue({
			data_source: 'sales_mysql',
			databases: ['sales'],
			database: 'sales',
			tables: [{ name: 'orders', schema: 'sales', selected: true }],
			unlisted: [],
		});
		const change = vi
			.spyOn(sourcesApi, 'change')
			.mockResolvedValueOnce(refused('ontology.yaml kept changing; try again'))
			.mockResolvedValueOnce(written());

		fireEvent.click(screen.getByRole('button', { name: 'Change the tables of sales_mysql' }));
		const except = await dialog().findByRole('textbox', { name: 'Except' });
		fireEvent.change(except, { target: { value: 'stage_*' } });
		fireEvent.keyDown(except, { key: 'Enter' });
		fireEvent.click(dialog().getByRole('button', { name: 'Save' }));

		expect(
			dialog().getByText('The tables matching stage_* leave the selection of sales_mysql.'),
		).toBeTruthy();
		fireEvent.click(dialog().getByRole('button', { name: 'Remove tables' }));
		expect((await dialog().findByRole('alert')).textContent).toBe(
			'ontology.yaml kept changing; try again',
		);
		fireEvent.click(dialog().getByRole('button', { name: 'Remove tables' }));

		expect(await screen.findByText(/^The tables of sales_mysql were changed\./)).toBeTruthy();
		expect(change).toHaveBeenLastCalledWith({
			data_source: 'sales_mysql',
			database: 'sales',
			tables: 'all',
			exclude: ['tmp_*', 'stage_*'],
		});
	});

	it('removes a source after saying what leaves the ontology with it', async () => {
		const list = await renderPage([
			SALES,
			CRM,
			source('feature_groups', {
				tables: 3,
				source: { feature_groups: 'all', exclude: [], implied_by: 'sales_mysql' },
				configured: null,
			}),
		]);
		const remove = vi
			.spyOn(sourcesApi, 'remove')
			.mockResolvedValueOnce(refused('ontology.yaml kept changing; try again'))
			.mockResolvedValueOnce(written());

		fireEvent.click(screen.getByRole('button', { name: 'Remove sales_mysql' }));

		const text = screen.getByRole('dialog').textContent;
		expect(text).toContain(
			"sales_mysql is taken out of ontology.yaml and the ingest job is started. When it has run, the schema's 12 tables and their columns are deleted from the catalog",
		);
		expect(text).toContain(
			'The 3 feature groups it stands for, filed under feature_groups, are removed with it',
		);
		expect(text).toContain(
			"The Terms compiled for these tables, the attributes of their columns and the schema's Term families are deleted too. A Term that a table of another source also represents stays.",
		);
		expect(text).toContain('While semantic compilation is switched off');
		expect(text).toContain('Nothing is deleted in Hopsworks');
		expect(remove).not.toHaveBeenCalled();

		fireEvent.click(dialog().getByRole('button', { name: 'Remove source' }));
		expect((await dialog().findByRole('alert')).textContent).toBe(
			'ontology.yaml kept changing; try again',
		);
		fireEvent.click(dialog().getByRole('button', { name: 'Remove source' }));

		expect(
			await screen.findByText(
				'Source sales_mysql was removed. The ingest job was started. The list updates when it has finished.',
			),
		).toBeTruthy();
		expect(remove).toHaveBeenLastCalledWith('sales_mysql');
		expect(screen.queryByRole('dialog')).toBeNull();
		await waitFor(() => expect(list).toHaveBeenCalledTimes(2));
	});

	it('says that nothing is deleted with a source that was never ingested', async () => {
		const added = { data_source: 'hr_oracle', tables: 'all' as const, database: 'hr' };
		await renderPage([
			SALES,
			source('hr_oracle', {
				database_name: null,
				tables: 0,
				source: added,
				configured: added,
				state: 'added',
			}),
		]);

		fireEvent.click(screen.getByRole('button', { name: 'Remove hr_oracle' }));

		expect(screen.getByRole('dialog').textContent).toContain(
			'hr_oracle is taken out of ontology.yaml. The catalog holds nothing of it yet, so nothing is deleted.',
		);
	});

	it('does not offer to remove the only source', async () => {
		await renderPage([SALES, source('old_pg', { configured: null, state: 'removed' })]);

		const remove = screen.getByRole('button', { name: 'Remove sales_mysql' });
		expect(remove).toHaveProperty('disabled', true);
		expect(remove.getAttribute('title')).toBe(
			"The system's only source cannot be removed. Add another source first.",
		);
	});

	it('starts the ingest job on request and says when one runs already', async () => {
		const list = await renderPage([
			SALES,
			source('old_pg', { configured: null, state: 'removed' }),
		]);
		const ingest = vi
			.spyOn(sourcesApi, 'ingest')
			.mockResolvedValueOnce({ ingest: { started: false, running: true, error: null } })
			.mockResolvedValueOnce({ ingest: STARTED });

		expect(screen.getByText(/^1 change waits for the ingest job\./)).toBeTruthy();
		fireEvent.click(screen.getByRole('button', { name: 'Run ingest' }));
		expect(
			await screen.findByText('An ingest run is already queued or under way.'),
		).toBeTruthy();
		fireEvent.click(screen.getByRole('button', { name: 'Run ingest' }));

		expect(
			await screen.findByText(
				'The ingest job was started. The list updates when it has finished.',
			),
		).toBeTruthy();
		expect(ingest).toHaveBeenCalledTimes(2);
		await waitFor(() => expect(list).toHaveBeenCalledTimes(3));
	});

	it('shows why the list could not be read', async () => {
		vi.spyOn(sourcesApi, 'list').mockResolvedValue(
			Object.assign([], { error: true, message: 'Request failed with status code 500' }),
		);
		renderWithMe(<SourcesSettingsPage />, ADMIN);

		expect(await screen.findByText('Could not load sources')).toBeTruthy();
		expect(screen.getByText('Request failed with status code 500')).toBeTruthy();
		expect(screen.queryByRole('button', { name: 'Add source' })).toBeNull();
	});
});
