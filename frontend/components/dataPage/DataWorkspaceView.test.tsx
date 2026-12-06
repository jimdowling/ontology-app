// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { datasources } from '@/api/datasources';
import { ownersApi } from '@/api/owners';
import { DOCUMENTS, mockDocuments } from '@/test/documentsData';
import { READER, renderWithMe } from '@/test/renderWithMe';
import { DataWorkspaceView } from './DataWorkspaceView';

beforeEach(() => {
	vi.spyOn(ownersApi, 'list').mockResolvedValue({ data: [], count: 0 });
});

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
});

const SALES = { id: 'db-sales', name: 'sales_featurestore', num_of_schemas: 0, schemas: [] };

const tabs = () => within(screen.getByRole('navigation', { name: 'Data views' }));
const catalogTab = () => tabs().getByRole('link', { name: 'Catalog' });
const documentsTab = () => tabs().getByRole('link', { name: /^Documents/ });

describe('the Data section', () => {
	it('opens on the catalog, with a tab for the documents that counts the indexed files', async () => {
		mockDocuments();
		vi.spyOn(datasources, 'getDBs').mockResolvedValue({ data: [SALES], count: 1 });
		renderWithMe(<DataWorkspaceView />, READER, '/data');

		expect(await screen.findByRole('navigation', { name: 'Datasource tree' })).toBeTruthy();
		expect(catalogTab().getAttribute('aria-current')).toBe('page');
		expect(catalogTab().getAttribute('href')).toBe('/data');
		expect(documentsTab().getAttribute('aria-current')).toBeNull();
		expect(documentsTab().getAttribute('href')).toBe('/data?view=documents');
		await waitFor(() =>
			expect(documentsTab().textContent).toBe(`Documents${DOCUMENTS.length}`),
		);
	});

	it('keeps the tabs above the catalog when its tree is collapsed', async () => {
		mockDocuments();
		vi.spyOn(datasources, 'getDBs').mockResolvedValue({ data: [SALES], count: 1 });
		renderWithMe(<DataWorkspaceView />, READER, '/data');

		fireEvent.click(await screen.findByRole('button', { name: 'Collapse explorer' }));

		expect(screen.queryByRole('navigation', { name: 'Datasource tree' })).toBeNull();
		expect(catalogTab()).toBeTruthy();
		expect(documentsTab()).toBeTruthy();
	});

	it('opens the documents the address asks for, keeping their kind filter on their tab', async () => {
		mockDocuments();
		vi.spyOn(datasources, 'getDBs').mockResolvedValue({ data: [SALES], count: 1 });
		renderWithMe(<DataWorkspaceView />, READER, '/data?view=documents&tab=entries&kind=guide');

		expect(await screen.findByRole('heading', { name: 'Documents' })).toBeTruthy();
		expect(documentsTab().getAttribute('aria-current')).toBe('page');
		expect(documentsTab().getAttribute('href')).toBe('/data?view=documents&kind=guide');
		expect(catalogTab().getAttribute('aria-current')).toBeNull();
		expect(screen.queryByRole('navigation', { name: 'Datasource tree' })).toBeNull();
	});

	it('shows the documents while the databases are still being read', async () => {
		mockDocuments();
		vi.spyOn(datasources, 'getDBs').mockReturnValue(new Promise(() => {}));
		renderWithMe(<DataWorkspaceView />, READER, '/data?view=documents');

		expect(await screen.findByRole('heading', { name: 'Documents' })).toBeTruthy();
		expect(screen.queryByRole('status', { name: 'Loading databases' })).toBeNull();
	});

	it('gives a system without a database the same two tabs', async () => {
		mockDocuments([], []);
		vi.spyOn(datasources, 'getDBs').mockResolvedValue({ data: [], count: 0 });
		renderWithMe(<DataWorkspaceView />, READER, '/data');

		expect(await screen.findByText('No Databases Found')).toBeTruthy();
		expect(catalogTab().getAttribute('aria-current')).toBe('page');
		expect(documentsTab().getAttribute('href')).toBe('/data?view=documents');
		await waitFor(() => expect(documentsTab().textContent).toBe('Documents0'));

		cleanup();
		renderWithMe(<DataWorkspaceView />, READER, '/data?view=documents');
		expect(await screen.findByText('No documents yet')).toBeTruthy();
		expect(documentsTab().getAttribute('aria-current')).toBe('page');
	});
});
