// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { Link, MemoryRouter, Route, Routes } from 'react-router';
import { afterEach, describe, expect, it } from 'vitest';

import { BreadcrumbProvider, useBreadcrumbs, useBreadcrumbTrail } from './BreadcrumbContext';

const Where = () => {
	const { items } = useBreadcrumbs();
	return <output aria-label="Breadcrumb">{items.map((item) => item.label).join(' > ')}</output>;
};

const DocumentsPage = () => {
	useBreadcrumbTrail([{ label: 'Documents', href: '/data?view=documents' }]);
	return null;
};

const renderAt = (path: string) =>
	render(
		<MemoryRouter initialEntries={[path]}>
			<BreadcrumbProvider>
				<Where />
				<Routes>
					<Route
						path="/settings/cypher"
						element={<Link to="/exploration?view=data">Data objects</Link>}
					/>
					<Route
						path="/exploration"
						element={<Link to="/data?view=documents">Manage documents</Link>}
					/>
					<Route path="/data" element={<DocumentsPage />} />
				</Routes>
			</BreadcrumbProvider>
		</MemoryRouter>,
	);

const crumbs = () => screen.getByRole('status', { name: 'Breadcrumb' }).textContent;

afterEach(cleanup);

describe('the breadcrumb', () => {
	it('names the Exploration page alone when it is opened from Settings > Cypher', () => {
		renderAt('/settings/cypher');
		expect(crumbs()).toBe('Settings > Cypher');

		fireEvent.click(screen.getByRole('link', { name: 'Data objects' }));
		expect(crumbs()).toBe('Exploration');
	});

	it('names Data > Documents alone when it is opened from Exploration', async () => {
		renderAt('/exploration');
		expect(crumbs()).toBe('Exploration');

		fireEvent.click(screen.getByRole('link', { name: 'Manage documents' }));
		expect(await screen.findByText('Data > Documents')).toBeTruthy();
	});
});
