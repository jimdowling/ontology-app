// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { cleanup, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { graphItemHref, showsGraphItems } from '@/lib/graphItems';
import { setCatalog } from '@/lib/i18n';
import type { ChatMessage } from '@/types/chat';
import type { SemanticQuery } from '@/types/semanticQuery';
import { MessageList } from './MessageList';
import { SemanticQuerySection } from './SemanticQuerySection';

const GRAPH: SemanticQuery = {
	project: 'sales_ontology',
	build: 12,
	kind: 'graph',
	request: null,
	rows: 3,
	cut: true,
	graph: {
		query: 'process',
		parameters: {},
		resolved: {
			name: {
				asked: 'returns',
				item: { id: 'p2', type: 'Process', name: 'Handling a return' },
				how: 'words',
				others: [{ id: 'p9', type: 'Process', name: 'Returning stock' }],
			},
		},
		rows: 3,
		total: null,
		cut: true,
		ran: true,
	},
};

const ROWS = [
	{ position: 1, name: 'The agent registers the return.', type: 'Step', id: 's1', focus: null },
	{ position: null, name: 'Frog run', type: 'Term', id: 't1', focus: null },
	{ position: null, name: 'sales_orders', type: 'Table', id: 'x', focus: 'db|sc|x' },
];

const message = (id: string, fields: Partial<ChatMessage>): ChatMessage => ({
	id,
	role: 'assistant',
	content: '',
	timestamp: 0,
	...fields,
});

const conversation = (semanticQuery: SemanticQuery): ChatMessage[] => [
	message('q', { role: 'user', content: 'Steps of the returns process?' }),
	message('a', {
		content: 'The process "Handling a return" has 1 step:',
		semanticQuery,
	}),
	message('r', { sqlResponse: JSON.stringify([JSON.stringify(ROWS)]) }),
];

beforeEach(() => {
	// jsdom lays nothing out, so it has no scrollIntoView for the list to call.
	Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', {
		configurable: true,
		value: () => {},
	});
});

afterEach(() => {
	cleanup();
	setCatalog('en', {});
	vi.restoreAllMocks();
	Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView');
});

