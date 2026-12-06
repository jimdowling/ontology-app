// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { act, cleanup, fireEvent, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { commandsApi } from '@/api/commands';
import { documentsApi } from '@/api/documents';
import { explorationApi } from '@/api/exploration';
import { EDITOR, READER, renderWithMe } from '@/test/renderWithMe';
import { ExplorationView } from './ExplorationView';

// The canvas draws with WebGL and the filter reads the catalog; neither is
// what these tests are about.
vi.mock('./graph/GraphCanvas', () => ({ GraphCanvas: () => null }));
vi.mock('./DatabaseFilter', () => ({ DatabaseFilter: () => null }));

const NO_DOCUMENTS = { data: { nodes: [], links: [] } };
const NO_PROCESSES = { data: [], count: 0, rules: [] };

/** Lets the document reads that were answered reach the page. */
const settled = () => act(() => new Promise((resolve) => setTimeout(resolve, 50)));

beforeEach(() => {
	vi.spyOn(explorationApi, 'getSemanticExplorationGraph').mockResolvedValue({
		data: { nodes: [], links: [] },
	} as unknown as Awaited<ReturnType<typeof explorationApi.getSemanticExplorationGraph>>);
	vi.spyOn(commandsApi, 'history').mockResolvedValue({ data: [], count: 0, total: 0 });
});

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
});

describe('the document views of a system without documents', () => {
	it('offers a member who may edit the catalog both, each saying how to start', async () => {
		vi.spyOn(documentsApi, 'graph').mockResolvedValue(NO_DOCUMENTS);
		vi.spyOn(documentsApi, 'processes').mockResolvedValue(NO_PROCESSES);
		renderWithMe(<ExplorationView />, EDITOR, '/exploration?view=taxonomy');

		expect(
			await screen.findByText(
				'No IS_A or PART_OF yet: ask in Commands, such as Backorder is a kind of Order line.',
			),
		).toBeTruthy();
		expect(screen.getByRole('tab', { name: 'Taxonomy' })).toBeTruthy();
		expect(screen.getByRole('tab', { name: 'Processes' })).toBeTruthy();
		expect(screen.getByRole('complementary', { name: 'Commands' })).toBeTruthy();
	});

	it('offers a member who may not edit neither', async () => {
		vi.spyOn(documentsApi, 'graph').mockResolvedValue(NO_DOCUMENTS);
		vi.spyOn(documentsApi, 'processes').mockResolvedValue(NO_PROCESSES);
		renderWithMe(<ExplorationView />, READER, '/exploration?view=taxonomy');

		expect(await screen.findByRole('button', { name: 'Switch to data objects' })).toBeTruthy();
		await settled();
		expect(screen.queryByRole('tab', { name: 'Taxonomy' })).toBeNull();
		expect(screen.queryByText(/No IS_A or PART_OF yet/)).toBeNull();
	});

	it('offers neither before the processes are read', async () => {
		vi.spyOn(documentsApi, 'graph').mockResolvedValue(NO_DOCUMENTS);
		vi.spyOn(documentsApi, 'processes').mockReturnValue(new Promise(() => {}));
		renderWithMe(<ExplorationView />, EDITOR, '/exploration?view=taxonomy');

		expect(await screen.findByRole('button', { name: 'Switch to data objects' })).toBeTruthy();
		await settled();
		expect(screen.queryByRole('tab', { name: 'Taxonomy' })).toBeNull();
	});

	it('offers neither when what documents state cannot be read', async () => {
		vi.spyOn(documentsApi, 'graph').mockResolvedValue({
			error: true,
			message: 'The server failed.',
		} as unknown as typeof NO_DOCUMENTS);
		vi.spyOn(documentsApi, 'processes').mockResolvedValue(NO_PROCESSES);
		renderWithMe(<ExplorationView />, EDITOR, '/exploration?view=taxonomy');

		expect(await screen.findByRole('button', { name: 'Switch to data objects' })).toBeTruthy();
		await settled();
		expect(screen.queryByRole('tab', { name: 'Taxonomy' })).toBeNull();
		expect(screen.queryByText(/No IS_A or PART_OF yet/)).toBeNull();
	});
});

describe('the Data view', () => {
	it('lists the indexed files under the graph, which the Semantic view does not', async () => {
		vi.spyOn(documentsApi, 'graph').mockResolvedValue(NO_DOCUMENTS);
		vi.spyOn(documentsApi, 'processes').mockResolvedValue(NO_PROCESSES);
		vi.spyOn(explorationApi, 'getDataExplorationGraph').mockResolvedValue({
			data: { nodes: [], links: [] },
		} as unknown as Awaited<ReturnType<typeof explorationApi.getDataExplorationGraph>>);
		vi.spyOn(documentsApi, 'entries').mockResolvedValue({
			data: [],
			job: {
				name: 'sales-ontology-documents',
				exists: false,
				created: false,
				started: false,
				running: false,
				schedule: null,
				next_run: null,
				error: null,
			},
		});
		vi.spyOn(documentsApi, 'list').mockResolvedValue({ data: [], count: 0 });
		renderWithMe(<ExplorationView />, READER, '/exploration?view=data');

		const files = await screen.findByRole('region', { name: 'Indexed files' });
		expect(await within(files).findByText(/No documents are configured yet/)).toBeTruthy();

		fireEvent.click(screen.getByRole('button', { name: 'Switch to semantic objects' }));
		expect(screen.queryByRole('region', { name: 'Indexed files' })).toBeNull();
	});
});
