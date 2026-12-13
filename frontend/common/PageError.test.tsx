// SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
// SPDX-License-Identifier: Apache-2.0

import { cleanup, render, screen } from '@testing-library/react';
import { createMemoryRouter, RouterProvider } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { isStalePage, PageError } from './PageError';

const Throws = ({ error }: { error: Error }): never => {
	throw error;
};

const renderFailing = (error: Error) => {
	// React logs the error it hands to the boundary.
	vi.spyOn(console, 'error').mockImplementation(() => {});
	const router = createMemoryRouter([
		{
			errorElement: <PageError />,
			children: [{ path: '/', element: <Throws error={error} /> }],
		},
	]);
	render(<RouterProvider router={router} />);
};

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
});

describe('a page that fails to render', () => {
	it('says a tab older than the app must reload, when its page code is gone', () => {
		renderFailing(
			new TypeError(
				'Failed to fetch dynamically imported module: https://host/app/assets/ExplorationView-xP_D2Ep5.js',
			),
		);

		const alert = screen.getByRole('alert');
		expect(alert.textContent).toContain('This page could not be loaded');
		expect(alert.textContent).toContain('updated or restarted since this tab opened');
		expect(alert.textContent).not.toContain('ExplorationView');
		expect(screen.getByRole('button', { name: 'Reload' })).toBeTruthy();
	});

	it('shows the message of any other failure', () => {
		renderFailing(new Error('rows is not iterable'));

		const alert = screen.getByRole('alert');
		expect(alert.textContent).toContain('Something went wrong on this page');
		expect(alert.textContent).toContain('rows is not iterable');
	});

	it('knows the three browsers words for page code that could not be fetched', () => {
		for (const message of [
			'Failed to fetch dynamically imported module: https://host/assets/A.js',
			'error loading dynamically imported module: https://host/assets/A.js',
			'Importing a module script failed.',
		])
			expect(isStalePage(new TypeError(message))).toBe(true);
		expect(isStalePage(new Error('Network Error'))).toBe(false);
		expect(isStalePage('a string')).toBe(false);
	});
});