describe('a graph answer', () => {
	it('links each item of its rows to its page and hides the ids', () => {
		render(
			<MemoryRouter>
				<MessageList messages={conversation(GRAPH)} isLoading={false} steps={[]} />
			</MemoryRouter>,
		);

		const results = screen.getByRole('region', { name: 'Query results' });
		const links = within(results).getAllByRole('link');
		expect(links.map((link) => [link.textContent, link.getAttribute('href')])).toEqual([
			['The agent registers the return.', '/exploration?view=processes'],
			['Frog run', '/terms?focus=t1'],
			['sales_orders', `/data?focus=${encodeURIComponent('db|sc|x')}`],
		]);
		expect(within(results).queryByText('id')).toBeNull();
		expect(within(results).queryByText('focus')).toBeNull();
		expect(within(results).getByText('position')).toBeTruthy();
	});

	it('leaves the rows of any other answer as they are', () => {
		render(
			<MemoryRouter>
				<MessageList
					messages={conversation({ ...GRAPH, kind: 'listing', graph: null })}
					isLoading={false}
					steps={[]}
				/>
			</MemoryRouter>,
		);

		const results = screen.getByRole('region', { name: 'Query results' });
		expect(within(results).queryAllByRole('link')).toHaveLength(0);
		expect(within(results).getByText('focus')).toBeTruthy();
	});

	it('shows its query, what its name was taken for and what fit as well', () => {
		render(<SemanticQuerySection query={GRAPH} />);

		const section = screen.getByRole('region', { name: 'Semantic query' });
		const row = (term: string) =>
			within(section).getByText(term).nextElementSibling?.textContent ?? null;
		expect(within(section).getByText(/Answered by a graph query of the ontology/)).toBeTruthy();
		expect(row('Graph query')).toBe('Process steps');
		expect(row('Item')).toBe('“returns”: Handling a return (Process)');
		expect(row('Also fits')).toBe('Returning stock (Process)');
		expect(row('Rows')).toBe('3, cut');
		expect(within(section).queryByText('Semantic project')).toBeNull();
	});

	it('names each type a count of several counts, under Types', () => {
		const counted: SemanticQuery = {
			...GRAPH,
			graph: {
				...GRAPH.graph!,
				query: 'count',
				parameters: { type: 'Term', types: ['Term', 'Role', 'System'] },
				resolved: {},
			},
		};
		render(<SemanticQuerySection query={counted} />);

		const section = screen.getByRole('region', { name: 'Semantic query' });
		const row = (term: string) =>
			within(section).getByText(term).nextElementSibling?.textContent ?? null;
		expect(row('Types')).toBe('Term, Role, System');
		expect(within(section).queryByText('Type')).toBeNull();
	});

	it('shows its query in the language of the app', () => {
		setCatalog('fr', {
			'chat.query.graph.query': 'Requête du graphe',
			'chat.query.graph.queries.process': 'Étapes du processus',
			'chat.query.graph.names.name': 'Élément',
			'chat.query.graph.taken': '« {asked} » : {taken}',
			'chat.query.graph.rowsCut': '{rows}, tronqué',
		});
		render(<SemanticQuerySection query={GRAPH} />);

		const section = screen.getByRole('region', { name: 'Semantic query' });
		const row = (term: string) =>
			within(section).getByText(term).nextElementSibling?.textContent ?? null;
		expect(row('Requête du graphe')).toBe('Étapes du processus');
		expect(row('Élément')).toBe('« returns » : Handling a return (Process)');
		expect(row('Rows')).toBe('3, tronqué');
	});

	it('shows every row of a redrawn page of a list, a term that repeats included', () => {
		const error = vi.spyOn(console, 'error').mockImplementation(() => {});
		const page: SemanticQuery = {
			...GRAPH,
			kind: 'redraw',
			refers_to: { turn: 1, message_id: null, question: 'Which terms are there?' },
			graph: {
				query: 'list',
				parameters: { type: 'Term', offset: 0, page_size: 50 },
				resolved: {},
				rows: 50,
				total: 120,
				cut: false,
				ran: true,
			},
		};
		render(<SemanticQuerySection query={page} />);

		const section = screen.getByRole('region', { name: 'Semantic query' });
		const from = within(section)
			.getAllByText('From')
			.map((term) => term.nextElementSibling?.textContent);
		expect(from).toEqual(['0', '“Which terms are there?”']);
		expect(within(section).getByText('Rows').nextElementSibling?.textContent).toBe('50 of 120');
		expect(error.mock.calls.flat().join(' ')).not.toMatch(/same key/);
	});

	it('names where each kind of item is shown', () => {
		expect(graphItemHref({ type: 'Term', id: 'a b' })).toBe('/terms?focus=a%20b');
		expect(graphItemHref({ type: 'Role', id: 'r1' })).toBe('/exploration?semanticId=r1');
		expect(graphItemHref({ type: 'BusinessRule', id: 'b1' })).toBe(
			'/exploration?semanticId=b1',
		);
		expect(graphItemHref({ type: 'Document', id: 'd1' })).toContain('file=d1');
		expect(graphItemHref({ type: 'Tag', id: 'g1' })).toBe('/settings/tags?focus=g1');
		expect(graphItemHref({ type: 'Column', id: 'c1' })).toBeNull();
		expect(graphItemHref({ type: 'Metric', id: 'm1' })).toBeNull();
		expect(graphItemHref({ type: 'Term', id: '' })).toBeNull();
	});

	it('is told by the answer before the rows, a redraw of one included', () => {
		const messages = conversation(GRAPH);
		expect(showsGraphItems(messages, 2)).toBe(true);
		expect(showsGraphItems(messages, 1)).toBe(false);
		const redrawn = conversation({ ...GRAPH, kind: 'redraw' });
		expect(showsGraphItems(redrawn, 2)).toBe(true);
	});
});
