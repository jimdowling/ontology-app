// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import type { ReactElement } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render } from '@testing-library/react';
import { MemoryRouter } from 'react-router';

import { meQuery } from '@/hooks/useMe';
import { Permission, Role } from '@/enums/auth';
import type { Me } from '@/types/auth';

export const ADMIN: Me = { username: 'owner', role: Role.Admin, permissions: [] };
export const EDITOR: Me = {
	username: 'scientist',
	role: Role.Editor,
	permissions: [
		Permission.ChatUse,
		Permission.CatalogEdit,
		Permission.AnalysisManage,
		'catalog:read',
		'tag:read',
	],
};
export const READER: Me = {
	username: 'observer',
	role: Role.Reader,
	permissions: ['catalog:read', 'tag:read'],
};

/**
 * Renders `ui` under a router at `path`, with `api/me` already answered as `me`;
 * `staleTime` as the app's `QueryProvider` sets it, for a test of what reads again.
 */
export const renderWithMe = (ui: ReactElement, me: Me, path = '/', staleTime = 0) => {
	const queryClient = new QueryClient({
		defaultOptions: { queries: { retry: false, staleTime } },
	});
	queryClient.setQueryData(meQuery().queryKey, me);
	return render(
		<QueryClientProvider client={queryClient}>
			<MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>
		</QueryClientProvider>,
	);
};

/** Renders `ui` under a router, for a component whose links need one. */
export const renderInRouter = (ui: ReactElement) => render(ui, { wrapper: MemoryRouter });
